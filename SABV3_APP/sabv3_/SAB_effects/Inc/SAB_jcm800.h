#ifndef SAB_JCM800_H
#define SAB_JCM800_H
#include "sab_intercom.h"
#include "SAB_biquad.h"


typedef struct {
    void (*init)(void*);
    float (*process)(void*, float);
    void (*delete)(void*);
    fx_data_tst intercom_fx_data;
    sab_fx_param_tun intercom_parameters_aun[NUM_OF_MAX_PARAMS];
    /* Three physical capacitor histories; passive 3rd-order tone network. */
    float stack_a[3][3], stack_b[3], stack_c[3], stack_d, stack_z[3];
    float internal_fs;
    SAB_biquad_tst gain_network, interstage;

    float smooth[8], target[8];
    float master, master_target, level, level_target, low, low_target;
    float presence_gain, presence_z, presence_g;
    float sag, sag_attack, sag_release;
    float cathode_z, plate_z, input_z, coupling_z[2], dc_z, input_dc_z;
    float cathode_g, plate_g, input_g, coupling_g[2], dc_g;
    SAB_aa_stage_t nonlinear_aa[4];

    unsigned control_tick, guard_hits;
} SAB_jcm800_tst;

void SAB_jcm800_init(SAB_jcm800_tst *self);
float SAB_jcm800_process(SAB_jcm800_tst *self,float input);
void SAB_jcm800_delete(SAB_jcm800_tst *self);
#endif
