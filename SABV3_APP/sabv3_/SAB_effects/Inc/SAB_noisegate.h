#ifndef SAB_NOISEGATE_H
#define SAB_NOISEGATE_H
#include "sab_intercom.h"

typedef struct {
    /* Keep this prefix ABI-identical to GuitarEffect. */
    void (*init)(void*);
    float (*process)(void*,float);
    void (*delete)(void*);
    fx_data_tst intercom_fx_data;
    sab_fx_param_tun intercom_parameters_aun[NUM_OF_MAX_PARAMS];
    float envelope, gain, openness;
    float open_threshold, close_threshold, open_target, close_target;
    float floor, floor_target, ramp_start;
    uint32_t attack_samples, release_samples, hold_samples, hold_left;
    uint32_t ramp_samples, ramp_elapsed, control_tick;
    uint8_t gate_open, ramp_target, last_controls[6];
} SAB_noisegate_tst;

/* 48 kHz mono, signed-int32-scale float audio, no lookahead or audio delay.
 * init preserves callbacks, resets defaults and starts closed. All state is
 * inline; delete does not free the manager-owned instance. */
void SAB_noisegate_init(SAB_noisegate_tst *self);
float SAB_noisegate_process(SAB_noisegate_tst *self,float input);
void SAB_noisegate_delete(SAB_noisegate_tst *self);
#endif
