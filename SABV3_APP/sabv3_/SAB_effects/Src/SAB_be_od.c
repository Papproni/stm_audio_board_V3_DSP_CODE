/* Circuit-informed BE-OD approximation; not a measured pedal capture. */
#include "SAB_be_od.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include <math.h>
#include <stddef.h>
#include <string.h>

#define BEOD_SCALE 2147483648.0f
#define BEOD_FS ((float)SAB_EFFECT_SAMPLE_RATE_HZ)
#define BEOD_OS_FS (2.0f * (float)SAB_EFFECT_SAMPLE_RATE_HZ)
#define BEOD_PI 3.14159265358979323846f
#define BEOD_SLEW 0.00208f

static float bounded(float x, float lo, float hi)
{
    return x < lo ? lo : (x > hi ? hi : x);
}

/* Continuous, odd diode-feedback approximation: unity slope through the knee,
 * then a rational soft saturation. Thresholds stand in for the diode pairs. */
static float diode_feedback(float x, float knee, float softness)
{
    const float magnitude = fabsf(x);
    if (magnitude <= knee) return x;
    const float excess = magnitude - knee;
    const float y = knee + softness * excess / (softness + excess);
    return x < 0.0f ? -y : y;
}

static void slew_filter(SAB_biquad_tst *f, const SAB_biquad_tst *table,
                        float raw)
{
    float position = bounded(raw, 0.0f, 255.0f) *
                     ((float)SAB_BE_OD_FILTER_STEPS / 255.0f);
    unsigned index = (unsigned)position;
    if (index >= SAB_BE_OD_FILTER_STEPS) {
        index = SAB_BE_OD_FILTER_STEPS;
        position = (float)index;
    }
    const unsigned next = index < SAB_BE_OD_FILTER_STEPS ? index + 1U : index;
    const float fraction = position - (float)index;
    const SAB_biquad_tst *a = &table[index];
    const SAB_biquad_tst *b = &table[next];
    const float b0 = a->b0 + fraction * (b->b0 - a->b0);
    const float b1 = a->b1 + fraction * (b->b1 - a->b1);
    const float b2 = a->b2 + fraction * (b->b2 - a->b2);
    const float a1 = a->a1 + fraction * (b->a1 - a->a1);
    const float a2 = a->a2 + fraction * (b->a2 - a->a2);
    f->b0 += BEOD_SLEW * (b0 - f->b0);
    f->b1 += BEOD_SLEW * (b1 - f->b1);
    f->b2 += BEOD_SLEW * (b2 - f->b2);
    f->a1 += BEOD_SLEW * (a1 - f->a1);
    f->a2 += BEOD_SLEW * (a2 - f->a2);
}

static void read_controls(SAB_be_od_tst *self)
{
    for (unsigned i = 0; i < 7U; ++i)
        self->target[i] = (float)self->intercom_parameters_aun[i].value_u8;
}

static void design_control_filters(SAB_be_od_tst *self)
{
    for (unsigned i = 0; i <= SAB_BE_OD_FILTER_STEPS; ++i) {
        const float u = (float)i / (float)SAB_BE_OD_FILTER_STEPS;
        const float tight_hz = 152.0f * powf(3388.0f / 152.0f, u);
        const float presence_hz = 1305.0f * powf(7238.0f / 1305.0f, u);
        const float treble_hz = 338.0f * powf(16000.0f / 338.0f, u);
        const float bass_db = 12.0f * (1.0f - u) * (1.0f - u);
        SAB_biquad_set_hpf(&self->tight_table[i], BEOD_FS, tight_hz, 0.70710678f);
        SAB_biquad_set_lpf(&self->presence_table[i], BEOD_OS_FS, presence_hz, 0.70710678f);
        SAB_biquad_set_lpf(&self->treble_table[i], BEOD_FS, treble_hz, 0.70710678f);
        SAB_biquad_set_peak(&self->bass_table[i], BEOD_FS, 70.0f, 0.70710678f, bass_db);
    }
}

void SAB_be_od_init(SAB_be_od_tst *self)
{
    /* Preserve the manager-installed callbacks and clear all model state. */
    memset((char*)self + offsetof(SAB_be_od_tst, intercom_fx_data), 0,
           sizeof(*self) - offsetof(SAB_be_od_tst, intercom_fx_data));
    strcpy(self->intercom_fx_data.name, "BE-OD");
    self->intercom_fx_data.color[0] = 180;
    self->intercom_fx_data.color[1] = 38;
    self->intercom_fx_data.color[2] = 45;
    self->intercom_fx_data.fx_state_en = FX_STATE_OFF;
    add_parameter(&self->intercom_parameters_aun[0], "GAIN", PARAM_TYPE_POT, 160);
    add_parameter(&self->intercom_parameters_aun[1], "TGHT", PARAM_TYPE_POT, 96);
    add_parameter(&self->intercom_parameters_aun[2], "PRES", PARAM_TYPE_POT, 160);
    add_parameter(&self->intercom_parameters_aun[3], "TREB", PARAM_TYPE_POT, 160);
    add_parameter(&self->intercom_parameters_aun[4], "BASS", PARAM_TYPE_POT, 170);
    add_parameter(&self->intercom_parameters_aun[5], "VOL", PARAM_TYPE_POT, 96);
    add_parameter(&self->intercom_parameters_aun[6], "TRIM", PARAM_TYPE_POT, 128);
    for (unsigned i = 7; i < NUM_OF_MAX_PARAMS; ++i)
        add_parameter(&self->intercom_parameters_aun[i], "NONE", PARAM_TYPE_UNUSED, 0);

    SAB_biquad_set_lpf(&self->input_lpf, BEOD_FS, 16000.0f, 0.70710678f);
    SAB_biquad_set_hpf(&self->stage2_hpf, BEOD_OS_FS, 72.0f, 0.70710678f);
    SAB_biquad_set_lpf(&self->stage2_smooth, BEOD_OS_FS, 16500.0f, 0.70710678f);
    SAB_biquad_set_hpf(&self->stage3_hpf, BEOD_OS_FS, 10.0f, 0.70710678f);
    SAB_biquad_set_lpf(&self->stage3_smooth, BEOD_OS_FS, 15000.0f, 0.70710678f);
    SAB_biquad_set_hpf(&self->output_hpf, BEOD_FS, 16.0f, 0.70710678f);
    for (unsigned i = 0; i < 2U; ++i) {
        const float q = i == 0U ? 0.5411961f : 1.3065630f;
        SAB_biquad_set_lpf(&self->up[i], BEOD_OS_FS, 18000.0f, q);
        SAB_biquad_set_lpf(&self->down[i], BEOD_OS_FS, 18000.0f, q);
    }
    design_control_filters(self);
    read_controls(self);
    memcpy(self->smooth, self->target, sizeof(self->smooth));
    slew_filter(&self->tight, self->tight_table, self->smooth[1]);
    slew_filter(&self->presence, self->presence_table, self->smooth[2]);
    slew_filter(&self->treble, self->treble_table, self->smooth[3]);
    slew_filter(&self->bass, self->bass_table, self->smooth[4]);
}

float SAB_be_od_process(SAB_be_od_tst *self, float input)
{
    if ((self->control_tick++ & 31U) == 0U) read_controls(self);
    for (unsigned i = 0; i < 7U; ++i)
        self->smooth[i] += BEOD_SLEW * (self->target[i] - self->smooth[i]);
    slew_filter(&self->tight, self->tight_table, self->smooth[1]);
    slew_filter(&self->presence, self->presence_table, self->smooth[2]);
    slew_filter(&self->treble, self->treble_table, self->smooth[3]);
    slew_filter(&self->bass, self->bass_table, self->smooth[4]);

    float x = isfinite(input) ? bounded(input / BEOD_SCALE, -8.0f, 8.0f) : 0.0f;
    x = SAB_biquad_process(&self->tight, x * 1.56f);
    x = SAB_biquad_process(&self->input_lpf, x);
    const float gain = self->smooth[0] / 255.0f;
    const float stage2_gain = 1.3f + 24.0f * gain * gain;
    const float trim = self->smooth[6] / 255.0f;
    const float stage4_gain = 1.0f + 10.0f * trim;
    float out = 0.0f;
    for (unsigned phase = 0; phase < 2U; ++phase) {
        float v = phase == 0U ? 0.5f * (self->previous_input + x) : x;
        for (unsigned i = 0; i < 2U; ++i)
            v = SAB_biquad_process(&self->up[i], v);

        /* Stage 2: gain-pot feedback drive and higher-threshold LED clipping. */
        v = SAB_biquad_process(&self->stage2_hpf, v);
        v = diode_feedback(v * stage2_gain, 0.72f, 0.55f);
        v = SAB_biquad_process(&self->stage2_smooth, v);

        /* Stage 3: fixed high gain, silicon-diode feedback, and coupling. */
        v = SAB_biquad_process(&self->stage3_hpf, v);
        v = -diode_feedback(v * 10.0f, 0.32f, 0.48f);
        v = SAB_biquad_process(&self->stage3_smooth, v);

        /* Stage 4: internal-trimmer gain, Presence network, then LED limiter. */
        v = SAB_biquad_process(&self->presence, -v * stage4_gain);
        v = bounded(v, -1.10f, 1.10f);
        for (unsigned i = 0; i < 2U; ++i)
            v = SAB_biquad_process(&self->down[i], v);
        out = v;
    }
    self->previous_input = x;

    /* Post-clip treble and bridged-T bass boost; bass pot reduces the boost
     * clockwise, following the article's described circuit behavior. */
    out = SAB_biquad_process(&self->treble, out);
    out = SAB_biquad_process(&self->bass, out);
    out = SAB_biquad_process(&self->output_hpf, out);
    const float volume = self->smooth[5] / 128.0f;
    out = bounded(out * volume * volume, -0.99f, 0.99f);
    return out * BEOD_SCALE;
}

void SAB_be_od_delete(SAB_be_od_tst *self)
{
    (void)self; /* All state is inline; manager owns the instance. */
}
