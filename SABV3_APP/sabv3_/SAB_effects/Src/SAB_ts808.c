/* Original TS808 circuit-informed implementation, not a measured capture.
 * Topology: Yeh/Abel/Smith, DAFx-07, sections 4.1-4.3; see ../TS808.md.
 * Shockley pair table + fixed-cost implicit feedback capacitor solution.
 */
#include "SAB_ts808.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include <math.h>
#include <stddef.h>
#include <string.h>
#include "SAB_ts808_diodes.inc"

#define TS808_SCALE 2147483648.0f
#define TS808_FS ((float)SAB_EFFECT_SAMPLE_RATE_HZ)
#define TS808_OS_FS (2.0f * (float)SAB_EFFECT_SAMPLE_RATE_HZ)
#define TS808_VOLTS 4.0f /* Calibration assumption: codec full-scale = 4 V peak. */
#define TS808_GC (2.0f * TS808_OS_FS * 51.0e-12f)
#define TS808_DIODE_STEP (0.8f / 256.0f)

static float limit(float x, float lo, float hi)
{
    return x < lo ? lo : (x > hi ? hi : x);
}

/* First-order RCs are not biquads. Bilinear highpass of s*RC/(1+s*RC). */
static void hp_init(SAB_ts808_onepole_tst *f, float fs, float rc)
{
    const float c = 2.0f * fs * rc;
    f->b0 = c / (1.0f + c);
    f->a1 = (1.0f - c) / (1.0f + c);
}

static float hp_process(SAB_ts808_onepole_tst *f, float x)
{
    const float y = f->b0 * (x - f->previous_x) - f->a1 * f->previous_y;
    f->previous_x = x;
    f->previous_y = y;
    return y;
}

/* Full coupled tone transfer, not a generic treble crossfade. Rl/Rr are the
 * two parts of the 20k tone pot. The endpoint formula is regularized by half
 * a byte, corresponding to finite wiper resistance (39 ohms at the stops).
 * Numerator/denominator are ascending powers of s for the shared designer. */
static void tone_design(SAB_biquad_tst *f, uint8_t raw)
{
    const float t = ((float)raw + 0.5f) / 256.0f;
    const float rl = 20000.0f * t;
    const float rr = 20000.0f - rl;
    const float parallel = rl * rr / 20000.0f;
    const float y = 20000.0f * (220.0f + parallel);
    const float w = y / (rl * 1000.0f + y);
    const float wz = 1.0f / (0.22e-6f * (220.0f + parallel));
    const float wp = 1.0f / (0.22e-6f * (1000.0f * 10000.0f / 11000.0f));
    const float x = rr / 20000.0f * wz;
    const float k = (rl * 1000.0f + y) / (y * 1000.0f * 0.22e-6f);
    const float b[3] = {k * w * wz, k, 0.0f};
    const float a[3] = {wp * wz, wp + wz + x, 1.0f};
    SAB_biquad_set_analog(f, TS808_OS_FS, b, a);
}

static void set_tone_target(SAB_ts808_tst *self, uint8_t raw)
{
    SAB_biquad_tst f = {0};
    tone_design(&f, raw);
    self->tone_target[0] = f.b0;
    self->tone_target[1] = f.b1;
    self->tone_target[2] = f.b2;
    self->tone_target[3] = f.a1;
    self->tone_target[4] = f.a2;
    self->last_tone = raw;
}

static void read_controls(SAB_ts808_tst *self)
{
    self->drive_target = (float)self->intercom_parameters_aun[0].value_u8 / 255.0f;
    const float level = (float)self->intercom_parameters_aun[2].value_u8 / 128.0f;
    self->level_target = level * level;
    const uint8_t raw = self->intercom_parameters_aun[1].value_u8;
    if (raw != self->last_tone) set_tone_target(self, raw);
}

/* Solve g*v + 2*Is*sinh(v/(n*Vt)) = current. g includes 1/Rf and the
 * trapezoidal capacitor conductance. Monotonic table search takes exactly
 * eight iterations, then linear interpolation. No Newton convergence loop,
 * exp/sinh, allocation or variable-cost full-table scan in the audio path. */
static float feedback_voltage(float current, float g)
{
    const float sign = current < 0.0f ? -1.0f : 1.0f;
    const float magnitude = fabsf(current);
    unsigned lo = 0, hi = 256;
    for (unsigned n = 0; n < 8; ++n) {
        const unsigned mid = (lo + hi) >> 1;
        const float test = diode_current[mid] + g * ((float)mid * TS808_DIODE_STEP);
        if (test < magnitude) lo = mid;
        else hi = mid;
    }
    const float il = diode_current[lo] + g * ((float)lo * TS808_DIODE_STEP);
    const float ih = diode_current[hi] + g * ((float)hi * TS808_DIODE_STEP);
    const float fraction = limit((magnitude - il) / (ih - il), 0.0f, 1.0f);
    return sign * ((float)lo + fraction) * TS808_DIODE_STEP;
}

void SAB_ts808_init(SAB_ts808_tst *self)
{
    /* Leave callbacks installed by the manager intact. */
    memset((char*)self + offsetof(SAB_ts808_tst, intercom_fx_data), 0,
           sizeof(*self) - offsetof(SAB_ts808_tst, intercom_fx_data));
    strcpy(self->intercom_fx_data.name, "TS808");
    self->intercom_fx_data.color[0] = 30;
    self->intercom_fx_data.color[1] = 190;
    self->intercom_fx_data.color[2] = 70;
    self->intercom_fx_data.fx_state_en = FX_STATE_OFF;
    add_parameter(&self->intercom_parameters_aun[0], "DRIV", PARAM_TYPE_POT, 96);
    add_parameter(&self->intercom_parameters_aun[1], "TONE", PARAM_TYPE_POT, 128);
    add_parameter(&self->intercom_parameters_aun[2], "LEVL", PARAM_TYPE_POT, 128);
    add_parameter(&self->intercom_parameters_aun[3], "NONE", PARAM_TYPE_UNUSED, 0);
    add_parameter(&self->intercom_parameters_aun[4], "NONE", PARAM_TYPE_UNUSED, 0);
    add_parameter(&self->intercom_parameters_aun[5], "NONE", PARAM_TYPE_UNUSED, 0);
    add_parameter(&self->intercom_parameters_aun[6], "NONE", PARAM_TYPE_UNUSED, 0);
    add_parameter(&self->intercom_parameters_aun[7], "NONE", PARAM_TYPE_UNUSED, 0);
    add_parameter(&self->intercom_parameters_aun[8], "NONE", PARAM_TYPE_UNUSED, 0);
    add_parameter(&self->intercom_parameters_aun[9], "NONE", PARAM_TYPE_UNUSED, 0);
    add_parameter(&self->intercom_parameters_aun[10], "NONE", PARAM_TYPE_UNUSED, 0);
    add_parameter(&self->intercom_parameters_aun[11], "NONE", PARAM_TYPE_UNUSED, 0);
    set_tone_target(self, 128);
    tone_design(&self->tone, 128);
    read_controls(self);
    self->drive = self->drive_target;
    self->level = self->level_target;
    hp_init(&self->coupling[0], TS808_OS_FS, 1.0f / (6.28318530718f * 15.9f));
    hp_init(&self->coupling[1], TS808_OS_FS, 1.0f / (6.28318530718f * 15.6f));
    hp_init(&self->clipping_hp, TS808_OS_FS, 4700.0f * 0.047e-6f);
    hp_init(&self->output_hp, TS808_FS, 10000.0f * 1.0e-6f);
    for (unsigned i = 0; i < 2; ++i) {
        const float q = i == 0 ? 0.5411961f : 1.3065630f;
        SAB_biquad_set_lpf(&self->up[i], TS808_OS_FS, 18000.0f, q);
        SAB_biquad_set_lpf(&self->down[i], TS808_OS_FS, 18000.0f, q);
    }
}

float SAB_ts808_process(SAB_ts808_tst *self, float input)
{
    /* Control polling 1.5 kHz; ~10ms scalar/coefficient smoothing at 48 kHz.
     * Only changed TONE designs coefficients (arithmetic, no transcendentals).
     * Convex denominator interpolation stays inside the stability triangle. */
    if ((self->control_tick++ & 31U) == 0U) read_controls(self);
    const float slew = 0.00208f;
    self->drive += slew * (self->drive_target - self->drive);
    self->level += slew * (self->level_target - self->level);
    self->tone.b0 += slew * (self->tone_target[0] - self->tone.b0);
    self->tone.b1 += slew * (self->tone_target[1] - self->tone.b1);
    self->tone.b2 += slew * (self->tone_target[2] - self->tone.b2);
    self->tone.a1 += slew * (self->tone_target[3] - self->tone.a1);
    self->tone.a2 += slew * (self->tone_target[4] - self->tone.a2);
    const float x = isfinite(input) ? limit(input / TS808_SCALE, -8.0f, 8.0f) * TS808_VOLTS : 0.0f;
    const float g = 1.0f / (51000.0f + 500000.0f * self->drive) + TS808_GC;
    float out = 0.0f;
    for (unsigned phase = 0; phase < 2; ++phase) {
        float v = phase == 0 ? 0.5f * (self->previous_input + x) : x;
        for (unsigned i = 0; i < 2; ++i) v = SAB_biquad_process(&self->up[i], v);
        v = hp_process(&self->coupling[0], v);
        v = hp_process(&self->coupling[1], v);
        const float current = hp_process(&self->clipping_hp, v) / 4700.0f;
        const float feedback = feedback_voltage(current + self->feedback_history, g);
        self->feedback_history = 2.0f * TS808_GC * feedback - self->feedback_history;
        /* TS808 is non-inverting: the unclipped input is inherently retained,
         * unlike simply saturating the whole signal with a generic waveshaper. */
        v = SAB_biquad_process(&self->tone, limit(v + feedback, -3.6f, 3.6f));
        for (unsigned i = 0; i < 2; ++i) v = SAB_biquad_process(&self->down[i], v);
        out = v;
    }
    self->previous_input = x;
    out = hp_process(&self->output_hp, out) * (self->level / TS808_VOLTS);
    /* Safety margin for the manager's subsequent float -> int32 conversion. */
    return limit(out, -0.99f, 0.99f) * TS808_SCALE;
}

void SAB_ts808_delete(SAB_ts808_tst *self)
{
    (void)self; /* All state is inline; manager owns/free()s the instance. */
}
