#include "SAB_violin.h"
#include "SAB_fx_block.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include <math.h>
#include <stddef.h>
#include <string.h>

#define VIOLIN_FS ((float)SAB_EFFECT_SAMPLE_RATE_HZ)
#define VIOLIN_PI 3.14159265358979323846f
#define VIOLIN_INPUT_LIMIT (SAB_FX_PCM_POSITIVE_MAX / SAB_FX_PCM_FULL_SCALE)
#define VIOLIN_OUTPUT_MIN (-1.0f)
#define VIOLIN_OUTPUT_MAX (SAB_FX_PCM_POSITIVE_MAX / SAB_FX_PCM_FULL_SCALE)
#define VIOLIN_OPEN_LEVEL 0.0025f
#define VIOLIN_THRESHOLD_MIN 0.00025f
#define VIOLIN_THRESHOLD_MAX 0.08f
#define VIOLIN_ENV_ATTACK (0.0206f * SAB_EFFECT_LEGACY_RATE_RATIO) /* approximately 1 ms */
#define VIOLIN_ENV_RELEASE (0.0002975f * SAB_EFFECT_LEGACY_RATE_RATIO) /* approximately 70 ms */
#define VIOLIN_BACKGROUND_ATTACK (0.00104f * SAB_EFFECT_LEGACY_RATE_RATIO) /* approximately 20 ms */
#define VIOLIN_BACKGROUND_RELEASE (0.0001f * SAB_EFFECT_LEGACY_RATE_RATIO) /* approximately 200 ms */
#define VIOLIN_GAIN_UP (0.00208f * SAB_EFFECT_LEGACY_RATE_RATIO) /* approximately 10 ms */
#define VIOLIN_GAIN_DOWN (0.00052f * SAB_EFFECT_LEGACY_RATE_RATIO) /* approximately 40 ms */
#define VIOLIN_BOW_RATE 4.2f

#include "SAB_violin_ir.inc"

static float clampf_local(float value,float low,float high)
{
    if (value<low) return low;
    if (value>high) return high;
    return value;
}

static uint32_t ms_to_samples(float milliseconds)
{
    return (uint32_t)(VIOLIN_FS*milliseconds*0.001f+0.5f);
}

/* This runs at init or on a changed control snapshot, not once per sample. */
static void update_controls(SAB_violin_tst *self,int force)
{
    uint8_t raw[7];
    for (unsigned i=0;i<7;i++) raw[i]=self->intercom_parameters_aun[i].value_u8;
    if (!force && memcmp(raw,self->last_controls,sizeof(raw))==0) return;
    memcpy(self->last_controls,raw,sizeof(raw));

    const float attack=(float)raw[0]/255.0f;
    const float sustain=(float)raw[1]/255.0f;
    const float bow=(float)raw[2]/255.0f;
    const float tone=(float)raw[3]/255.0f;
    const float volume=(float)raw[4]/255.0f;
    const float body=(float)raw[5]/255.0f;
    const float threshold=(float)raw[6]/255.0f;

    self->attack_samples=ms_to_samples(8.0f+792.0f*attack*attack);
    self->release_samples=ms_to_samples(80.0f+700.0f*sustain);
    self->hold_samples=ms_to_samples(80.0f+350.0f*sustain);
    self->sustain_strength=3.0f*sustain;
    self->bow_depth=0.15f*bow;
    self->volume_gain=2.0f*volume;
    self->body_mix=0.75f*body;
    self->pick_threshold=VIOLIN_THRESHOLD_MIN*expf(logf(VIOLIN_THRESHOLD_MAX/VIOLIN_THRESHOLD_MIN)*threshold);

    /* A smooth perceptual sweep from a dark 1.2 kHz to a bright 11 kHz. */
    const float cutoff=1200.0f*expf(2.2154f*tone);
    self->tone_alpha=1.0f-expf(-2.0f*VIOLIN_PI*cutoff/VIOLIN_FS);
}

void SAB_violin_init(SAB_violin_tst *self)
{
    /* Preserve manager-installed callbacks; clear only effect-owned state. */
    memset((char*)self+offsetof(SAB_violin_tst,intercom_fx_data),0,
           sizeof(*self)-offsetof(SAB_violin_tst,intercom_fx_data));
    strcpy(self->intercom_fx_data.name,"Violin");
    self->intercom_fx_data.color[0]=155;
    self->intercom_fx_data.color[1]=100;
    self->intercom_fx_data.color[2]=210;
    self->intercom_fx_data.fx_state_en=FX_STATE_OFF;

    add_parameter(&self->intercom_parameters_aun[0],"ATCK",PARAM_TYPE_POT,160);
    add_parameter(&self->intercom_parameters_aun[1],"SUST",PARAM_TYPE_POT,192);
    add_parameter(&self->intercom_parameters_aun[2],"BOW",PARAM_TYPE_POT,48);
    add_parameter(&self->intercom_parameters_aun[3],"TONE",PARAM_TYPE_POT,190);
    add_parameter(&self->intercom_parameters_aun[4],"VOL",PARAM_TYPE_POT,128);
    add_parameter(&self->intercom_parameters_aun[5],"BODY",PARAM_TYPE_POT,160);
    add_parameter(&self->intercom_parameters_aun[6],"THRS",PARAM_TYPE_POT,96);
    add_parameter(&self->intercom_parameters_aun[7],"NONE",PARAM_TYPE_UNUSED,0);
    add_parameter(&self->intercom_parameters_aun[8],"NONE",PARAM_TYPE_UNUSED,0);
    add_parameter(&self->intercom_parameters_aun[9],"NONE",PARAM_TYPE_UNUSED,0);
    add_parameter(&self->intercom_parameters_aun[10],"NONE",PARAM_TYPE_UNUSED,0);
    add_parameter(&self->intercom_parameters_aun[11],"NONE",PARAM_TYPE_UNUSED,0);

    self->sustain_gain=1.0f;
    self->pick_armed=1U;
    update_controls(self,1);
}

void SAB_violin_process_block(void *state, const float *block_in, float *block_out, unsigned count)
{
    SAB_violin_tst *self = state;
    for (unsigned frame = 0; frame < count; ++frame) {
        float input = block_in[frame];
        if ((self->control_tick++&31U)==0U) update_controls(self,0);

        const float normalized=isfinite(input) ? clampf_local(input,-VIOLIN_INPUT_LIMIT,VIOLIN_INPUT_LIMIT) : 0.0f;
        const float magnitude=fabsf(normalized);
        const float detector_coefficient=(magnitude>self->detector_envelope) ?
            VIOLIN_ENV_ATTACK : VIOLIN_ENV_RELEASE;
        self->detector_envelope+=detector_coefficient*(magnitude-self->detector_envelope);
        const float background_coefficient=(magnitude>self->background_envelope) ?
            VIOLIN_BACKGROUND_ATTACK : VIOLIN_BACKGROUND_RELEASE;
        self->background_envelope+=background_coefficient*(magnitude-self->background_envelope);

        if (self->pick_cooldown_left>0U) --self->pick_cooldown_left;
        if (!self->pick_armed && self->pick_cooldown_left==0U &&
            self->detector_envelope<=self->background_envelope*1.2f+self->pick_threshold*0.2f)
            self->pick_armed=1U;
        if (self->pick_armed && self->pick_cooldown_left==0U &&
            self->detector_envelope>=self->pick_threshold &&
            self->detector_envelope>self->background_envelope*1.8f+self->pick_threshold*0.25f) {
            self->pick_armed=0U;
            self->pick_cooldown_left=ms_to_samples(25.0f);
            self->note_active=1;
            self->hold_left=0;
            self->swell_gain=0.0f;
        }
        if (self->note_active) {
            if (self->detector_envelope>=VIOLIN_OPEN_LEVEL) self->hold_left=0;
            else if (self->hold_left<self->hold_samples) ++self->hold_left;
            else self->note_active=0;
        }

        if (self->note_active) {
            self->swell_gain+=1.0f/(float)self->attack_samples;
            if (self->swell_gain>1.0f) self->swell_gain=1.0f;
        } else if (self->swell_gain>0.0f) {
            self->swell_gain-=1.0f/(float)self->release_samples;
            if (self->swell_gain<0.0f) self->swell_gain=0.0f;
        }

        float sustain_target=1.0f;
        if (self->note_active && self->sustain_strength>0.0f) {
            const float deficit=clampf_local((0.08f-self->detector_envelope)/0.08f,0.0f,1.0f);
            sustain_target+=self->sustain_strength*deficit;
        }
        const float gain_coefficient=(sustain_target>self->sustain_gain) ? VIOLIN_GAIN_UP : VIOLIN_GAIN_DOWN;
        self->sustain_gain+=gain_coefficient*(sustain_target-self->sustain_gain);
        self->sustain_gain=clampf_local(self->sustain_gain,1.0f,4.0f);

        const uint32_t write=self->body_write_index;
        self->body_history[write]=normalized;
        self->body_history[write+VIOLIN_IR_TAP_COUNT]=normalized;
        float body_output=0.0f;
        if (self->body_mix>0.0f) {
            for (uint32_t k=0;k<VIOLIN_IR_TAP_COUNT;++k)
                body_output+=violin_ir_taps[k]*self->body_history[write+VIOLIN_IR_TAP_COUNT-k];
        }
        self->body_write_index=write+1U;
        if (self->body_write_index==VIOLIN_IR_TAP_COUNT) self->body_write_index=0U;
        const float colored=normalized+self->body_mix*(body_output-normalized);
        self->tone_state+=self->tone_alpha*(colored-self->tone_state);
        self->bow_phase+=VIOLIN_BOW_RATE/VIOLIN_FS;
        if (self->bow_phase>=1.0f) self->bow_phase-=1.0f;
        const float triangle=1.0f-4.0f*fabsf(self->bow_phase-0.5f);
        self->bow_lfo+=0.004f*(triangle-self->bow_lfo);
        const float bow_gain=1.0f+self->bow_depth*self->bow_lfo;
        const float swell=self->swell_gain*self->swell_gain*(3.0f-2.0f*self->swell_gain);
        float output=self->tone_state*swell*self->sustain_gain*bow_gain*self->volume_gain;
        if (!isfinite(output)) output=0.0f;
        block_out[frame] = clampf_local(output,VIOLIN_OUTPUT_MIN,VIOLIN_OUTPUT_MAX);
    }
}

float SAB_violin_process(SAB_violin_tst *self, float input)
{
    return SAB_fx_process_pcm_sample(self, SAB_violin_process_block, input, SAB_FX_UNIT);
}

void SAB_violin_delete(SAB_violin_tst *self)
{
    (void)self; /* No resources beyond the manager-owned instance. */
}
