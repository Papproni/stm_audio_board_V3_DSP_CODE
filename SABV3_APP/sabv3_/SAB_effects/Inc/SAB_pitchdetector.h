/*THIS FILE IS GENERATED! DO NOT MODIFY!
Generated on: 2024.11.28. */

#ifndef SAB_PITCHDETECTOR_H
#define SAB_PITCHDETECTOR_H

#include "sab_intercom.h"
#include "stdint.h"
#include "arm_math.h"
#define float32_t float

#define PITCH_DETECTOR_BUFFER_SIZE 1024U
#define PITCH_DETECTOR_MIN_LAG 12U
#define PITCH_DETECTOR_MAX_LAG 150U

// Effect: pitchdetector
typedef struct {
    void (*init)(void*);           // Function pointer to initialize the effect
    int (*process)(void*);
    void (*delete)(void*);
     
    fx_data_tst			intercom_fx_data;
	sab_fx_param_tun 	intercom_parameters_aun[NUM_OF_MAX_PARAMS];

    float32_t param_1_value;
    float32_t param_2_value;
    float32_t param_3_value;
    float32_t param_4_value;
    float32_t param_5_value;
    float32_t param_6_value;
    float32_t param_7_value;
    float32_t param_8_value;
    float32_t param_9_value;
    float32_t param_10_value;
    float32_t param_11_value;
    float32_t param_12_value;
	
    arm_biquad_casd_df1_inst_f32 input_lpf;
    float32_t input_lpf_coeffs[5], input_lpf_state[4];
    q7_t sign_windows[2][PITCH_DETECTOR_BUFFER_SIZE];
    q31_t scores[PITCH_DETECTOR_MAX_LAG + 2U];
    unsigned capture_bank, capture_count, decimation_phase;
    unsigned lag, dot_offset;
    q31_t dot_sum;
    float32_t dc, peak, detected_freq_f32;
    float32_t previous_centered, first_cross, last_cross, crossing_hz;
    unsigned crossings;
} SAB_pitchdetector_tst;


// Process Function for SAB_pitchdetector_tst
void SAB_pitchdetector_init( SAB_pitchdetector_tst* self);

// Process Function for SAB_pitchdetector_tst
float32_t SAB_pitchdetector_process( SAB_pitchdetector_tst* self, float input_f32);

// Process Function for SAB_pitchdetector_tst
void SAB_pitchdetector_delete( SAB_pitchdetector_tst* self);


#endif