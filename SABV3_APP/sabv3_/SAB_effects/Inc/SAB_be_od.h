/* Circuit-informed Friedman BE-OD / Thermionic Distortion approximation.
 * See ../BE-OD.md; four cascaded gain stages, tight/input filtering,
 * diode-feedback shaping, trim-controlled final gain, LED limit and EQ. */
#ifndef SAB_BE_OD_H
#define SAB_BE_OD_H
#include "sab_intercom.h"
#include "SAB_biquad.h"

#define SAB_BE_OD_FILTER_STEPS 16U

typedef struct {
    /* ABI-identical prefix to GuitarEffect. */
    void (*init)(void*);
    float (*process)(void*, float input);
    void (*delete)(void*);
    fx_data_tst intercom_fx_data;
    sab_fx_param_tun intercom_parameters_aun[NUM_OF_MAX_PARAMS];

    SAB_biquad_tst input_lpf, tight, stage2_hpf, stage2_smooth;
    SAB_biquad_tst stage3_hpf, stage3_smooth, presence;
    SAB_biquad_tst treble, bass, output_hpf;
    SAB_biquad_tst up[2], down[2];
    SAB_biquad_tst tight_table[SAB_BE_OD_FILTER_STEPS + 1U];
    SAB_biquad_tst presence_table[SAB_BE_OD_FILTER_STEPS + 1U];
    SAB_biquad_tst treble_table[SAB_BE_OD_FILTER_STEPS + 1U];
    SAB_biquad_tst bass_table[SAB_BE_OD_FILTER_STEPS + 1U];
    float smooth[7], target[7];
    float previous_input;
    float stage2_gain, stage4_gain, volume;
    unsigned control_tick;
    unsigned controls_settled;
} SAB_be_od_tst;

/* 48 kHz int32-scale-float interface. All mutable state is inline. */
void SAB_be_od_init(SAB_be_od_tst *self);
float SAB_be_od_process(SAB_be_od_tst *self, float input);
void SAB_be_od_delete(SAB_be_od_tst *self);
#endif
