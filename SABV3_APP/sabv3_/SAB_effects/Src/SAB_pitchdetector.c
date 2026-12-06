/*THIS FILE IS GENERATED! DO NOT MODIFY!
Generated on: 2024.11.29. */

#include "SAB_pitchdetector.h"
#include "SAB_fx_block.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include "SAB_biquad.h"
#include <math.h>
#include <string.h>

#define TUNER_RATE 6000U
#define TUNER_DECIMATION (SAB_EFFECT_SAMPLE_RATE_HZ / TUNER_RATE)
#define TUNER_DOT_WINDOW (PITCH_DETECTOR_BUFFER_SIZE - PITCH_DETECTOR_MAX_LAG - 1U)
#define TUNER_PRODUCTS_PER_FRAME 20U
#define TUNER_MIN_PEAK 2048.0f /* About -120 dBFS in the DSP's int32-scale audio. */

_Static_assert(SAB_EFFECT_SAMPLE_RATE_HZ % TUNER_RATE == 0U,
               "The tuner requires an integer decimation ratio");
_Static_assert((PITCH_DETECTOR_BUFFER_SIZE * TUNER_DECIMATION - 2U * SAB_EFFECT_MAX_BLOCK_SAMPLES)
               * TUNER_PRODUCTS_PER_FRAME >=
               (PITCH_DETECTOR_MAX_LAG - PITCH_DETECTOR_MIN_LAG + 3U) * TUNER_DOT_WINDOW,
               "Tuner analysis must finish before the next capture window");

void SAB_pitchdetector_delete(SAB_pitchdetector_tst *self) { (void)self; }

void SAB_pitchdetector_init( SAB_pitchdetector_tst* self){
    strcpy(self->intercom_fx_data.name, "Ptchdtcr");
	self->intercom_fx_data.color[0] = 100; 	// R
	self->intercom_fx_data.color[1] = 100;	// G
	self->intercom_fx_data.color[2] = 100;	// B
	self->intercom_fx_data.fx_state_en = FX_STATE_OFF;

	// PARAMS:
    
    add_parameter(&self->intercom_parameters_aun[0],"A4",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[1],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[2],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[3],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[4],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[5],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[6],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[7],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[8],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[9],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[10],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[11],"NONE",PARAM_TYPE_UNUSED,69);

    self->capture_bank = self->capture_count = self->decimation_phase = 0U;
    self->lag = self->dot_offset = 0U;
    self->dot_sum = 0;
    self->dc = self->peak = self->detected_freq_f32 = 0.0f;
    self->previous_centered = self->first_cross = self->last_cross = self->crossing_hz = 0.0f;
    self->crossings = 0U;
    SAB_biquad_retarget(self->input_lpf_coeffs, SAB_biquad_pitch_lp500,
                        SAB_EFFECT_REFERENCE_RATE_HZ, SAB_EFFECT_SAMPLE_RATE_HZ);
    arm_biquad_cascade_df1_init_f32(&self->input_lpf, 1, self->input_lpf_coeffs,
                                   self->input_lpf_state);
}

static float tuner_pick_pitch(const q31_t *scores)
{
    q31_t best = 0;
    for (unsigned lag = PITCH_DETECTOR_MIN_LAG; lag <= PITCH_DETECTOR_MAX_LAG; ++lag) {
        if (scores[lag] >= scores[lag - 1U] && scores[lag] >= scores[lag + 1U] && scores[lag] > best)
            best = scores[lag];
    }
    if (best < (q31_t)(TUNER_DOT_WINDOW / 2U)) return 0.0f;
    /* A short period can lose more score to an integer-lag mismatch than
     * its later multiples. Prefer the first sufficiently strong peak. */
    for (unsigned lag = PITCH_DETECTOR_MIN_LAG; lag <= PITCH_DETECTOR_MAX_LAG; ++lag) {
        const q31_t l = scores[lag - 1U], c = scores[lag], r = scores[lag + 1U];
        if (c >= l && c >= r && 20 * c >= 17 * best) {
            const q31_t denom = l - 2 * c + r;
            const float delta = denom != 0 ? 0.5f * (float)(l - r) / (float)denom : 0.0f;
            return (float)TUNER_RATE / ((float)lag + delta);
        }
    }
    return 0.0f;
}

static void tuner_analyze(SAB_pitchdetector_tst *self, unsigned budget)
{
    const q7_t *sign = self->sign_windows[self->capture_bank ^ 1U];
    while (self->lag != 0U && budget != 0U) {
        unsigned n = TUNER_DOT_WINDOW - self->dot_offset;
        if (n > budget) n = budget;
        const q7_t *a = sign + self->dot_offset;
        q31_t dot;
        arm_dot_prod_q7(a, a + self->lag, n, &dot);
        self->dot_sum += dot;
        self->dot_offset += n;
        budget -= n;
        if (self->dot_offset == TUNER_DOT_WINDOW) {
            self->scores[self->lag++] = self->dot_sum;
            self->dot_sum = 0;
            self->dot_offset = 0U;
            if (self->lag > PITCH_DETECTOR_MAX_LAG + 1U) {
                const float pitch = tuner_pick_pitch(self->scores);
                /* Refine only when crossing count agrees with the period;
                 * harmonics can produce extra crossings per fundamental. */
                const float crossing = self->crossing_hz;
                self->detected_freq_f32 = fabsf(crossing - pitch) < 0.025f * pitch ? crossing : pitch;
                self->lag = 0U;
            }
        }
    }
}

void SAB_pitchdetector_process_block(void *state, const float *input, float *output, unsigned count)
{
    SAB_pitchdetector_tst *self = state;
    if (count == 0U || count > SAB_EFFECT_MAX_BLOCK_SAMPLES) return;
    arm_biquad_cascade_df1_f32(&self->input_lpf, input, output, count);
    tuner_analyze(self, count * TUNER_PRODUCTS_PER_FRAME);
    unsigned i = self->decimation_phase;
    for (; i < count; i += TUNER_DECIMATION) {
        const float x = output[i];
        self->dc += 0.01f * (x - self->dc);
        const float centered = x - self->dc;
        const float magnitude = fabsf(centered);
        if (magnitude > self->peak) self->peak = magnitude;
        if (self->capture_count != 0U && self->previous_centered < 0.0f && centered >= 0.0f) {
            const float previous = self->previous_centered;
            self->last_cross = (float)self->capture_count - centered / (centered - previous);
            if (self->crossings++ == 0U) self->first_cross = self->last_cross;
        }
        self->previous_centered = centered;
        self->sign_windows[self->capture_bank][self->capture_count++] = centered >= 0.0f ? 1 : -1;
        if (self->capture_count == PITCH_DETECTOR_BUFFER_SIZE) {
            self->capture_count = 0U;
            if (self->peak > TUNER_MIN_PEAK) {
                self->crossing_hz = self->crossings > 1U
                    ? (float)TUNER_RATE * (float)(self->crossings - 1U) / (self->last_cross - self->first_cross)
                    : 0.0f;
                self->capture_bank ^= 1U;
                self->lag = PITCH_DETECTOR_MIN_LAG - 1U;
            } else {
                self->detected_freq_f32 = 0.0f;
            }
            self->peak = 0.0f;
            self->crossings = 0U;
        }
    }
    self->decimation_phase = i - count;
    memset(output, 0, count * sizeof(*output));
}

float32_t SAB_pitchdetector_process(SAB_pitchdetector_tst *self, float input_f32)
{
    SAB_pitchdetector_process_block(self, &input_f32, &input_f32, 1U);
    return input_f32;
}

