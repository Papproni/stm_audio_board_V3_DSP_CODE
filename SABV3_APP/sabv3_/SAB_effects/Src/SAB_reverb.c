/*THIS FILE IS GENERATED! DO NOT MODIFY!
Generated on: 2024.11.29. */

#include "SAB_reverb.h"
#include "SAB_fx_block.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include <math.h>
#include <string.h>

#define REVERB_SHIMMER_MIN_SAMPLES SAB_EFFECT_SAMPLES_FROM_48K(32U)
#define REVERB_SHIMMER_MIN_DELAY ((float)REVERB_SHIMMER_MIN_SAMPLES)
#define REVERB_SHIMMER_WINDOW fminf((float)SAB_EFFECT_SAMPLES_FROM_48K(512), \
    (float)(REVERB_SHIMMER_BUFFER_SIZE - 1U) - REVERB_SHIMMER_MIN_DELAY)
#define REVERB_SHIMMER_FEEDBACK 0.35f

static float32_t shimmer_read(const SAB_reverb_tst *self, unsigned write, float32_t delay_f32)
{
    float32_t position = (float32_t)write - delay_f32;
    if (position < 0.0f) position += (float32_t)REVERB_SHIMMER_BUFFER_SIZE;
    const uint16_t index0 = (uint16_t)position;
    const uint16_t index1 = (uint16_t)((index0 + 1U) % REVERB_SHIMMER_BUFFER_SIZE);
    const float32_t fraction = position - (float32_t)index0;
    return self->shimmer_buffer_f32[index0] * (1.0f - fraction) +
           self->shimmer_buffer_f32[index1] * fraction;
}

static float32_t shimmer_shift(const SAB_reverb_tst *self, unsigned write, float32_t phase0)
{
    float32_t phase1 = phase0 + 0.5f;
    if (phase1 >= 1.0f) phase1 -= 1.0f;
    const float32_t delay0 = REVERB_SHIMMER_MIN_DELAY + REVERB_SHIMMER_WINDOW * (1.0f - phase0);
    const float32_t delay1 = REVERB_SHIMMER_MIN_DELAY + REVERB_SHIMMER_WINDOW * (1.0f - phase1);
    const float32_t weight0 = phase0 < 0.5f ? 1.0f - 2.0f * phase0 : 2.0f * phase0 - 1.0f;
    return shimmer_read(self, write, delay0) * weight0 +
           shimmer_read(self, write, delay1) * (1.0f - weight0);
}

static inline unsigned delay_span(unsigned pos, unsigned limit, unsigned count)
{
    /* A shortened TIME still reads the previous head once, then wraps. */
    const unsigned span = pos < limit ? limit - pos : 1U;
    return count < span ? count : span;
}

static inline void comb_block(const float *input, float *sum, float *ring,
                              uint32_t *head, float gain, unsigned limit,
                              unsigned count, unsigned first)
{
    unsigned pos = *head;
    for (unsigned base = 0; base < count;) {
        const unsigned n = delay_span(pos, limit, count - base);
        float *delay = ring + pos;
        /* Within this span, delay slots are independent across frames. */
#ifdef __GNUC__
#pragma GCC unroll 4
#endif
        for (unsigned i = 0; i < n; ++i) {
            const float tap = delay[i];
            delay[i] = tap * gain + input[base + i];
            if (first) sum[base + i] = tap;
            else sum[base + i] += tap;
        }
        base += n;
        pos += n;
        if (pos >= limit) pos = 0;
    }
    *head = pos;
}

static inline void allpass_block(float *wet, float *ring, uint32_t *head,
                                 float gain, unsigned limit, unsigned count,
                                 float input_scale)
{
    unsigned pos = *head;
    for (unsigned base = 0; base < count;) {
        const unsigned n = delay_span(pos, limit, count - base);
        float *delay = ring + pos;
#ifdef __GNUC__
#pragma GCC unroll 4
#endif
        for (unsigned i = 0; i < n; ++i) {
            const float x = wet[base + i] * input_scale;
            const float y = delay[i] + (-gain) * x;
            delay[i] = y * gain + x;
            wet[base + i] = y;
        }
        base += n;
        pos += n;
        if (pos >= limit) pos = 0;
    }
    *head = pos;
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
void SAB_reverb_process_block(void *state, const float *block_in, float *block_out, unsigned count)
{
    SAB_reverb_tst *self = state;
    if (count == 0U) return;
    self->wet_f32 	= conv_raw_to_param_value(self->intercom_parameters_aun[0].value_u8,0,1);
    self->time_f32 	= conv_raw_to_param_value(self->intercom_parameters_aun[1].value_u8,0,1);
    self->shimmer_amount_f32 = self->intercom_parameters_aun[2].value_u8 == 1U ? REVERB_SHIMMER_FEEDBACK : 0.0f;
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

    const double dry = 1.0 - self->wet_f32;
    const float phase_step = 1.0f / REVERB_SHIMMER_WINDOW;
    const unsigned ring_size = REVERB_SHIMMER_BUFFER_SIZE;
    unsigned write = self->shimmer_write_u16;
    float phase = self->shimmer_phase_f32;
    float last_wet = self->shimmer_last_wet_f32;
    float tank[SAB_EFFECT_MAX_BLOCK_SAMPLES], wet[SAB_EFFECT_MAX_BLOCK_SAMPLES];
    for (unsigned base = 0; base < count;) {
        unsigned n = count - base;
        if (n > SAB_EFFECT_MAX_BLOCK_SAMPLES) n = SAB_EFFECT_MAX_BLOCK_SAMPLES;
        const float *input = block_in + base;
        const float *tank_input = input;
        if (self->shimmer_amount_f32 != 0.0f) {
            /* Leave one sample for the interpolator's newer tap. Neither tap
             * can see a write from this chunk, so read before running the tank. */
            if (n >= REVERB_SHIMMER_MIN_SAMPLES) n = REVERB_SHIMMER_MIN_SAMPLES - 1U;
            for (unsigned i = 0; i < n; ++i) {
                tank[i] = input[i] + self->shimmer_amount_f32 *
                    shimmer_shift(self, (write + i) % ring_size, phase);
                phase += phase_step;
                if (phase >= 1.0f) phase -= 1.0f;
            }
            tank_input = tank;
        } else {
            /* No pitch interpolation in bypass, but keep the phase and delay
             * history running so switching SHM back on behaves as before. */
            for (unsigned i = 0; i < n; ++i) {
                phase += phase_step;
                if (phase >= 1.0f) phase -= 1.0f;
            }
        }
        comb_block(tank_input, wet, self->cfbuf0, &self->cf0_p, self->cf0_g, self->cf0_lim, n, 1);
        comb_block(tank_input, wet, self->cfbuf1, &self->cf1_p, self->cf1_g, self->cf1_lim, n, 0);
        comb_block(tank_input, wet, self->cfbuf2, &self->cf2_p, self->cf2_g, self->cf2_lim, n, 0);
        comb_block(tank_input, wet, self->cfbuf3, &self->cf3_p, self->cf3_g, self->cf3_lim, n, 0);
        allpass_block(wet, self->apbuf0, &self->ap0_p, self->ap0_g, self->ap0_lim, n, 0.25f);
        allpass_block(wet, self->apbuf1, &self->ap1_p, self->ap1_g, self->ap1_lim, n, 1.0f);
        allpass_block(wet, self->apbuf2, &self->ap2_p, self->ap2_g, self->ap2_lim, n, 1.0f);

        self->shimmer_buffer_f32[write] = last_wet;
        write = (write + 1U) % ring_size;
        const unsigned first = n - 1U < ring_size - write ? n - 1U : ring_size - write;
        memcpy(self->shimmer_buffer_f32 + write, wet, first * sizeof(float));
        memcpy(self->shimmer_buffer_f32, wet + first, (n - 1U - first) * sizeof(float));
        write = (write + n - 1U) % ring_size;
        last_wet = wet[n - 1U];
        for (unsigned i = 0; i < n; ++i)
            block_out[base + i] = dry * input[i] + self->wet_f32 * wet[i];
        base += n;
    }
    self->shimmer_write_u16 = (uint16_t)write;
    self->shimmer_phase_f32 = phase;
    self->shimmer_last_wet_f32 = last_wet;
}

float32_t SAB_reverb_process(SAB_reverb_tst *self, float input_f32)
{
    float output;
    SAB_reverb_process_block(self, &input_f32, &output, 1U);
    return output;
}

