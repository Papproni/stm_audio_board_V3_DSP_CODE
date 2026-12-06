/* Circuit-informed 2203 preamp plus lightweight power stage; no cabinet. */
#include "SAB_jcm800.h"
#include "SAB_fx_block.h"
#include "dsp/filtering_functions.h"

#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include <stddef.h>
#include <string.h>
#include <math.h>
#include "SAB_tanh_lookup.h"
#define JCM800_SAMPLE_RATE ((float)SAB_EFFECT_SAMPLE_RATE_HZ)

/* The codec wrapper represents about 2 V peak as full-scale Q31. */
#define JCM800_OUTPUT_GAIN 0.5f

static float bounded(float x,float lo,float hi) { return x<lo?lo:x>hi?hi:x; }
static inline float lp(float x,float *z,float g)
{
    float v=(x-*z)*g, y=v+*z;
    *z=y+v;
    return y;
}
static inline float pole(float hz,float fs)
{
    float k=3.14159265358979323846f*hz/fs;
    /* Circuit one-pole BLT without prewarp. */
    return k/(1+k);
}
static float slew(float x,float target,float amount)
{
    x+=amount*(target-x);
    /* Float increments stall before an absolute 1e-6 near unity/4x.
     * Snap within a relative window wider than that accumulation floor. */
    return fabsf(x-target)<1e-5f*(1+fabsf(target))?target:x;
}

/* Lightweight triode-like shapers at the native effect rate. The cold
 * clipper is asymmetric; this is a tone approximation, not a load-line solve. */
static float tube_shape(unsigned stage,float x)
{
    /* Lower the saturation knees while preserving each stage's small-signal
     * slope, so overdrive begins earlier without adding clean gain. */
    if(stage==0U) return 60.0f*SAB_tanh_lookup((55.0f/60.0f)*bounded(x,-32.0f,32.0f));
    if(stage==1U) {
        const float bias=0.35f;
        const float drive=1.0f; /* retains about 7.1 V/V small-signal slope */
        /* Table-interpolated tanh at the bias, preserving zero output at rest. */
        const float offset=0.336374432f;
        const float arg = drive*(bounded(x,-32.0f,32.0f)+bias);
        return 8.0f*(SAB_tanh_lookup(arg)-offset);
    }
    return 62.0f*SAB_tanh_lookup((43.0f/62.0f)*bounded(x,-32.0f,32.0f));
}

static float aa_tube_shape(float input, const void *context)
{
    const unsigned stage = *(const unsigned*)context;
    return tube_shape(stage, input);
}

static float aa_output_limiter(float input, const void *context)
{
    (void)context;
    return 1.25f*SAB_tanh_lookup(0.8f*input);
}

static double contact(double r) { return r<1.0?1.0:r; }
static double logpot(double t) { return (pow(81.0,t)-1.0)/80.0; }

/* Node order A(slope), T(treble top), B(treble bottom/bass top),
 * M(bass bottom/mid top), W(mid wiper), O(treble wiper/output).
 * Capacitors: T-source 470p, A-B 22n, A-W 22n. History z=h/Gc
 * gives dimensionless, topology-preserving capacitor voltage memory.
 * Gauss-Jordan runs only when controls change, NEVER per audio substep. */
static void branch(double g[6][10],unsigned i,int j,double y)
{
    g[i][i]+=y;
    if(j>=0) { g[j][j]+=y; g[i][j]-=y; g[j][i]-=y; }
}
static void stack_design(SAB_jcm800_tst *s)
{
    double g[6][10]={{0}};
    const double gc[3]={2.0*s->internal_fs*470e-12,
        2.0*s->internal_fs*22e-9,2.0*s->internal_fs*22e-9};
    double b=logpot(s->smooth[1]/255.0);
    double m=s->smooth[2]/255.0;
    double t=s->smooth[3]/255.0;
    branch(g,0,-1,1.0/33000); g[0][9]=1.0/33000;
    branch(g,1,-1,gc[0]); g[1][9]=gc[0];
    branch(g,0,2,gc[1]); branch(g,0,4,gc[2]);
    branch(g,1,5,1.0/contact(220000*(1-t)));
    branch(g,5,2,1.0/contact(220000*t));
    branch(g,2,3,1.0/contact(1000000*b));
    branch(g,3,4,1.0/contact(22000*(1-m)));
    branch(g,4,-1,1.0/contact(22000*m)); branch(g,5,-1,1e-6);
    g[1][6]=gc[0];
    g[0][7]=gc[1]; g[2][7]=-gc[1];
    g[0][8]=gc[2]; g[4][8]=-gc[2];
    for(unsigned k=0;k<6;k++) {
        unsigned pivot=k;
        for(unsigned i=k+1;i<6;i++) if(fabs(g[i][k])>fabs(g[pivot][k])) pivot=i;
        if(pivot!=k) for(unsigned j=0;j<10;j++) { double v=g[k][j];g[k][j]=g[pivot][j];g[pivot][j]=v; }
        double inv=1.0/g[k][k];
        for(unsigned j=k;j<10;j++) g[k][j]*=inv;
        for(unsigned i=0;i<6;i++) if(i!=k) {
            double q=g[i][k];
            for(unsigned j=k;j<10;j++) g[i][j]-=q*g[k][j];
        }
    }
    for(unsigned j=0;j<3;j++) {
        s->stack_c[j]=(float)g[5][6+j];
        s->stack_a[0][j]=(float)(2*g[1][6+j]-(j==0));
        s->stack_a[1][j]=(float)(2*(g[0][6+j]-g[2][6+j])-(j==1));
        s->stack_a[2][j]=(float)(2*(g[0][6+j]-g[4][6+j])-(j==2));
    }
    s->stack_d=(float)g[5][9];
    s->stack_b[0]=(float)(2*(g[1][9]-1));
    s->stack_b[1]=(float)(2*(g[0][9]-g[2][9]));
    s->stack_b[2]=(float)(2*(g[0][9]-g[4][9]));
}

static float stack_process(SAB_jcm800_tst *s,float x)
{
    float y=s->stack_d*x,next[3];
    for(unsigned i=0;i<3;i++) {
        y+=s->stack_c[i]*s->stack_z[i];
        next[i]=s->stack_b[i]*x;
        for(unsigned j=0;j<3;j++) next[i]+=s->stack_a[i][j]*s->stack_z[j];
    }
    memcpy(s->stack_z,next,sizeof(next));
    return y;
}
static void gain_design(SAB_jcm800_tst *s)
{
    /* 470k||470p, then upper GAIN resistance||1n bright cap,
     * lower GAIN resistance to ground; 38k nominal V1a output Z.
     * C3 coupling is separated (its ~5Hz pole is well below this network).
     * 1-ohm pot-end contact avoids a redundant Nyquist pole at full gain. */
    double lower=1000000*logpot(s->smooth[0]/255.0);
    double upper=contact(1000000-lower);
    double r=contact(38000*(1-s->smooth[7])+lower);
    double t=470000*470e-12,u=upper*1e-9;
    float b[3]={(float)lower,(float)(lower*(t+u)),(float)(lower*t*u)};
    float a[3]={(float)(r+470000+upper),(float)(r*(t+u)+470000*u+upper*t),(float)(r*t*u)};
    SAB_biquad_set_analog(&s->gain_network,s->internal_fs,b,a);
}
static void read_controls(SAB_jcm800_tst *s)
{
    unsigned changed[8]={0};
    const float old_master_raw=s->target[5];
    for(unsigned i=0;i<8;i++) {
        float target=s->intercom_parameters_aun[i].value_u8;
        if(i==7) target=target!=0?1.0f:0.0f;
        s->target[i]=target;
        float old=s->smooth[i];
        s->smooth[i]+=0.125f*(target-old);
        if(fabsf(s->smooth[i]-target)<0.001f) s->smooth[i]=target;
        changed[i]=(s->smooth[i]!=old);
    }
    if(changed[1] || changed[2] || changed[3]) stack_design(s);
    if(changed[0] || changed[7]) gain_design(s);
    s->presence_gain=0.75f+1.25f*(s->smooth[4]/255.0f);

    /* Endpoint-snapping sample-rate amplitude smoothing is separate from
     * circuit resistance smoothing. MAST drives the power-stage model. */
    if(s->target[5]!=old_master_raw || s->control_tick==0)
        s->master_target=(float)logpot(s->target[5]/255.0);
    float level=s->target[6]/128.0f;
    s->level_target=level*level;
    s->low_target=s->target[7]!=0?1.0f:0.0f;
}

void SAB_jcm800_init(SAB_jcm800_tst *self)
{
    memset((char*)self+offsetof(SAB_jcm800_tst,intercom_fx_data),0,
           sizeof(*self)-offsetof(SAB_jcm800_tst,intercom_fx_data));
    strcpy(self->intercom_fx_data.name,"JCM800");
    self->intercom_fx_data.color[0]=210;
    self->intercom_fx_data.color[1]=170;
    self->intercom_fx_data.color[2]=65;
    self->intercom_fx_data.fx_state_en=FX_STATE_OFF;
    const char *names[8]={"GAIN","BASS","MID","TREB","PRES","MAST","LEVL","LOW"};
    const uint8_t defaults[8]={160,96,192,160,160,160,128,0};
    for(unsigned i=0;i<12;i++)
        add_parameter(&self->intercom_parameters_aun[i],(char*)(i<8?names[i]:"NONE"),
                      i<7?PARAM_TYPE_POT:i==7?PARAM_TYPE_BTN:PARAM_TYPE_UNUSED,i<8?defaults[i]:0);
    self->internal_fs=JCM800_SAMPLE_RATE;

    for(unsigned i=0;i<8;i++) self->smooth[i]=self->target[i]=defaults[i];
    stack_design(self); gain_design(self); read_controls(self);
    self->master=self->master_target; self->level=self->level_target;
    self->low=self->low_target;
    self->input_g=pole(24000,self->internal_fs);
    self->cathode_g=pole(221.0f,self->internal_fs);
    self->plate_g=pole(42000,self->internal_fs);
    self->coupling_g[0]=pole(1.0f/(6.2831853f*22e-9f*1508000),self->internal_fs);
    self->coupling_g[1]=pole(1.0f/(6.2831853f*22e-9f*978000),self->internal_fs);
    /* V1b -> V2a: 88k nominal plate source Z, 470k||470p series,
     * 470k grid return and 76p linearized Miller shunt (1.6p+44*1.7p).
     * DC normalization avoids re-counting the LUT's 940k plate loading. */
    const double rs=88000,r=470000,rl=470000,tc=r*470e-12,tm=rl*76e-12;
    const double norm=(rs+r+rl)/(r+rl);
    float ib[3]={(float)(rl*norm),(float)(rl*tc*norm),0};
    float ia[3]={(float)(rs+r+rl),(float)(rs*(tc+tm)+r*tm+rl*tc),(float)(rs*tc*tm)};
    SAB_biquad_set_analog(&self->interstage,self->internal_fs,ib,ia);
    self->dc_g=pole(12.0f,((float)SAB_EFFECT_SAMPLE_RATE_HZ));
    self->presence_g=pole(2500.0f,JCM800_SAMPLE_RATE);
    self->sag_attack=1.0f/(0.008f*JCM800_SAMPLE_RATE);
    self->sag_release=1.0f/(0.120f*JCM800_SAMPLE_RATE);
    for(unsigned i=0;i<4U;i++)
        SAB_aa_stage_init(&self->nonlinear_aa[i],JCM800_SAMPLE_RATE,18000.0f);

}

static void jcm800_biquad_block(SAB_biquad_tst *filter, float *samples, unsigned count)
{
    /* SAB stores subtractive feedback; CMSIS uses additive feedback. */
    const float coeffs[5] = {filter->b0, filter->b1, filter->b2, -filter->a1, -filter->a2};
    float history[2] = {filter->z1, filter->z2};
    const arm_biquad_cascade_df2T_instance_f32 cascade = {1U, history, coeffs};
    arm_biquad_cascade_df2T_f32(&cascade, samples, samples, count);
    filter->z1 = history[0];
    filter->z2 = history[1];
}

void SAB_jcm800_process_block(void *state, const float *block_in, float *block_out, unsigned count)
{
    SAB_jcm800_tst *s = state;
    const unsigned stage0 = 0U, stage1 = 1U, stage2 = 2U;
    for (unsigned base = 0; base < count;) {
        /* Stop at control updates: the gain and tone networks may change
         * there. Keep each independent stage's history in sample order. */
        const unsigned tick = s->control_tick++ & 31U;
        if (tick == 0U) read_controls(s);
        unsigned n = 32U - tick;
        if (n > count - base) n = count - base;
        if (n > SAB_EFFECT_MAX_BLOCK_SAMPLES) n = SAB_EFFECT_MAX_BLOCK_SAMPLES;
        s->control_tick += n - 1U;
        float interstage[SAB_EFFECT_MAX_BLOCK_SAMPLES];
        for (unsigned frame = 0; frame < n; ++frame) {
            const float input = block_in[base + frame];
            s->low = slew(s->low, s->low_target, 0.004f);
            /* Normalize BEFORE bounding so FLT_MAX cannot overflow the tube chain.
             * Bad upstream samples become silence, without poisoning recursive state. */
            float x=isfinite(input)?bounded(input,-8,8):0;
            /* Codec DC protection before the high-gain nonlinear chain: otherwise
             * constant offsets excite float anti-imaging limit cycles at full gain. */
            x-=lp(x,&s->input_dc_z,s->dc_g);
            const float raw=2.0f*x;
            float v=lp(raw,&s->input_z,s->input_g);
            v-=0.609f*lp(v,&s->cathode_z,s->cathode_g);
            v=SAB_aa_stage_process(&s->nonlinear_aa[0],v,aa_tube_shape,&stage0);
            v=lp(v,&s->plate_z,s->plate_g);
            v-=lp(v,&s->coupling_z[0],s->coupling_g[0]);
            v+=s->low*(raw-v); /* LOW jack bypasses V1a and C3. */
            interstage[frame] = v;
        }
        jcm800_biquad_block(&s->gain_network, interstage, n);
        for (unsigned frame = 0; frame < n; ++frame) {
            float v=SAB_aa_stage_process(&s->nonlinear_aa[1],interstage[frame],aa_tube_shape,&stage1); /* Cold clipper. */
            v-=lp(v,&s->coupling_z[1],s->coupling_g[1]);
            interstage[frame] = v;
        }
        jcm800_biquad_block(&s->interstage, interstage, n);
        for (unsigned frame = 0; frame < n; ++frame) {
            float v = interstage[frame];
            s->master = slew(s->master, s->master_target, 0.004f);
            s->level = slew(s->level, s->level_target, 0.004f);
            v=SAB_aa_stage_process(&s->nonlinear_aa[2],v,aa_tube_shape,&stage2);
            v=stack_process(s,0.97f*v);
            /* MAST drives a compact push-pull output-stage approximation. The
             * presence shelf and envelope sag remain before that stage; LEVL is the
             * post-amplifier output trim. Cabinet response is a separate effect. */
            v*=s->master;
            float presence_low=lp(v,&s->presence_z,s->presence_g);
            v=presence_low+s->presence_gain*(v-presence_low);
            float demand=fabsf(v);
            s->sag+=(demand>s->sag?s->sag_attack:s->sag_release)*(demand-s->sag);
            v/=1.0f+0.15f*s->sag;
            v=SAB_aa_stage_process(&s->nonlinear_aa[3],v,aa_output_limiter,NULL);
            v-=lp(v,&s->dc_z,s->dc_g);
            v*=s->level*JCM800_OUTPUT_GAIN;
            /* Endpoint snaps prevent float smoothing stalls. Keep running states so
             * unmuting does not revive a frozen overload tail. */
            if(s->smooth[0]==0 || s->master==0 || s->level==0) v=0;
            if(fabsf(v)>0.99f) { s->guard_hits++; v=bounded(v,-0.99f,0.99f); }
            block_out[base + frame] = v;
        }
        base += n;
    }
}

float SAB_jcm800_process(SAB_jcm800_tst *s, float input)
{
    return SAB_fx_process_pcm_sample(s, SAB_jcm800_process_block, input, SAB_FX_UNIT);
}
void SAB_jcm800_delete(SAB_jcm800_tst *self) { (void)self; }
