/*THIS FILE IS GENERATED! DO NOT MODIFY!
Generated on: 2024.11.29. */

#include "SAB_tremolo.h"
#include "SAB_fx_block.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include "arm_math.h"
#include <math.h>

#define TREMOLO_SAMPLE_RATE ((float)SAB_EFFECT_SAMPLE_RATE_HZ)
#define TREMOLO_TWO_PI 6.28318530718f

static const float division_beats[7] = {
    1.0f, 0.75f, 2.0f/3.0f, 0.5f, 1.0f/3.0f, 0.25f, 0.125f
};

void SAB_tremolo_delete( SAB_tremolo_tst* self){
    (void)self;
}


// Process Function for SAB_tremolo_tst
void SAB_tremolo_init( SAB_tremolo_tst* self){
    strcpy(self->intercom_fx_data.name, "Tremolo");
	self->intercom_fx_data.color[0] = 0; 	// R
	self->intercom_fx_data.color[1] = 255;	// G
	self->intercom_fx_data.color[2] = 0;	// B
	self->intercom_fx_data.fx_state_en = FX_STATE_OFF;

	// PARAMS:
    
    add_parameter(&self->intercom_parameters_aun[0],"SPD",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[1],"DPH",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[2],"TRI",PARAM_TYPE_BTN,69);
    add_parameter(&self->intercom_parameters_aun[3],"VOL",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[4],"BPM",PARAM_TYPE_POT,102);
    add_parameter(&self->intercom_parameters_aun[5],"DIV",PARAM_TYPE_POT,0);
    add_parameter(&self->intercom_parameters_aun[6],"SYNC",PARAM_TYPE_BTN,0);
    add_parameter(&self->intercom_parameters_aun[7],"INV",PARAM_TYPE_BTN,0);
    add_parameter(&self->intercom_parameters_aun[8],"ENV",PARAM_TYPE_BTN,0);
    add_parameter(&self->intercom_parameters_aun[9],"EVR",PARAM_TYPE_POT,128);
    add_parameter(&self->intercom_parameters_aun[10],"EVD",PARAM_TYPE_POT,0);
    add_parameter(&self->intercom_parameters_aun[11],"NONE",PARAM_TYPE_UNUSED,69);

    self->phase = 0.0f;
    self->phase_inc = 0.0f;
    self->env_follower_f32 = 0.0f;
};


static float generate_triangle_wave(float phase) {
    float normalized = phase / TREMOLO_TWO_PI;
    return normalized < 0.5f ? 2.0f * normalized : 2.0f * (1.0f - normalized);
}

// Process Function for SAB_tremolo_tst
void SAB_tremolo_process_block(void *state, const float *block_in, float *block_out, unsigned count)
{
    SAB_tremolo_tst *self = state;
    for (unsigned frame = 0; frame < count; ++frame) {
        float input_f32 = block_in[frame];
        float32_t output_f32;

        const float base_rate = conv_raw_to_param_value(self->intercom_parameters_aun[0].value_u8,0.5f,10.0f);
        const float base_depth = (float)self->intercom_parameters_aun[1].value_u8 / 255.0f;
        self->signal_type_u8    = self->intercom_parameters_aun[2].value_u8;
        self->vol_f32 = conv_raw_to_param_value(self->intercom_parameters_aun[3].value_u8,0.0f,3.0f);
        self->bpm_f32 = conv_raw_to_param_value(self->intercom_parameters_aun[4].value_u8,40.0f,240.0f);
        self->division_u8 = (uint8_t)(((uint16_t)self->intercom_parameters_aun[5].value_u8 * 7U) >> 8);
        if (self->division_u8 > 6U) self->division_u8 = 6U;
        self->sync_mode_u8 = self->intercom_parameters_aun[6].value_u8 == 1U;
        self->invert_mode_u8 = self->intercom_parameters_aun[7].value_u8 == 1U;
        self->envelope_mode_u8 = self->intercom_parameters_aun[8].value_u8 == 1U;
        const uint8_t env_rate_raw = self->intercom_parameters_aun[9].value_u8;
        self->env_rate_amount_f32 = env_rate_raw <= 128U ?
            -8.0f + ((float32_t)env_rate_raw / 128.0f) * 8.0f :
            ((float32_t)(env_rate_raw - 128U) / 127.0f) * 8.0f;
        self->env_depth_amount_f32 = (float)self->intercom_parameters_aun[10].value_u8 / 255.0f;

        float32_t envelope_input = fabsf(input_f32);
        if (!(envelope_input >= 0.0f)) envelope_input = 0.0f;
        if (envelope_input > 1.0f) envelope_input = 1.0f;
        const float32_t envelope_coefficient = envelope_input > self->env_follower_f32 ? 0.0025f : 0.00025f;
        self->env_follower_f32 += (envelope_input - self->env_follower_f32) * envelope_coefficient;

        self->rate_f32 = self->sync_mode_u8 ?
            (self->bpm_f32 / (60.0f * division_beats[self->division_u8])) : base_rate;
        if (self->envelope_mode_u8)
            self->rate_f32 += self->env_follower_f32 * self->env_rate_amount_f32;
        if (self->rate_f32 < 0.1f) self->rate_f32 = 0.1f;
        if (self->rate_f32 > 40.0f) self->rate_f32 = 40.0f;
        self->depth_f32 = base_depth;
        if (self->envelope_mode_u8)
            self->depth_f32 += self->env_follower_f32 * self->env_depth_amount_f32 * (1.0f - base_depth);

        self->phase_inc = TREMOLO_TWO_PI * self->rate_f32 / TREMOLO_SAMPLE_RATE;
        self->phase += self->phase_inc;
        while (self->phase >= TREMOLO_TWO_PI) self->phase -= TREMOLO_TWO_PI;
        float32_t mod = self->signal_type_u8 == 0U ?
            0.5f + 0.5f * arm_sin_f32(self->phase) : generate_triangle_wave(self->phase);
        if (self->invert_mode_u8) mod = 1.0f - mod;
        output_f32 = input_f32 * (1.0f - self->depth_f32 + self->depth_f32 * mod) * self->vol_f32;
        block_out[frame] = output_f32;
    }
}

float32_t SAB_tremolo_process(SAB_tremolo_tst *self, float input_f32)
{
    float output;
    SAB_tremolo_process_block(self, &input_f32, &output, 1U);
    return output;
}

