#ifndef SAB_PHASE90_H
#define SAB_PHASE90_H

#include "sab_intercom.h"
#include <stdint.h>

#define float32_t float

typedef struct {
    void (*init)(void*);
    float32_t (*process)(void*, float32_t input);
    void (*delete)(void*);
    fx_data_tst intercom_fx_data;
    sab_fx_param_tun intercom_parameters_aun[NUM_OF_MAX_PARAMS];

    float32_t lfo_phase_f32;
    float32_t lfo_phase_inc_f32;
    float32_t lfo_sine_f32;
    float32_t lfo_cosine_f32;
    float32_t lfo_sin_step_f32;
    float32_t lfo_cos_step_f32;
    uint8_t cached_speed_raw_u8;
    uint16_t lfo_renormalize_counter_u16;
    float32_t previous_input_af32[4];
    float32_t previous_output_af32[4];
} SAB_phase90_tst;

void SAB_phase90_init(SAB_phase90_tst *self);
float32_t SAB_phase90_process(SAB_phase90_tst *self, float32_t input_f32);
void SAB_phase90_delete(SAB_phase90_tst *self);

#endif
