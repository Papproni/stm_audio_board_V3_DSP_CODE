#ifndef SAB_JCM800_H
#define SAB_JCM800_H
#include "sab_intercom.h"
#include "SAB_biquad.h"
#include "dsp/filtering_functions.h"

typedef struct {
    void (*init)(void*);
    float (*process)(void*, float);
    void (*delete)(void*);
    fx_data_tst intercom_fx_data;
    sab_fx_param_tun intercom_parameters_aun[NUM_OF_MAX_PARAMS];
    /* Three physical capacitor histories; passive 3rd-order tone network. */
    float stack_a[3][3], stack_b[3], stack_c[3], stack_d, stack_z[3];
    float internal_fs;
    uint8_t stack_raw[3];
    arm_biquad_cascade_df2T_instance_f32 aa_up, aa_down;
    float aa_coeffs[30], aa_up_state[12], aa_down_state[12];
    SAB_biquad_tst gain_network, interstage;
    float presence_z, presence_g, presence_hf;
    float smooth[8], target[8];
    float master, master_target, level, level_target, low, low_target;
    float cathode_z, plate_z, input_z, coupling_z[2], dc_z, input_dc_z;
    float cathode_g, plate_g, input_g, coupling_g[2], dc_g;
    float sag, sag_attack, sag_release;
    float power_previous, power_root;
    float triode_previous[3];
    double triode_area[3];
    unsigned control_tick, guard_hits;
} SAB_jcm800_tst;

void SAB_jcm800_init(SAB_jcm800_tst *self);
float SAB_jcm800_process(SAB_jcm800_tst *self,float input);
void SAB_jcm800_delete(SAB_jcm800_tst *self);
#endif
