#include "SAB_noisegate.h"
#include "SAB_fx_block.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include <math.h>
#include <stddef.h>
#include <string.h>

/* Largest float below +2^31, safe for the chain's float -> int32 conversion. */
#define GATE_SAMPLE_LIMIT (SAB_FX_PCM_POSITIVE_MAX / SAB_FX_PCM_FULL_SCALE)
#define GATE_PEAK_DECAY (1.0f - (1.0f - 0.9979188352992993f) * SAB_EFFECT_LEGACY_RATE_RATIO)
#define GATE_CONTROL_SLEW (0.00208f * SAB_EFFECT_LEGACY_RATE_RATIO)

static float bounded(float x,float lo,float hi)
{
    return x < lo ? lo : (x > hi ? hi : x);
}

static uint32_t time_samples(float ms)
{
    return (uint32_t)((SAB_EFFECT_SAMPLE_RATE_HZ * 0.001f)*ms+0.5f);
}

/* Called on changed controls only (or init), never once per audio sample.
 * No filter coefficients/audio buffers are needed for this gain-only gate. */
static void update_controls(SAB_noisegate_tst *self,int force)
{
    uint8_t raw[6];
    for (unsigned i=0;i<6;++i) raw[i]=self->intercom_parameters_aun[i].value_u8;
    if (!force && memcmp(raw,self->last_controls,sizeof(raw))==0) return;
    memcpy(self->last_controls,raw,sizeof(raw));
    const float threshold_db=-90.0f+78.0f*((float)raw[0]/255.0f);
    const float attack=(float)raw[1]/255.0f;
    const float release=(float)raw[2]/255.0f;
    const float hold=(float)raw[3]/255.0f;
    const float hysteresis=12.0f*((float)raw[4]/255.0f);
    self->open_target=powf(10.0f,threshold_db/20.0f);
    self->close_target=self->open_target*powf(10.0f,-hysteresis/20.0f);
    self->attack_samples=time_samples(0.1f+49.9f*attack*attack*attack);
    self->release_samples=time_samples(10.0f+1490.0f*release*release*release);
    self->hold_samples=time_samples(300.0f*hold*hold);
    self->floor_target=raw[5]==255 ? 0.0f : powf(10.0f,-96.0f*((float)raw[5]/254.0f)/20.0f);
    if (self->hold_left>self->hold_samples) self->hold_left=self->hold_samples;
    if (force) {
        self->open_threshold=self->open_target;
        self->close_threshold=self->close_target;
        self->floor=self->floor_target;
    }
}

void SAB_noisegate_init(SAB_noisegate_tst *self)
{
    /* The manager sets callbacks before calling init; leave them intact. */
    memset((char*)self+offsetof(SAB_noisegate_tst,intercom_fx_data),0,
           sizeof(*self)-offsetof(SAB_noisegate_tst,intercom_fx_data));
    strcpy(self->intercom_fx_data.name,"NoiseGate");
    self->intercom_fx_data.color[0]=100;
    self->intercom_fx_data.color[1]=180;
    self->intercom_fx_data.color[2]=220;
    self->intercom_fx_data.fx_state_en=FX_STATE_OFF;
    add_parameter(&self->intercom_parameters_aun[0], "THRS", PARAM_TYPE_POT, 98);
    add_parameter(&self->intercom_parameters_aun[1], "ATCK", PARAM_TYPE_POT, 64);
    add_parameter(&self->intercom_parameters_aun[2], "REL", PARAM_TYPE_POT, 112);
    add_parameter(&self->intercom_parameters_aun[3], "HOLD", PARAM_TYPE_POT, 80);
    add_parameter(&self->intercom_parameters_aun[4], "HYST", PARAM_TYPE_POT, 128);
    add_parameter(&self->intercom_parameters_aun[5], "RANG", PARAM_TYPE_POT, 255);
    add_parameter(&self->intercom_parameters_aun[6], "NONE", PARAM_TYPE_UNUSED, 0);
    add_parameter(&self->intercom_parameters_aun[7], "NONE", PARAM_TYPE_UNUSED, 0);
    add_parameter(&self->intercom_parameters_aun[8], "NONE", PARAM_TYPE_UNUSED, 0);
    add_parameter(&self->intercom_parameters_aun[9], "NONE", PARAM_TYPE_UNUSED, 0);
    add_parameter(&self->intercom_parameters_aun[10], "NONE", PARAM_TYPE_UNUSED, 0);
    add_parameter(&self->intercom_parameters_aun[11], "NONE", PARAM_TYPE_UNUSED, 0);
    update_controls(self,1);
    self->ramp_samples=self->release_samples;
    self->ramp_elapsed=self->ramp_samples;
    self->gain=self->floor;
}

void SAB_noisegate_process_block(void *state, const float *block_in, float *block_out, unsigned count)
{
    SAB_noisegate_tst *self = state;
    for (unsigned frame = 0; frame < count; ++frame) {
        float input = block_in[frame];
        if ((self->control_tick++ & 31U)==0U) update_controls(self,0);
        /* Slew thresholds and closed attenuation as well as the gain ramp, so
         * adjusting RANG on a closed gate doesn't create a volume step. */
        self->open_threshold+=GATE_CONTROL_SLEW*(self->open_target-self->open_threshold);
        self->close_threshold+=GATE_CONTROL_SLEW*(self->close_target-self->close_threshold);
        self->floor+=GATE_CONTROL_SLEW*(self->floor_target-self->floor);
        /* End smoothing exactly: float rounding otherwise stalls just below 1,
         * so RANG=0 never becomes a genuinely transparent no-reduction setting. */
        if (fabsf(self->floor_target-self->floor)<1.0e-4f*fmaxf(self->floor_target,1.0e-6f))
            self->floor=self->floor_target;
        if (self->floor_target==0.0f && self->floor<1.0e-9f) self->floor=0.0f;
        const float sample=isfinite(input) ? bounded(input,-GATE_SAMPLE_LIMIT,GATE_SAMPLE_LIMIT) : 0.0f;
        const float magnitude=fabsf(sample);
        /* Instant peak attack preserves detection of the first pick transient;
         * 10ms detector decay bridges waveform zero crossings. It is independent
         * of ATCK, which controls the audible opening ramp. */
        self->envelope=fmaxf(magnitude,self->envelope*GATE_PEAK_DECAY);
        if (self->envelope<1.0e-12f) self->envelope=0.0f;
        if (!self->gate_open && self->envelope>=self->open_threshold) self->gate_open=1;
        if (self->gate_open) {
            if (self->envelope>=self->close_threshold) self->hold_left=self->hold_samples;
            else if (self->hold_left>0U) --self->hold_left;
            else self->gate_open=0;
        }
        const uint32_t duration=self->gate_open ? self->attack_samples : self->release_samples;
        const float target=self->gate_open ? 1.0f : 0.0f;
        /* Reversals and timing changes start at CURRENT gain position, not zero.
         * Integer sample counting prevents slow-release floating-point drift. */
        if (self->ramp_target!=self->gate_open || self->ramp_samples!=duration) {
            self->ramp_start=self->openness;
            self->ramp_target=self->gate_open;
            self->ramp_samples=duration;
            self->ramp_elapsed=0;
        }
        if (self->openness!=target) {
            ++self->ramp_elapsed;
            if (self->ramp_elapsed>=duration) self->openness=target;
            else {
                const float t=(float)self->ramp_elapsed/(float)duration;
                self->openness=self->ramp_start+(target-self->ramp_start)*t;
            }
        }
        /* Smoothstep has zero slope at the fully open/closed ends. There is no
         * lookahead/delay or filtering of the actual audio signal. */
        const float phase=self->openness;
        const float shaped=phase*phase*(3.0f-2.0f*phase);
        self->gain=bounded(self->floor+(1.0f-self->floor)*shaped,0.0f,1.0f);
        block_out[frame] = sample*self->gain;
    }
}

float SAB_noisegate_process(SAB_noisegate_tst *self, float input)
{
    return SAB_fx_process_pcm_sample(self, SAB_noisegate_process_block, input, SAB_FX_UNIT);
}

void SAB_noisegate_delete(SAB_noisegate_tst *self)
{
    (void)self; /* No resources beyond the manager-owned instance. */
}
