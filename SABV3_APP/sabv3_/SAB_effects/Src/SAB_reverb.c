/*THIS FILE IS GENERATED! DO NOT MODIFY!
Generated on: 2024.11.29. */

#include "SAB_reverb.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include <math.h>
#include <string.h>

#define REVERB_SHIMMER_MIN_DELAY ((float)SAB_EFFECT_SAMPLES_FROM_48K(32))
#define REVERB_SHIMMER_WINDOW fminf((float)SAB_EFFECT_SAMPLES_FROM_48K(512), \
    (float)(REVERB_SHIMMER_BUFFER_SIZE - 1U) - REVERB_SHIMMER_MIN_DELAY)
#define REVERB_SHIMMER_FEEDBACK 0.35f

static float32_t shimmer_read(const SAB_reverb_tst* self, float32_t delay_f32)
{
    float32_t position = (float32_t)self->shimmer_write_u16 - delay_f32;
    while (position < 0.0f) position += (float32_t)REVERB_SHIMMER_BUFFER_SIZE;
    while (position >= (float32_t)REVERB_SHIMMER_BUFFER_SIZE) position -= (float32_t)REVERB_SHIMMER_BUFFER_SIZE;
    const uint16_t index0 = (uint16_t)position;
    const uint16_t index1 = (uint16_t)((index0 + 1U) % REVERB_SHIMMER_BUFFER_SIZE);
    const float32_t fraction = position - (float32_t)index0;
    return self->shimmer_buffer_f32[index0] * (1.0f - fraction) +
           self->shimmer_buffer_f32[index1] * fraction;
}

static float32_t shimmer_shift(SAB_reverb_tst* self, float32_t input_f32)
{
    self->shimmer_buffer_f32[self->shimmer_write_u16] = input_f32;
    const float32_t phase0 = self->shimmer_phase_f32;
    float32_t phase1 = phase0 + 0.5f;
    if (phase1 >= 1.0f) phase1 -= 1.0f;
    const float32_t delay0 = REVERB_SHIMMER_MIN_DELAY + REVERB_SHIMMER_WINDOW * (1.0f - phase0);
    const float32_t delay1 = REVERB_SHIMMER_MIN_DELAY + REVERB_SHIMMER_WINDOW * (1.0f - phase1);
    const float32_t weight0 = phase0 < 0.5f ? 1.0f - 2.0f * phase0 : 2.0f * phase0 - 1.0f;
    const float32_t shifted = shimmer_read(self, delay0) * weight0 +
                               shimmer_read(self, delay1) * (1.0f - weight0);
    self->shimmer_phase_f32 += 1.0f / REVERB_SHIMMER_WINDOW;
    if (self->shimmer_phase_f32 >= 1.0f) self->shimmer_phase_f32 -= 1.0f;
    self->shimmer_write_u16++;
    if (self->shimmer_write_u16 >= REVERB_SHIMMER_BUFFER_SIZE) self->shimmer_write_u16 = 0U;
    return shifted;
}

float32_t do_comb(float32_t inSample,float32_t* buffer,uint32_t* cf_ptr,float32_t cf_g, int cf_lim) {
	float32_t readback = buffer[*cf_ptr];
	float32_t new = readback*cf_g + inSample;
	buffer[*cf_ptr] = new;
	(*cf_ptr)++;
	if (*cf_ptr>=cf_lim) *cf_ptr = 0;
	return readback;
}


float32_t do_allpass(float32_t inSample,float32_t* buffer, uint32_t* ap_ptr, float32_t ap0_g, int ap_lim) {
	float32_t readback = buffer[*ap_ptr];
	readback += (-ap0_g) * inSample;
	float32_t new = readback*ap0_g + inSample;
	buffer[*ap_ptr] = new;
	(*ap_ptr)++;
	if (*ap_ptr >= ap_lim) *ap_ptr=0;
	return readback;
}

void SAB_reverb_delete( SAB_reverb_tst* self){
    // TODO
}


// Process Function for SAB_delay_tst
void SAB_reverb_init( SAB_reverb_tst* self){
    strcpy(self->intercom_fx_data.name, "Reverb");
	self->intercom_fx_data.color[0] = 0; 	// R
	self->intercom_fx_data.color[1] = 0;	// G
	self->intercom_fx_data.color[2] = 255;	// B
	self->intercom_fx_data.fx_state_en = FX_STATE_OFF;

	// PARAMS:
	add_parameter(&self->intercom_parameters_aun[0],"WET",	PARAM_TYPE_POT,	69);
	add_parameter(&self->intercom_parameters_aun[1],"TIME",	PARAM_TYPE_POT,	120);
	add_parameter(&self->intercom_parameters_aun[2],"SHM",	PARAM_TYPE_BTN,	0);
	add_parameter(&self->intercom_parameters_aun[3],"NONE",	PARAM_TYPE_UNUSED,	0);
	add_parameter(&self->intercom_parameters_aun[4],"NONE",	PARAM_TYPE_UNUSED,	10);
	add_parameter(&self->intercom_parameters_aun[5],"NONE",	PARAM_TYPE_UNUSED,	10);
    add_parameter(&self->intercom_parameters_aun[6],"NONE", PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[7],"NONE", PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[8],"NONE", PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[9],"NONE", PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[10],"NONE",PARAM_TYPE_UNUSED,69);
    add_parameter(&self->intercom_parameters_aun[11],"NONE",PARAM_TYPE_UNUSED,69);

	//feedback defines as of Schroeder
	self->cf0_g = 	0.805;
	self->cf1_g	=	0.827; 
	self->cf2_g	=	0.783;
	self->cf3_g	=	0.764;
    self->ap0_g =	0.7;
	self->ap1_g =	0.7; 
	self->ap2_g =	0.7;
	//buffer-pointer
	self->shimmer_amount_f32 = 0.0f;
	self->shimmer_last_wet_f32 = 0.0f;
	self->shimmer_phase_f32 = 0.0f;
	self->shimmer_write_u16 = 0U;
	memset(self->shimmer_buffer_f32, 0, sizeof(self->shimmer_buffer_f32));
	self->cf0_p=0;
	self->cf1_p=0;
	self->cf2_p=0;
	self->cf3_p=0;
	self->ap0_p=0;
	self->ap1_p=0;
	self->ap2_p=0;

	// float32_t cfbuf0[l_CB0], cfbuf1[l_CB1], cfbuf2[l_CB2], cfbuf3[l_CB3];
    // float32_t apbuf0[l_AP0], apbuf1[l_AP1], apbuf2[l_AP2];
	self->cfbuf0 = (float32_t*)sdram_malloc_float32_t_array(l_CB0);
	self->cfbuf1 = (float32_t*)sdram_malloc_float32_t_array(l_CB1);
	self->cfbuf2 = (float32_t*)sdram_malloc_float32_t_array(l_CB2);
	self->cfbuf3 = (float32_t*)sdram_malloc_float32_t_array(l_CB3);
	self->apbuf0 = (float32_t*)sdram_malloc_float32_t_array(l_AP0);
	self->apbuf1 = (float32_t*)sdram_malloc_float32_t_array(l_AP1);
	self->apbuf2 = (float32_t*)sdram_malloc_float32_t_array(l_AP2);
	memset(self->cfbuf0, 0, l_CB0 * sizeof(float32_t));
	memset(self->cfbuf1, 0, l_CB1 * sizeof(float32_t));
	memset(self->cfbuf2, 0, l_CB2 * sizeof(float32_t));
	memset(self->cfbuf3, 0, l_CB3 * sizeof(float32_t));
	memset(self->apbuf0, 0, l_AP0 * sizeof(float32_t));
	memset(self->apbuf1, 0, l_AP1 * sizeof(float32_t));
	memset(self->apbuf2, 0, l_AP2 * sizeof(float32_t));
	// for(uint32_t i = 0; i<10000;i++){
	// 	if(i<l_CB0){
	// 		self->cfbuf0[i] = 0;
	// 	}
	// 	if(i<l_CB1){
	// 		self->cfbuf1[i] = 0;
	// 	}
	// 	if(i<l_CB2){
	// 		self->cfbuf2[i] = 0;
	// 	}
	// 	if(i<l_CB3){
	// 		self->cfbuf3[i] = 0;
	// 	}
	// 	if(i<l_AP0){
	// 		self->apbuf0[i] = 0;
	// 	}
	// 	if(i<l_AP1){
	// 		self->apbuf1[i] = 0;
	// 	}
	// 	if(i<l_AP2){
	// 		self->apbuf2[i] = 0;
	// 	}
	// }
};

// Process Function for SAB_delay_tst
float32_t SAB_reverb_process( SAB_reverb_tst* self, float input_f32){

	float32_t output_f32;

	self->wet_f32 	= conv_raw_to_param_value(self->intercom_parameters_aun[0].value_u8,0,1);
	self->time_f32 	= conv_raw_to_param_value(self->intercom_parameters_aun[1].value_u8,0,1);
	self->shimmer_amount_f32 = self->intercom_parameters_aun[2].value_u8 == 1U ? REVERB_SHIMMER_FEEDBACK : 0.0f;
	const float32_t shimmer_feedback = shimmer_shift(self, self->shimmer_last_wet_f32) * self->shimmer_amount_f32;
	const float32_t tank_input = input_f32 + shimmer_feedback;

	self->cf0_lim = (int)(self->time_f32*(l_CB0-1));
	self->cf1_lim = (int)(self->time_f32*(l_CB1-1));
	self->cf2_lim = (int)(self->time_f32*(l_CB2-1));
	self->cf3_lim = (int)(self->time_f32*(l_CB3-1));
	self->ap0_lim = (int)(self->time_f32*(l_AP0-1));
	self->ap1_lim = (int)(self->time_f32*(l_AP1-1));
	self->ap2_lim = (int)(self->time_f32*(l_AP2-1));
	if (self->cf0_lim < 1) self->cf0_lim = 1;
	if (self->cf1_lim < 1) self->cf1_lim = 1;
	if (self->cf2_lim < 1) self->cf2_lim = 1;
	if (self->cf3_lim < 1) self->cf3_lim = 1;
	if (self->ap0_lim < 1) self->ap0_lim = 1;
	if (self->ap1_lim < 1) self->ap1_lim = 1;
	if (self->ap2_lim < 1) self->ap2_lim = 1;

	
	//Do_Comb0(input_f32)
	float32_t comb0 = do_comb(tank_input,self->cfbuf0,&self->cf0_p,self->cf0_g,self->cf0_lim);
	//Do_Comb1(input_f32)
	float32_t comb1 = do_comb(tank_input,self->cfbuf1,&self->cf1_p,self->cf1_g,self->cf1_lim);
	//Do_Comb2(input_f32)
	float32_t comb2 = do_comb(tank_input,self->cfbuf2,&self->cf2_p,self->cf2_g,self->cf2_lim);
	//Do_Comb3(input_f32)
	float32_t comb3 = do_comb(tank_input,self->cfbuf3,&self->cf3_p,self->cf3_g,self->cf3_lim);
	float32_t newsample = (comb0+comb1+comb2+comb3)/4.0;
	//Do_Allpass0(newsample);
	float32_t allpass0 = do_allpass(newsample,self->apbuf0,&self->ap0_p,self->ap0_g,self->ap0_lim);
	//Do_Allpass1(newsample);
	float32_t allpass1 = do_allpass(allpass0,self->apbuf1,&self->ap1_p,self->ap1_g,self->ap1_lim);
	//Do_Allpass2(newsample);
	float32_t allpass2 = do_allpass(allpass1,self->apbuf2,&self->ap2_p,self->ap2_g,self->ap2_lim);
//
	self->shimmer_last_wet_f32 = allpass2;
	output_f32 = (1.0-self->wet_f32)*input_f32 + self->wet_f32*allpass2;

    return output_f32;
};

