/* Original SSS-inspired clean amp approximation; see ../DUMBLE.md. */
#ifndef SAB_DUMBLE_H
#define SAB_DUMBLE_H
#include "sab_intercom.h"
#include "SAB_biquad.h"

typedef struct {
    /* Keep this prefix ABI-identical to GuitarEffect. */
    void (*init)(void*);
    float (*process)(void*, float);
    void (*delete)(void*);
    fx_data_tst intercom_fx_data;
    sab_fx_param_tun intercom_parameters_aun[NUM_OF_MAX_PARAMS];
    SAB_biquad_tst low, high, bass, mid, treble, presence, dc, cab;
    SAB_biquad_tst up[2], down[2];
    SAB_biquad_tst interstage;
    float low_table[6][5], high_table[6][5];
    float smooth[12], target[12];
    float previous, envelope;
    float bass_split_state, bass_split_g;
    float body_bias, edge_bias;
    float bass_mix, mid_mix, treble_mix, presence_mix, cab_mix;
    float drive, makeup, volume;
    unsigned control_tick;
    unsigned controls_settled;
} SAB_dumble_tst;

/* 48 kHz, signed int32-scale float samples (not normalized float audio).
 * init resets DSP and defaults while preserving manager callback pointers.
 * No SDRAM or additional heap allocation. delete does not free the instance.
 */
void SAB_dumble_init(SAB_dumble_tst *self);
float SAB_dumble_process(SAB_dumble_tst *self, float input);
void SAB_dumble_delete(SAB_dumble_tst *self);
#endif
