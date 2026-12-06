/*THIS FILE IS GENERATED! DO NOT MODIFY!
Generated on: 2024.11.29. */

#include "SAB_pitchshift.h"
#include "SAB_fx_block.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY

#include <math.h>
#include <string.h>

#define PITCH_PHASE_ONE 65536U

void SAB_pitchshift_delete(SAB_pitchshift_tst *self)
{
    (void)self;
}

static inline float pitch_read(const SAB_pitchshift_tst *self, uint32_t write, uint32_t delay)
{
    const uint32_t whole = delay >> 16;
    const float fraction = (float)(delay & (PITCH_PHASE_ONE - 1U)) * (1.0f / PITCH_PHASE_ONE);
    const uint32_t i = write >= whole ? write - whole : write + self->BufSize - whole;
    const uint32_t older = i != 0U ? i - 1U : self->BufSize - 1U;
    const float a = self->Buf[i];
    return a + fraction * (self->Buf[older] - a);
}

static void pitch_set_shift(SAB_pitchshift_tst *self, int semitones)
{
    if (semitones == self->shift_semitones) return;
    const float ratio = powf(2.0f, (float)semitones / 12.0f);
    self->delay_step = (int32_t)roundf((1.0f - ratio) * PITCH_PHASE_ONE);
    if (semitones > 0) {
        /* Filter before writing the ring: the faster read head otherwise
         * folds input above the reduced Nyquist frequency into the result. */
        const float fs = (float)SAB_EFFECT_SAMPLE_RATE_HZ;
        const float cutoff = 0.43f * fs / ratio;
        SAB_biquad_set_lpf(&self->antialias[0], fs, cutoff, 0.5411961f);
        SAB_biquad_set_lpf(&self->antialias[1], fs, cutoff, 1.3065630f);
        if (self->shift_semitones <= 0) {
            SAB_biquad_reset(&self->antialias[0]);
            SAB_biquad_reset(&self->antialias[1]);
        }
    }
    self->shift_semitones = semitones;
}

// Process Function for SAB_pitchshift_tst
void SAB_pitchshift_init( SAB_pitchshift_tst* self){
    strcpy(self->intercom_fx_data.name, "Pitcshft");
	self->intercom_fx_data.color[0] = 255; 	// R
	self->intercom_fx_data.color[1] = 0;	// G
	self->intercom_fx_data.color[2] = 0;	// B
	self->intercom_fx_data.fx_state_en = FX_STATE_OFF;

	// PARAMS:
    
    add_parameter(&self->intercom_parameters_aun[0],"VOL",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[1],"MIX",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[2],"SFT",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[3],"GAIN",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[4],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[5],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[6],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[7],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[8],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[9],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[10],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[11],"NONE",PARAM_TYPE_UNUSED,69);


    const uint32_t available = sizeof(self->Buf) / sizeof(self->Buf[0]);
    const uint32_t wanted = SAB_EFFECT_SAMPLES_FROM_48K(7000U);
    self->BufSize = (wanted < available ? wanted : available) & ~1U;
    self->WtrP = 0U;
    self->delay_phase = (int32_t)(self->BufSize * (PITCH_PHASE_ONE / 2U));
    self->delay_step = 0;
    self->fade_scale = 1.0f / (float)self->delay_phase;
    self->shift_semitones = 0;
    memset(self->Buf, 0, sizeof(self->Buf));
};

// Process Function for SAB_pitchshift_tst
void SAB_pitchshift_process_block(void *state, const float *block_in, float *block_out, unsigned count)
{
    SAB_pitchshift_tst *self = state;
    if (count == 0U) return;
    self->vol_f32   = conv_raw_to_param_value(self->intercom_parameters_aun[0].value_u8,0, 3);
    self->mix_f32   = conv_raw_to_param_value(self->intercom_parameters_aun[1].value_u8,1, 0);
    pitch_set_shift(self, (int)conv_raw_to_param_value(self->intercom_parameters_aun[2].value_u8,-12,13));
    uint32_t write = self->WtrP;
    int32_t phase = self->delay_phase;
    const int32_t period = (int32_t)(self->BufSize * PITCH_PHASE_ONE);
    const int32_t half = period / 2;
    const float wet_gain = self->vol_f32 * (1.0f - self->mix_f32);
    const float dry_gain = self->vol_f32 * self->mix_f32;

    for (unsigned base = 0; base < count;) {
        unsigned n = count - base;
        if (n > SAB_EFFECT_MAX_BLOCK_SAMPLES) n = SAB_EFFECT_MAX_BLOCK_SAMPLES;
        float filtered[SAB_EFFECT_MAX_BLOCK_SAMPLES];
        const float *ring_in = block_in + base;
        if (self->shift_semitones > 0) {
            SAB_biquad_process_block(&self->antialias[0], ring_in, filtered, n);
            SAB_biquad_process_block(&self->antialias[1], filtered, filtered, n);
            ring_in = filtered;
        }
        for (unsigned i = 0; i < n; ++i) {
            const float input = block_in[base + i];
            self->Buf[write] = ring_in[i];
            if (self->delay_step != 0) {
                /* The head that crosses the write point has zero weight.
                 * Advancing the relative delay retains fractional wrap. */
                const int32_t other = phase < half ? phase + half : phase - half;
                const int32_t distance = phase < half ? phase : period - phase;
                float w = (float)distance * self->fade_scale;
                w = w * w * (3.0f - 2.0f * w);
                const float a = pitch_read(self, write, (uint32_t)phase);
                const float b = pitch_read(self, write, (uint32_t)other);
                block_out[base + i] = dry_gain * input + wet_gain * (b + w * (a - b));
                phase += self->delay_step;
                if (phase < 0) phase += period;
                else if (phase >= period) phase -= period;
            } else {
                block_out[base + i] = self->vol_f32 * input;
            }
            if (++write == self->BufSize) write = 0U;
        }
        base += n;
    }
    self->WtrP = write;
    self->delay_phase = phase;
}

float32_t SAB_pitchshift_process(SAB_pitchshift_tst *self, float input_f32)
{
    float output;
    SAB_pitchshift_process_block(self, &input_f32, &output, 1U);
    return output;
}

