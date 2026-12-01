/*THIS FILE IS GENERATED! DO NOT MODIFY!
Generated on: 2024.11.28. */

#ifndef SAB_TREMOLO_H
#define SAB_TREMOLO_H

#include "sab_intercom.h"
#include "stdint.h"
#define float32_t float

// Effect: tremolo
typedef struct {
    void (*init)(void*);           // Function pointer to initialize the effect
    int (*process)(void*);
    void (*delete)(void*);
     
    fx_data_tst			intercom_fx_data;
	sab_fx_param_tun 	intercom_parameters_aun[NUM_OF_MAX_PARAMS];

    // LFO
    float32_t phase;
    float32_t phase_inc;

    // CONTROL PARAMS
    float32_t rate_f32;
    float32_t depth_f32;
    uint8_t signal_type_u8;
    float32_t vol_f32;
    uint8_t sync_mode_u8;
    uint8_t invert_mode_u8;
    uint8_t envelope_mode_u8;
    float32_t bpm_f32;
    uint8_t division_u8;
    float32_t env_follower_f32;
    float32_t env_rate_amount_f32;
    float32_t env_depth_amount_f32;
} SAB_tremolo_tst;


// Process Function for SAB_tremolo_tst
void SAB_tremolo_init( SAB_tremolo_tst* self);

// Process Function for SAB_tremolo_tst
float32_t SAB_tremolo_process( SAB_tremolo_tst* self, float input_f32);

// Process Function for SAB_tremolo_tst
void SAB_tremolo_delete( SAB_tremolo_tst* self);


#endif
