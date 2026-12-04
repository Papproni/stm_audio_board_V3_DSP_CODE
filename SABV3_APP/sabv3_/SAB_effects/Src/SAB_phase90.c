#include "SAB_phase90.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include "arm_math.h"
#include <math.h>
#include <string.h>

#define PHASE90_SAMPLE_RATE ((float)SAB_EFFECT_SAMPLE_RATE_HZ)
#define PHASE90_TWO_PI 6.28318530718f
#define PHASE90_PI 3.14159265359f
#define PHASE90_SCALE 2147483648.0f
#define PHASE90_LFO_MIN_HZ 0.10f
#define PHASE90_LFO_MAX_HZ 6.0f
#define PHASE90_SWEEP_MIN_HZ 150.0f
#define PHASE90_SWEEP_MAX_HZ 1350.0f

static const float32_t phase90_stage_ratio_af32[4] = {
    0.70f, 0.87f, 1.15f, 1.45f
};

static void phase90_set_lfo_rate(SAB_phase90_tst *self, uint8_t speed_raw)
{
    const float32_t speed_fraction = (float32_t)speed_raw / 255.0f;
    const float32_t rate_hz = PHASE90_LFO_MIN_HZ +
        speed_fraction * (PHASE90_LFO_MAX_HZ - PHASE90_LFO_MIN_HZ);
    self->lfo_phase_inc_f32 = PHASE90_TWO_PI * rate_hz / PHASE90_SAMPLE_RATE;
    self->lfo_sin_step_f32 = arm_sin_f32(self->lfo_phase_inc_f32);
    self->lfo_cos_step_f32 = arm_cos_f32(self->lfo_phase_inc_f32);
    self->cached_speed_raw_u8 = speed_raw;
}

void SAB_phase90_init(SAB_phase90_tst *self)
{
    self->intercom_fx_data.name[0] = '\0';
    strcpy(self->intercom_fx_data.name, "Phase90");
    self->intercom_fx_data.color[0] = 220;
    self->intercom_fx_data.color[1] = 130;
    self->intercom_fx_data.color[2] = 50;
    self->intercom_fx_data.fx_state_en = FX_STATE_OFF;

    add_parameter(&self->intercom_parameters_aun[0], "SPD", PARAM_TYPE_POT, 128);
    for (uint8_t i = 1; i < NUM_OF_MAX_PARAMS; ++i)
        add_parameter(&self->intercom_parameters_aun[i], "NONE", PARAM_TYPE_UNUSED, 0);

    self->lfo_phase_f32 = 0.0f;
    self->lfo_sine_f32 = 0.0f;
    self->lfo_cosine_f32 = 1.0f;
    self->lfo_renormalize_counter_u16 = 0U;
    phase90_set_lfo_rate(self, 128U);
    for (unsigned i = 0; i < 4U; ++i) {
        self->previous_input_af32[i] = 0.0f;
        self->previous_output_af32[i] = 0.0f;
    }
}

float32_t SAB_phase90_process(SAB_phase90_tst *self, float32_t input_f32)
{
    float32_t input = isfinite(input_f32) ? input_f32 / PHASE90_SCALE : 0.0f;
    if (input > 8.0f) input = 8.0f;
    if (input < -8.0f) input = -8.0f;

    const uint8_t speed_raw = self->intercom_parameters_aun[0].value_u8;
    if (speed_raw != self->cached_speed_raw_u8)
        phase90_set_lfo_rate(self, speed_raw);

    const float32_t old_sine = self->lfo_sine_f32;
    const float32_t old_cosine = self->lfo_cosine_f32;
    self->lfo_sine_f32 = old_sine * self->lfo_cos_step_f32 +
                         old_cosine * self->lfo_sin_step_f32;
    self->lfo_cosine_f32 = old_cosine * self->lfo_cos_step_f32 -
                           old_sine * self->lfo_sin_step_f32;
    self->lfo_phase_f32 += self->lfo_phase_inc_f32;
    if (self->lfo_phase_f32 >= PHASE90_TWO_PI)
        self->lfo_phase_f32 -= PHASE90_TWO_PI;

    if (++self->lfo_renormalize_counter_u16 >= 256U) {
        const float32_t magnitude_squared = self->lfo_sine_f32 * self->lfo_sine_f32 +
                                            self->lfo_cosine_f32 * self->lfo_cosine_f32;
        const float32_t normalization = 1.0f / sqrtf(magnitude_squared);
        self->lfo_sine_f32 *= normalization;
        self->lfo_cosine_f32 *= normalization;
        self->lfo_renormalize_counter_u16 = 0U;
    }

    const float32_t sweep = 0.5f + 0.5f * self->lfo_sine_f32;
    const float32_t sweep_hz = PHASE90_SWEEP_MIN_HZ +
        sweep * (PHASE90_SWEEP_MAX_HZ - PHASE90_SWEEP_MIN_HZ);
    float32_t phased = input;

    for (unsigned i = 0; i < 4U; ++i) {
        const float32_t frequency_hz = sweep_hz * phase90_stage_ratio_af32[i];
        /* Bilinear first-order all-pass coefficient. The tan(x) ≈ x
         * approximation is below 0.55% over this guitar-band sweep. */
        const float32_t g = PHASE90_PI * frequency_hz / PHASE90_SAMPLE_RATE;
        const float32_t a = (g - 1.0f) / (1.0f + g);
        const float32_t output = a * phased + self->previous_input_af32[i] -
                                 a * self->previous_output_af32[i];
        self->previous_input_af32[i] = phased;
        self->previous_output_af32[i] = output;
        phased = output;
    }

    /* The Phase 90's dry/wet mix is fixed; only SPEED is user-adjustable. */
    float32_t output = 0.5f * (input + phased);
    if (!isfinite(output)) output = 0.0f;
    if (output > 0.99f) output = 0.99f;
    if (output < -0.99f) output = -0.99f;
    return output * PHASE90_SCALE;
}

void SAB_phase90_delete(SAB_phase90_tst *self)
{
    (void)self;
}
