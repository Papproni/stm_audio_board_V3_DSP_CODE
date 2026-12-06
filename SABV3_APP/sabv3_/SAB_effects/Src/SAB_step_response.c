/* ImRe: original filter-based cabinet approximations, not captured IRs.
 * Historical file/type names are retained for existing effect integration. */
#include "SAB_step_response.h"
#include "SAB_fx_block.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include <math.h>
#include <stddef.h>
#include <string.h>

#define CAB_SLEW 0.00208f

/* Voicing choices, not measurements of named commercial cabinets. */
typedef struct {
    float hp, resonance_hz, resonance_db, body_hz, body_db;
    float mid_hz, mid_db, upper_hz, upper_db, notch_hz, notch_db, lp;
} cabinet_profile_t;

static const cabinet_profile_t profiles[CAB_PRESET_COUNT] = {
    /* HP   resonance    low-mid      mid          upper      cone notch   LP */
    {70,  115,3.8f, 400,-2.0f, 1650,-3.0f, 2900,2.0f, 4100,-3.0f, 5200}, /* 4x12 */
    {85,  135,3.0f, 500,-1.8f, 2100,-1.5f, 3400,1.8f, 4800,-2.5f, 6000}, /* 4x10 */
    {110, 180,2.2f, 600,-1.0f, 2400, 1.5f, 4000,2.2f, 5300,-3.0f, 7000}, /* 4x8  */
    {65,  100,3.2f, 330,-2.5f, 1500,-1.5f, 2700,1.5f, 3900,-3.0f, 5000}, /* 2x12 */
    {80,  125,2.5f, 450,-1.0f, 1900, 0.5f, 3400,1.2f, 4700,-2.0f, 6200}, /* 2x10 */
    {55,   90,4.0f, 280,-2.0f, 1200,-2.0f, 2400,1.0f, 3600,-2.5f, 4700}  /* 1x12 */
};

unsigned SAB_step_response_normalize_parameters(sab_fx_param_tun *params,int changed_index)
{
    unsigned selected=0;
    int found=0;
    if (changed_index>=2 && changed_index<8 && params[changed_index].value_u8!=0) {
        selected=(unsigned)(changed_index-2);
        found=1;
    }
    if (!found) {
        for (unsigned i=0;i<CAB_PRESET_COUNT;++i) {
            if (params[2+i].value_u8!=0) { selected=i; found=1; break; }
        }
    }
    if (!found && changed_index>=2 && changed_index<8) selected=(unsigned)(changed_index-2);
    for (unsigned i=0;i<CAB_PRESET_COUNT;++i) params[2+i].value_u8=(uint8_t)(i==selected);
    return selected;
}

static void apply_coefficients(SAB_biquad_tst *f,const float c[5],float amount)
{
    f->b0+=amount*(c[0]-f->b0);
    f->b1+=amount*(c[1]-f->b1);
    f->b2+=amount*(c[2]-f->b2);
    f->a1+=amount*(-c[3]-f->a1);
    f->a2+=amount*(-c[4]-f->a2);
}

/* Output saturator: exact unity below the knee, continuous slope at the knee,
 * smooth rational approach to the ceiling. Replaces the hard ±0.99 chop that
 * clicked on every waveform peak of a distorted input. */
static float saturate(float x,float knee,float ceiling)
{
    float a=fabsf(x);
    if (a<=knee) return x;
    float d=a-knee, span=ceiling-knee;
    float y=knee+d*span/(span+d);
    return x<0.0f ? -y : y;
}

static void design_profile(SAB_step_response_tst *self,unsigned index)
{
    const cabinet_profile_t *p=&profiles[index];
    float (*c)[5]=self->coefficients[index];
    const float fs=self->sample_rate_f32;
    SAB_biquad_coeffs(c[0],SAB_BIQUAD_HPF,fs,p->hp,0.7071f,0);
    SAB_biquad_coeffs(c[1],SAB_BIQUAD_PEAK,fs,p->resonance_hz,1.0f,p->resonance_db);
    SAB_biquad_coeffs(c[2],SAB_BIQUAD_PEAK,fs,p->body_hz,0.8f,p->body_db);
    SAB_biquad_coeffs(c[3],SAB_BIQUAD_PEAK,fs,p->mid_hz,0.85f,p->mid_db);
    SAB_biquad_coeffs(c[4],SAB_BIQUAD_PEAK,fs,p->upper_hz,1.0f,p->upper_db);
    SAB_biquad_coeffs(c[5],SAB_BIQUAD_PEAK,fs,p->notch_hz,1.5f,p->notch_db);
    SAB_biquad_coeffs(c[6],SAB_BIQUAD_LPF,fs,p->lp,0.5411961f,0);
    SAB_biquad_coeffs(c[7],SAB_BIQUAD_LPF,fs,p->lp,1.3065630f,0);
}

void SAB_step_response_restore_parameters(SAB_step_response_tst *self)
{
    self->cab_preset_en=(cab_preset_t)SAB_step_response_normalize_parameters(self->intercom_parameters_aun,-1);
    for (unsigned i=0;i<CAB_PRESET_COUNT;++i)
        self->previous_buttons[i]=self->intercom_parameters_aun[2+i].value_u8;
    self->input_gain_f32=(float)self->intercom_parameters_aun[0].value_u8*(2.0f/255.0f);
    self->output_gain_f32=(float)self->intercom_parameters_aun[1].value_u8*(2.0f/255.0f);
    for (unsigned i=0;i<SAB_CAB_FILTERS;++i)
        apply_coefficients(&self->filters[i],self->coefficients[self->cab_preset_en][i],1.0f);
}

void SAB_step_response_init(SAB_step_response_tst *self)
{
    memset((char*)self+offsetof(SAB_step_response_tst,intercom_fx_data),0,
           sizeof(*self)-offsetof(SAB_step_response_tst,intercom_fx_data));
    strcpy(self->intercom_fx_data.name,"ImRe");
    self->intercom_fx_data.color[0]=0;
    self->intercom_fx_data.color[1]=200;
    self->intercom_fx_data.color[2]=100;
    self->intercom_fx_data.fx_state_en=FX_STATE_OFF;
    add_parameter(&self->intercom_parameters_aun[0], "In", PARAM_TYPE_POT, 128);
    add_parameter(&self->intercom_parameters_aun[1], "Out", PARAM_TYPE_POT, 128);
    add_parameter(&self->intercom_parameters_aun[2], "4x12", PARAM_TYPE_BTN, 1);
    add_parameter(&self->intercom_parameters_aun[3], "4x10", PARAM_TYPE_BTN, 0);
    add_parameter(&self->intercom_parameters_aun[4], "4x8", PARAM_TYPE_BTN, 0);
    add_parameter(&self->intercom_parameters_aun[5], "2x12", PARAM_TYPE_BTN, 0);
    add_parameter(&self->intercom_parameters_aun[6], "2x10", PARAM_TYPE_BTN, 0);
    add_parameter(&self->intercom_parameters_aun[7], "1x12", PARAM_TYPE_BTN, 0);
    add_parameter(&self->intercom_parameters_aun[8], "NONE", PARAM_TYPE_UNUSED, 0);
    add_parameter(&self->intercom_parameters_aun[9], "NONE", PARAM_TYPE_UNUSED, 0);
    add_parameter(&self->intercom_parameters_aun[10], "NONE", PARAM_TYPE_UNUSED, 0);
    add_parameter(&self->intercom_parameters_aun[11], "NONE", PARAM_TYPE_UNUSED, 0);
    self->sample_rate_f32=((float)SAB_EFFECT_SAMPLE_RATE_HZ);
    for (unsigned p=0;p<CAB_PRESET_COUNT;++p) design_profile(self,p);
    SAB_step_response_restore_parameters(self);
}

static void update_selection(SAB_step_response_tst *self)
{
    int changed=0, preferred=-1, any=0;
    for (unsigned i=0;i<CAB_PRESET_COUNT;++i) {
        const uint8_t raw=self->intercom_parameters_aun[2+i].value_u8;
        if (raw!=self->previous_buttons[i]) changed=1;
        if (raw) any=1;
        if (raw && !self->previous_buttons[i] && preferred<0) preferred=(int)(2+i);
    }
    if (!changed) return;
    if (!any) preferred=2+(int)self->cab_preset_en;
    self->cab_preset_en=(cab_preset_t)SAB_step_response_normalize_parameters(self->intercom_parameters_aun,preferred);
    for (unsigned i=0;i<CAB_PRESET_COUNT;++i)
        self->previous_buttons[i]=self->intercom_parameters_aun[2+i].value_u8;
}

static float slew_gain(float current,float target)
{
    float next=current+CAB_SLEW*(target-current);
    if (fabsf(next-target)<1.0e-5f*fmaxf(target,1.0e-5f)) next=target;
    return next;
}

void SAB_step_response_process_block(void *state, const float *block_in, float *block_out, unsigned count)
{
    SAB_step_response_tst *self = state;
    if (count == 0U) return;
    update_selection(self);
    const float input_target = (float)self->intercom_parameters_aun[0].value_u8 * (2.0f / 255.0f);
    const float output_target = (float)self->intercom_parameters_aun[1].value_u8 * (2.0f / 255.0f);
    for (unsigned i = 0; i < count; ++i) {
        const float input = block_in[i];
        float x = isfinite(input) ? fmaxf(-8.0f, fminf(8.0f, input)) : 0.0f;
        self->input_gain_f32 = slew_gain(self->input_gain_f32, input_target);
        block_out[i] = x * (self->input_gain_f32 * CAB_HEADROOM);
    }
    /* Run the independent filter stages across the array. Coefficients
     * still slew once per frame inside each stage. */
    for (unsigned stage = 0; stage < SAB_CAB_FILTERS; ++stage) {
        if (stage == SAB_CAB_FILTERS - 2U) {
            for (unsigned i = 0; i < count; ++i)
                block_out[i] = saturate(block_out[i], 0.75f, 0.90f);
        }
        SAB_biquad_tst *filter = &self->filters[stage];
        const float *target = self->coefficients[self->cab_preset_en][stage];
        for (unsigned i = 0; i < count; ++i) {
            apply_coefficients(filter, target, CAB_SLEW);
            block_out[i] = SAB_biquad_process(filter, block_out[i]);
        }
    }
    for (unsigned i = 0; i < count; ++i) {
        self->output_gain_f32 = slew_gain(self->output_gain_f32, output_target);
        const float x = saturate(block_out[i] * self->output_gain_f32, 0.85f, 0.99f);
        block_out[i] = fmaxf(-0.99f, fminf(0.99f, x));
    }
}

float SAB_step_response_process(SAB_step_response_tst *self, float input)
{
    return SAB_fx_process_pcm_sample(self, SAB_step_response_process_block, input, SAB_FX_UNIT);
}

void SAB_step_response_delete(SAB_step_response_tst *self)
{
    (void)self; /* Inline state only; manager owns the instance. */
}