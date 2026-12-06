#include "SAB_phase90.h"
#include "SAB_fx_block.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include "arm_math.h"
#include <math.h>
#include <string.h>

#define PHASE90_SAMPLE_RATE ((float)SAB_EFFECT_SAMPLE_RATE_HZ)
#define PHASE90_TWO_PI 6.28318530718f
#define PHASE90_PI 3.14159265359f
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
    const float32_t phase_inc = PHASE90_TWO_PI * rate_hz / PHASE90_SAMPLE_RATE;
    self->lfo_sin_step_f32 = arm_sin_f32(phase_inc);
    self->lfo_cos_step_f32 = arm_cos_f32(phase_inc);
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

    self->lfo_sine_f32 = 0.0f;
    self->lfo_cosine_f32 = 1.0f;
    self->lfo_renormalize_counter_u16 = 0U;
    phase90_set_lfo_rate(self, 128U);
    for (unsigned i = 0; i < 4U; ++i) {
        self->previous_input_af32[i] = 0.0f;
        self->previous_output_af32[i] = 0.0f;
    }
}

void SAB_phase90_process_block(void *state, const float *block_in, float *block_out, unsigned count)
{
    SAB_phase90_tst *self = state;
    if (count == 0U) return;
    const uint8_t speed_raw = self->intercom_parameters_aun[0].value_u8;
    if (speed_raw != self->cached_speed_raw_u8)
        phase90_set_lfo_rate(self, speed_raw);

    const float sin_step = self->lfo_sin_step_f32, cos_step = self->lfo_cos_step_f32;
    float sine = self->lfo_sine_f32, cosine = self->lfo_cosine_f32;
    unsigned renormalize = self->lfo_renormalize_counter_u16;
    for (unsigned frame = 0; frame < count; ++frame) {
        float32_t input_f32 = block_in[frame];
        float32_t input = isfinite(input_f32) ? input_f32 : 0.0f;
        if (input > 8.0f) input = 8.0f;
        if (input < -8.0f) input = -8.0f;

        const float old_sine = sine;
        sine = sine * cos_step + cosine * sin_step;
        cosine = cosine * cos_step - old_sine * sin_step;
        if (++renormalize >= 256U) {
            const float32_t magnitude_squared = sine * sine + cosine * cosine;
            const float32_t normalization = 1.0f / sqrtf(magnitude_squared);
            sine *= normalization;
            cosine *= normalization;
            renormalize = 0U;
        }

        const float32_t sweep = 0.5f + 0.5f * sine;
        const float32_t sweep_hz = PHASE90_SWEEP_MIN_HZ +
            sweep * (PHASE90_SWEEP_MAX_HZ - PHASE90_SWEEP_MIN_HZ);
        float32_t phased = input;

        for (unsigned i = 0; i < 4U; ++i) {
            const float32_t frequency_hz = sweep_hz * phase90_stage_ratio_af32[i];
            /* Bilinear first-order all-pass coefficient. The tan(x) ≈ x
             * approximation is below 0.55% over this guitar-band sweep. */
            const float32_t g = PHASE90_PI * frequency_hz / PHASE90_SAMPLE_RATE;
            /* 1/(1+g) ≈ (1-g)(1+g²)(1+g⁴); relative error is g⁸.
             * Here g <= 0.129 at 48 kHz, and smaller at 96 kHz. */
            const float g2 = g * g;
            const float m = 1.0f - g;
            const float32_t a = -(m * m) * (1.0f + g2) * (1.0f + g2 * g2);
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
        block_out[frame] = output;
    }
    self->lfo_sine_f32 = sine;
    self->lfo_cosine_f32 = cosine;
    self->lfo_renormalize_counter_u16 = (uint16_t)renormalize;
}

float32_t SAB_phase90_process(SAB_phase90_tst *self, float32_t input_f32)
{
    return SAB_fx_process_pcm_sample(self, SAB_phase90_process_block, input_f32, SAB_FX_UNIT);
}

void SAB_phase90_delete(SAB_phase90_tst *self)
{
    (void)self;
}
