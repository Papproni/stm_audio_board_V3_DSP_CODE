/*THIS FILE IS GENERATED! DO NOT MODIFY!
Generated on: 2024.11.29. */

#include "SAB_distortion.h"
#include "SAB_fx_block.h"


#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include <math.h>
#include <string.h>

#define DISTORTION_CLIP_LEVEL 0.85f

void SAB_distortion_delete( SAB_distortion_tst* self){
    (void)self;
}

static float distortion_hard_clip(float input, const void *context)
{
    const float gain = *(const float*)context;
    const float driven = input * gain;
    if (driven > DISTORTION_CLIP_LEVEL) return DISTORTION_CLIP_LEVEL;
    if (driven < -DISTORTION_CLIP_LEVEL) return -DISTORTION_CLIP_LEVEL;
    return driven;
}


// Process Function for SAB_distortion_tst
void SAB_distortion_init( SAB_distortion_tst* self){
    strcpy(self->intercom_fx_data.name, "Dist");
	self->intercom_fx_data.color[0] = 255; 	// R
	self->intercom_fx_data.color[1] = 0;	// G
	self->intercom_fx_data.color[2] = 0;	// B
	self->intercom_fx_data.fx_state_en = FX_STATE_OFF;

	// PARAMS:
    
    add_parameter(&self->intercom_parameters_aun[0],"NONE",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[1],"NONE",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[2],"NONE",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[3],"GAIN",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[4],"NONE",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[5],"NONE",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[6],"NONE",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[7],"NONE",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[8],"NONE",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[9],"NONE",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[10],"NONE",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[11],"NONE",PARAM_TYPE_POT,69);
    self->gain_f32 = conv_raw_to_param_value(
        self->intercom_parameters_aun[3].value_u8, 1.0f, 20.0f);
    SAB_aa_stage_init(&self->distortion_aa, ((float)SAB_EFFECT_SAMPLE_RATE_HZ), 18000.0f);
};

// Process Function for SAB_distortion_tst
void SAB_distortion_process_block(void *state, const float *block_in, float *block_out, unsigned count)
{
    SAB_distortion_tst *self = state;
    for (unsigned frame = 0; frame < count; ++frame) {
        float input_f32 = block_in[frame];
        const uint8_t raw_gain = self->intercom_parameters_aun[3].value_u8;
        self->gain_f32 = conv_raw_to_param_value(raw_gain, 1.0f, 20.0f);
        float input = isfinite(input_f32) ? input_f32 : 0.0f;
        if (input > 8.0f) input = 8.0f;
        if (input < -8.0f) input = -8.0f;
        float output = SAB_aa_stage_process(&self->distortion_aa, input,
                                            distortion_hard_clip,
                                            &self->gain_f32);
        /* The reconstruction IIR can ring beyond the clipper's threshold; keep
         * the effect manager's following float-to-int32 conversion in range. */
        if (output > 0.99f) output = 0.99f;
        if (output < -0.99f) output = -0.99f;
        block_out[frame] = output;
    }
}

float32_t SAB_distortion_process(SAB_distortion_tst *self, float input_f32)
{
    return SAB_fx_process_pcm_sample(self, SAB_distortion_process_block, input_f32, SAB_FX_UNIT);
}

