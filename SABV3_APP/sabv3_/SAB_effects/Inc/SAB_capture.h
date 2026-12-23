#ifndef SAB_CAPTURE_H
#define SAB_CAPTURE_H

#include "sab_intercom.h"
#include "SAB_biquad.h"
#include <math.h>
#include <string.h>
#define SAB_CAPTURE_POST_EQ 1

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
    unsigned eq_first;
    float eq_mix[4], eq_state[6];
} SAB_capture_tst;

/* Kept in the exported header so every generated model uses the same EQ.
 * LEVL, measured controls and PRE retain their existing slot numbers. */
static inline void SAB_capture_eq_init(SAB_capture_tst *self, unsigned first)
{
    static char labels[4][5] = {"BASS", "MID", "TREB", "PRES"};
    self->eq_first = first;
    memset(self->eq_state, 0, sizeof(self->eq_state));
    memset(self->eq_mix, 0, sizeof(self->eq_mix));
    for (unsigned i = 0; i < 4; ++i)
        add_parameter(&self->intercom_parameters_aun[first+i], labels[i], PARAM_TYPE_POT, 128);
    for (unsigned i = first+4; i < NUM_OF_MAX_PARAMS; ++i)
        add_parameter(&self->intercom_parameters_aun[i], "NONE", PARAM_TYPE_UNUSED, 0);
}

static inline float SAB_capture_eq_mix(uint8_t raw)
{
    /* 10^(dB/20)-1 at 1 dB intervals; no transcendental calls in the ISR. */
    static const float gain[25] = {
        -.74881136f,-.71816171f,-.68377223f,-.64518661f,-.60189283f,-.55331641f,
        -.49881277f,-.43765867f,-.36904266f,-.29205422f,-.20567177f,-.10874906f,
        0,.12201845f,.25892541f,.41253754f,.58489319f,.77827941f,.99526231f,
        1.23872114f,1.51188643f,1.81838293f,2.16227766f,2.54813389f,2.98107171f};
    if (raw == 255) return gain[24];
    float pos = raw < 128 ? raw*(12.0f/128) : 12.0f+(raw-128)*(12.0f/127);
    unsigned i = (unsigned)pos;
    return gain[i]+(pos-i)*(gain[i+1]-gain[i]);
}

static inline float SAB_capture_eq_bell(float *s, float x, float b, float a1)
{
    /* Constant-peak bandpass, Q=1. Mix into dry to make a bell. */
    float y = b*x+s[0];
    s[0] = s[1]-a1*y;
    s[1] = -b*x-(1.0f-2.0f*b)*y;
    return y;
}

static inline void SAB_capture_eq_block(SAB_capture_tst *self, float *audio, unsigned count)
{
    float *mix = self->eq_mix, *s = self->eq_state;
    const sab_fx_param_tun *pots = self->intercom_parameters_aun+self->eq_first;
    float target[4];
    unsigned active = 0;
    for (unsigned k = 0; k < 4; ++k) {
        target[k] = SAB_capture_eq_mix(pots[k].value_u8);
        active |= target[k]!=0.0f || mix[k]!=0.0f;
    }
    if (!active) return; /* exact dry bypass at centre */
    for (unsigned i = 0; i < count; ++i) {
        for (unsigned k = 0; k < 4; ++k) {
            mix[k] += .001301236f*(target[k]-mix[k]);
            if (fabsf(target[k]-mix[k]) < .0001f) mix[k] = target[k];
        }
        /* 96 kHz: 120 Hz low shelf, 800 Hz and 3.2 kHz bells, 6.5 kHz high shelf. */
        float x = audio[i];
        float d = .00391164991f*(x-s[0]);
        x += mix[0]*(s[0]+d);
        s[0] += 2*d;
        x += mix[1]*SAB_capture_eq_bell(s+1,x,.025500677f,-1.94632761f);
        x += mix[3]*SAB_capture_eq_bell(s+3,x,.09416667f,-1.77207740f);
        d = .177617579f*(x-s[5]);
        audio[i] = x+mix[2]*(x-s[5]-d);
        s[5] += 2*d;
    }
    if (mix[0]==0 && mix[1]==0 && mix[2]==0 && mix[3]==0)
        memset(s,0,sizeof(self->eq_state));
}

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
