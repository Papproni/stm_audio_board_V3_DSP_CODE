/*THIS FILE IS GENERATED! DO NOT MODIFY!
Generated on: 2024.11.29. */

#include "SAB_boost.h"
#include "SAB_fx_block.h"


#include <math.h> // Required for the log() function
void SAB_boost_delete( SAB_boost_tst* self){
    // TODO
}


// Process Function for SAB_boost_tst
void SAB_boost_init( SAB_boost_tst* self){
    strcpy(self->intercom_fx_data.name, "Boost");
	self->intercom_fx_data.color[0] = 0; 	// R
	self->intercom_fx_data.color[1] = 200;	// G
	self->intercom_fx_data.color[2] = 100;	// B
	self->intercom_fx_data.fx_state_en = FX_STATE_OFF;

	// PARAMS:
    add_parameter(&self->intercom_parameters_aun[0],"GAIN",PARAM_TYPE_POT,69);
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
};

// Process Function for SAB_boost_tst
void SAB_boost_process_block(void *state, const float *block_in, float *block_out, unsigned count)
{
    SAB_boost_tst *self = state;
    if (count == 0U) return;
    self->param_1_value = conv_raw_to_param_value(self->intercom_parameters_aun[0].value_u8,0,5);
    self->boost_f32 = self->param_1_value;
    for (unsigned frame = 0; frame < count; ++frame) {
        float input_f32 = block_in[frame];
        block_out[frame] = input_f32*self->boost_f32;
    }
}

float32_t SAB_boost_process(SAB_boost_tst *self, float input_f32)
{
    float output;
    SAB_boost_process_block(self, &input_f32, &output, 1U);
    return output;
}

