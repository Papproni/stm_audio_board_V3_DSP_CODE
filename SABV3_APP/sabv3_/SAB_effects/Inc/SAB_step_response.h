#ifndef SAB_STEP_RESPONSE_H
#define SAB_STEP_RESPONSE_H
#include "sab_intercom.h"
#include "SAB_biquad.h"

typedef enum {
    CAB_PRESET_4X12 = 0,
    CAB_PRESET_4X10,
    CAB_PRESET_4X8,
    CAB_PRESET_2X12,
    CAB_PRESET_2X10,
    CAB_PRESET_1X12,
    CAB_PRESET_COUNT
} cab_preset_t;

#define SAB_CAB_FILTERS 8
/* Internal headroom after the In pot: the bass-resonance peaks make a hot
 * upstream (distorted) signal exceed full scale inside the filter chain, and
 * the final guard used to hard-chop it. Gain staging keeps the chain linear
 * below the saturator knee; unity In/Out is ~-3.6 dB quieter than the old
 * clipping behaviour by design. */
#define CAB_HEADROOM 0.65f

typedef struct {
    void (*init)(void*);
    float (*process)(void*,float);
    void (*delete)(void*);
    fx_data_tst intercom_fx_data;
    sab_fx_param_tun intercom_parameters_aun[NUM_OF_MAX_PARAMS];
    float sample_rate_f32;
    SAB_biquad_tst filters[SAB_CAB_FILTERS];
    float coefficients[CAB_PRESET_COUNT][SAB_CAB_FILTERS][5];
    float input_gain_f32, output_gain_f32;
    cab_preset_t cab_preset_en;
    uint8_t previous_buttons[CAB_PRESET_COUNT];
} SAB_step_response_tst;

/* Exactly one of params[2..7] remains 1. changed_index is zero-based, or -1
 * for a bulk preset load. IRQ-safe: only bounded byte operations, no DSP math.
 * A newly enabled button wins; clicking the only active button keeps it on.
 * Invalid bulk masks choose the first enabled cabinet, or 4x12 if all off. */
unsigned SAB_step_response_normalize_parameters(sab_fx_param_tun *params,int changed_index);
/* Apply a complete restored control block to a newly created instance. */
void SAB_step_response_restore_parameters(SAB_step_response_tst *self);
void SAB_step_response_init(SAB_step_response_tst *self);
float SAB_step_response_process(SAB_step_response_tst *self,float input);
void SAB_step_response_delete(SAB_step_response_tst *self);
#endif