#ifndef SAB_VIOLIN_H
#define SAB_VIOLIN_H

#include "sab_intercom.h"

#define VIOLIN_IR_TAP_COUNT 128U

/* Pick-onset-triggered swell with bounded sustain, violin-body FIR, tone and bow motion.
 * Audio uses signed-int32-scale float samples at 48 kHz. */
typedef struct {
    /* Keep this prefix ABI-identical to GuitarEffect. */
    void (*init)(void*);
    float (*process)(void*,float);
    void (*delete)(void*);
    fx_data_tst intercom_fx_data;
    sab_fx_param_tun intercom_parameters_aun[NUM_OF_MAX_PARAMS];

    float detector_envelope;
    float background_envelope;
    float swell_gain;
    float sustain_gain;
    float tone_state;
    float tone_alpha;
    float bow_phase;
    float bow_lfo;
    float sustain_strength;
    float bow_depth;
    float volume_gain;
    float body_mix;
    float pick_threshold;
    float body_history[2U * VIOLIN_IR_TAP_COUNT];
    uint32_t attack_samples;
    uint32_t release_samples;
    uint32_t hold_samples;
    uint32_t hold_left;
    uint32_t control_tick;
    uint32_t body_write_index;
    uint32_t pick_cooldown_left;
    uint8_t note_active;
    uint8_t pick_armed;
    uint8_t last_controls[7];
} SAB_violin_tst;

void SAB_violin_init(SAB_violin_tst *self);
float SAB_violin_process(SAB_violin_tst *self,float input);
void SAB_violin_delete(SAB_violin_tst *self);

#endif
