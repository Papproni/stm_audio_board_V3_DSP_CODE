/* TS808 circuit-informed model; see ../TS808.md. */
#ifndef SAB_TS808_H
#define SAB_TS808_H
#include "sab_intercom.h"
#include "SAB_biquad.h"

typedef struct {
    float b0, a1, previous_x, previous_y;
} SAB_ts808_onepole_tst;

typedef struct {
    /* ABI-identical prefix to GuitarEffect. */
    void (*init)(void*);
    float (*process)(void*, float);
    void (*delete)(void*);
    fx_data_tst intercom_fx_data;
    sab_fx_param_tun intercom_parameters_aun[NUM_OF_MAX_PARAMS];
    SAB_biquad_tst up[2], down[2], tone;
    SAB_ts808_onepole_tst coupling[2], clipping_hp, output_hp;
    float tone_target[5];
    float drive, drive_target, level, level_target;
    float feedback_g, output_level;
    float previous_input, feedback_history;
    unsigned control_tick;
    uint8_t last_tone;
    uint8_t controls_settled;
} SAB_ts808_tst;

/* Fixed 48 kHz; int32-scale floats, not normalized +/-1 input.
 * init preserves manager callbacks, resets all audio state and defaults.
 * All mutable state is inline; no SDRAM or secondary heap allocations. */
void SAB_ts808_init(SAB_ts808_tst *self);
float SAB_ts808_process(SAB_ts808_tst *self, float input);
void SAB_ts808_delete(SAB_ts808_tst *self);
#endif
