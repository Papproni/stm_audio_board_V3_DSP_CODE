/* Original TS808 circuit-informed implementation, not a measured capture.
 * Topology: Yeh/Abel/Smith, DAFx-07, sections 4.1-4.3; see ../TS808.md.
 * Shockley pair table + fixed-cost implicit feedback capacitor solution.
 */
#include "SAB_ts808.h"
#include "SAB_fx_block.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include <math.h>
#include <stddef.h>
#include <string.h>
#include "SAB_ts808_diodes.inc"

#define TS808_FS ((float)SAB_EFFECT_SAMPLE_RATE_HZ)
/* At 96 kHz use the native rate; keep the 48 kHz build at 2x.
 * Override TS808_OVERSAMPLE to 2 for an A/B build. */
#ifndef TS808_OVERSAMPLE
#if SAB_EFFECT_SAMPLE_RATE_HZ >= 96000U
#define TS808_OVERSAMPLE 1U
#else
#define TS808_OVERSAMPLE 2U
#endif
#endif
#if TS808_OVERSAMPLE != 1U && TS808_OVERSAMPLE != 2U
#error TS808_OVERSAMPLE must be 1 or 2
#endif
#define TS808_OS_FS ((float)(TS808_OVERSAMPLE * SAB_EFFECT_SAMPLE_RATE_HZ))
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
    const float drive = (float)self->intercom_parameters_aun[0].value_u8 / 255.0f;
    const float level = (float)self->intercom_parameters_aun[2].value_u8 / 128.0f;
    const uint8_t raw = self->intercom_parameters_aun[1].value_u8;
    if (drive != self->drive_target || level * level != self->level_target || raw != self->last_tone)
        self->controls_settled = 0;
    self->drive_target = drive;
    self->level_target = level * level;
    if (raw != self->last_tone) set_tone_target(self, raw);
}

static inline unsigned smooth_control(float *value, float target)
{
    const float old = *value;
    *value += 0.00208f * (target - old);
    return *value != old;
}

static void smooth_controls(SAB_ts808_tst *self)
{
    /* Stop only at an actual floating-point fixed point, not at a tolerance. */
    unsigned moving = smooth_control(&self->drive, self->drive_target);
    moving |= smooth_control(&self->level, self->level_target);
    moving |= smooth_control(&self->tone.b0, self->tone_target[0]);
    moving |= smooth_control(&self->tone.b1, self->tone_target[1]);
    moving |= smooth_control(&self->tone.b2, self->tone_target[2]);
    moving |= smooth_control(&self->tone.a1, self->tone_target[3]);
    moving |= smooth_control(&self->tone.a2, self->tone_target[4]);
    self->feedback_g = 1.0f / (51000.0f + 500000.0f * self->drive) + TS808_GC;
    self->output_level = self->level / TS808_VOLTS;
    self->controls_settled = !moving;
}

/* Solve g*v + 2*Is*sinh(v/(n*Vt)) = current. g includes 1/Rf and the
 * trapezoidal capacitor conductance. Monotonic table search takes exactly
 * eight iterations, then linear interpolation. No Newton convergence loop,
 * exp/sinh, allocation or variable-cost full-table scan in the audio path. */
static inline float diode_threshold(unsigned index, float g)
{
    return diode_current[index] + g * ((float)index * TS808_DIODE_STEP);
}

static float feedback_voltage(float current, float g)
{
    const float sign = current < 0.0f ? -1.0f : 1.0f;
    const float magnitude = fabsf(current);
    unsigned lo = 0;
    float il = diode_current[0], ih = diode_threshold(256U, g);
    /* With a power-of-two table, the next midpoint is lo + step.
     * Keep the endpoint currents from the search for interpolation. */
    for (unsigned step = 128U; step != 0U; step >>= 1U) {
        const unsigned mid = lo + step;
        const float test = diode_threshold(mid, g);
        if (test < magnitude) {
            lo = mid;
            il = test;
        } else {
            ih = test;
        }
    }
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
#if TS808_OVERSAMPLE == 2U
    for (unsigned i = 0; i < 2; ++i) {
        const float q = i == 0 ? 0.5411961f : 1.3065630f;
        SAB_biquad_set_lpf(&self->up[i], TS808_OS_FS, 18000.0f, q);
        SAB_biquad_set_lpf(&self->down[i], TS808_OS_FS, 18000.0f, q);
    }
#endif
}

void SAB_ts808_process_block(void *state, const float *block_in, float *block_out, unsigned count)
{
    SAB_ts808_tst *self = state;
    /* Keep oversampling filters in stage order, while the diode feedback
     * and changing tone coefficients still advance in sample order. */
    for (unsigned base = 0; base < count;) {
        const unsigned n = count - base > SAB_EFFECT_MAX_BLOCK_SAMPLES
            ? SAB_EFFECT_MAX_BLOCK_SAMPLES : count - base;
        float phase[TS808_OVERSAMPLE * SAB_EFFECT_MAX_BLOCK_SAMPLES];
        float level[SAB_EFFECT_MAX_BLOCK_SAMPLES];
        for (unsigned frame = 0; frame < n; ++frame) {
            const float input = block_in[base + frame];
            const float x = isfinite(input) ? limit(input, -8.0f, 8.0f) * TS808_VOLTS : 0.0f;
#if TS808_OVERSAMPLE == 2U
            phase[2U * frame] = 0.5f * (self->previous_input + x);
            self->previous_input = x;
#endif
            phase[TS808_OVERSAMPLE * (frame + 1U) - 1U] = x;
        }
#if TS808_OVERSAMPLE == 2U
        for (unsigned stage = 0; stage < 2U; ++stage)
            SAB_biquad_process_block(&self->up[stage], phase, phase, 2U * n);
#endif
        for (unsigned frame = 0; frame < n; ++frame) {
            /* Control polling 1.5 kHz; ~10ms scalar/coefficient smoothing at 48 kHz.
             * Only changed TONE designs coefficients (arithmetic, no transcendentals).
             * Convex denominator interpolation stays inside the stability triangle. */
            if ((self->control_tick++ & 31U) == 0U) read_controls(self);
            if (!self->controls_settled) smooth_controls(self);
            const float g = self->feedback_g;
            level[frame] = self->output_level;
            for (unsigned k = TS808_OVERSAMPLE * frame; k < TS808_OVERSAMPLE * (frame + 1U); ++k) {
                float v = hp_process(&self->coupling[0], phase[k]);
                v = hp_process(&self->coupling[1], v);
                const float current = hp_process(&self->clipping_hp, v) / 4700.0f;
                const float feedback = feedback_voltage(current + self->feedback_history, g);
                self->feedback_history = 2.0f * TS808_GC * feedback - self->feedback_history;
                phase[k] = SAB_biquad_process(&self->tone, limit(v + feedback, -3.6f, 3.6f));
            }
        }
#if TS808_OVERSAMPLE == 2U
        for (unsigned stage = 0; stage < 2U; ++stage)
            SAB_biquad_process_block(&self->down[stage], phase, phase, 2U * n);
#endif
        for (unsigned frame = 0; frame < n; ++frame) {
            const float out = hp_process(&self->output_hp, phase[TS808_OVERSAMPLE * (frame + 1U) - 1U]) * level[frame];
            block_out[base + frame] = limit(out, -0.99f, 0.99f);
        }
        base += n;
    }
}

float SAB_ts808_process(SAB_ts808_tst *self, float input)
{
    return SAB_fx_process_pcm_sample(self, SAB_ts808_process_block, input, SAB_FX_UNIT);
}

void SAB_ts808_delete(SAB_ts808_tst *self)
{
    (void)self; /* All state is inline; manager owns/free()s the instance. */
}
