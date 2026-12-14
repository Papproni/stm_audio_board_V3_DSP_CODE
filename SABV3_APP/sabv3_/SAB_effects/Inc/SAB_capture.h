#ifndef SAB_CAPTURE_H
#define SAB_CAPTURE_H

#include "sab_intercom.h"
#include "SAB_biquad.h"

#define SAB_CAPTURE_PRE_STAGES 3U
#define SAB_CAPTURE_POST_STAGES 4U

typedef struct {
    void (*init)(void*);
    float (*process)(void*, float input);
    void (*delete)(void*);
    fx_data_tst intercom_fx_data;
    sab_fx_param_tun intercom_parameters_aun[NUM_OF_MAX_PARAMS];

    SAB_biquad_tst pre[SAB_CAPTURE_PRE_STAGES];
    SAB_biquad_tst post[SAB_CAPTURE_POST_STAGES];
    float pre_gain;
    float level;
    float level_slew;
} SAB_capture_tst;

/* PRE matches input amplitude before the fitted filters and nonlinearity.
 * Byte 0 is the legacy unused slot; treat it as unity. */
static inline float SAB_capture_pre_target(uint8_t raw)
{
    if (raw == 0U || raw == 128U) return 1.0f;
    if (raw < 128U) return 1.0f / (1.0f + (128U-raw)*(3.0f/127.0f));
    return 1.0f + (raw-128U)*(3.0f/127.0f);
}

void SAB_capture_init(SAB_capture_tst *self);
float SAB_capture_process(SAB_capture_tst *self, float input_f32);
void SAB_capture_process_block(void *state, const float *input, float *output, unsigned count);
void SAB_capture_delete(SAB_capture_tst *self);

#endif
