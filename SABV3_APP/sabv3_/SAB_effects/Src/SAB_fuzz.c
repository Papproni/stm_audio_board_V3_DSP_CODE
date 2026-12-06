/*THIS FILE IS GENERATED! DO NOT MODIFY!
Generated on: 2024.11.29. */

#include "SAB_fuzz.h"
#include "SAB_fx_block.h"


#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY

void SAB_fuzz_delete( SAB_fuzz_tst* self){
    (void)self;
}


// Process Function for SAB_fuzz_tst
void SAB_fuzz_init( SAB_fuzz_tst* self){
    strcpy(self->intercom_fx_data.name, "Fuzz");
	self->intercom_fx_data.color[0] = 255; 	// R
	self->intercom_fx_data.color[1] = 0;	// G
	self->intercom_fx_data.color[2] = 0;	// B
	self->intercom_fx_data.fx_state_en = FX_STATE_OFF;

	// PARAMS:
    
    add_parameter(&self->intercom_parameters_aun[0],"VOL",PARAM_TYPE_POT,69);
    add_parameter(&self->intercom_parameters_aun[1],"GAIN",PARAM_TYPE_POT,69);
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

    self->ths_f32 = INT32_MAX/5/4;
    SAB_aa_stage_init(&self->clipping_aa, ((float)SAB_EFFECT_SAMPLE_RATE_HZ), 18000.0f);
};

static float32_t limit(float32_t in, float32_t min, float32_t max){
	if (in>max){
		in = max;
	}else if(in<-min){
		in = -min;
	}
	return in;
}

typedef struct {
    float gain;
    float threshold;
} SAB_fuzz_clip_context_t;

static float fuzz_clip_aa(float input, const void *context)
{
    const SAB_fuzz_clip_context_t *clip = (const SAB_fuzz_clip_context_t*)context;
    return limit(input * clip->gain, clip->threshold, clip->threshold);
}

// Process Function for SAB_fuzz_tst
void SAB_fuzz_process_block(void *state, const float *block_in, float *block_out, unsigned count)
{
    SAB_fuzz_tst *self = state;
    for (unsigned frame = 0; frame < count; ++frame) {
        float input_f32 = block_in[frame];
        self->gain_f32 		= conv_raw_to_param_value(self->intercom_parameters_aun[1].value_u8,0, 20);
        self->vol_f32		= conv_raw_to_param_value(self->intercom_parameters_aun[0].value_u8,0, 4);
        float32_t output_f32;



        const SAB_fuzz_clip_context_t clip = {self->gain_f32, self->ths_f32};
        output_f32 = SAB_aa_stage_process(&self->clipping_aa, input_f32,
        fuzz_clip_aa, &clip);

        output_f32 = output_f32*self->vol_f32;

        block_out[frame] = output_f32;
    }
}

float32_t SAB_fuzz_process(SAB_fuzz_tst *self, float input_f32)
{
    float output;
    SAB_fuzz_process_block(self, &input_f32, &output, 1U);
    return output;
}

