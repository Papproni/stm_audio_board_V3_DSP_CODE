/* Original circuit-informed 2203 model. See ../JCM800.md. */
#include "SAB_jcm800.h"
#include <stddef.h>
#include <string.h>
#include <math.h>
#ifndef JCM800_OS
#define JCM800_OS 8
#endif
#if JCM800_OS != 8 && JCM800_OS != 16
#error JCM800_OS must be 8 or 16 (16 is the host reference)
#endif
#include "SAB_jcm800_tables.inc"
#define JCM800_SCALE 2147483648.0f

static float bounded(float x,float lo,float hi) { return x<lo?lo:x>hi?hi:x; }
static float lp(float x,float *z,float g)
{
    float v=(x-*z)*g, y=v+*z;
    *z=y+v;
    return y;
}
static float pole(float hz,float fs)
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
static float triode_point(unsigned stage,float voltage,double *area)
{
    float v=bounded(voltage,-64,64);
    if(v==0) { if(area) *area=0; return 0; }
    /* Quadratically spaced grid; sqrt maps to a bounded lookup.
     * Interpolate in volts (not the warped index) to preserve local slope. */
    float fi=1024.0f+copysignf(128.0f*sqrtf(fabsf(v)),v);
    unsigned i=(unsigned)fi;
    if(i>=2048) i=2047;
    float t=((float)i-1024.0f)/1024.0f;
    float u=t+1.0f/1024.0f;
    float x0=64*t*fabsf(t),x1=64*u*fabsf(u);
    float y0=triode_lut[stage][i],slope=(triode_lut[stage][i+1]-y0)/(x1-x0);
    float dx=v-x0,y=y0+dx*slope;
    if(area) *area=triode_integral[stage][i]+(double)dx*(y0+0.5*(double)dx*slope)
                  +(double)(voltage-v)*y;
    return y;
}
static float triode(SAB_jcm800_tst *s,unsigned stage,float v)
{
    double area;
    float point=triode_point(stage,v,&area);
    float delta=v-s->triode_previous[stage];
    /* ADAA integrates the linearly interpolated input trajectory. Double
     * primitive histories avoid cancellation in a biased, high-voltage LUT.
     * This costs bounded double arithmetic, not nonlinear iteration. */
    float y=fabsf(delta)>0.001f*(1+fabsf(v))?
        (float)((area-s->triode_area[stage])/delta):
        (delta==0?point:triode_point(stage,0.5f*(v+s->triode_previous[stage]),NULL));
    s->triode_previous[stage]=v; s->triode_area[stage]=area;
    return y;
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
    for(unsigned i=0;i<3;i++) s->stack_raw[i]=s->intercom_parameters_aun[i+1].value_u8;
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
static void presence_design(SAB_jcm800_tst *s)
{
    /* Linearized closed-loop NFB ratio for 100k feedback /4k7 return,
     * shunted by 0.1u + variable 22k PRES. Assumed open-loop gain 60.
     * Normalize LF to unity; this is NOT an EL34/transformer solver. */
    double r=22000*(1-s->smooth[4]/255.0),c=0.1e-6;
    double n0=100000+4700,n1=c*(100000*(4700+r)+4700*r);
    double d0=100000+61*4700,d1=c*(100000*(4700+r)+61*4700*r);
    s->presence_g=(float)(d0/(2*s->internal_fs*d1+d0));
    s->presence_hf=(float)(n1*d0/(n0*d1));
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
    if(changed[4]) presence_design(s);
    /* Endpoint-snapping sample-rate amplitude smoothing is separate from
     * circuit resistance smoothing. LEVL is post-power, MAST is not. */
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
    const uint8_t defaults[8]={160,128,160,128,96,160,128,0};
    for(unsigned i=0;i<12;i++)
        add_parameter(&self->intercom_parameters_aun[i],(char*)(i<8?names[i]:"NONE"),
                      i<7?PARAM_TYPE_POT:i==7?PARAM_TYPE_BTN:PARAM_TYPE_UNUSED,i<8?defaults[i]:0);
    self->internal_fs=48000.0f*JCM800_OS;
    self->power_root=1;
    for(unsigned i=0;i<8;i++) self->smooth[i]=self->target[i]=defaults[i];
    stack_design(self); gain_design(self); presence_design(self); read_controls(self);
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
    self->dc_g=pole(12.0f,48000);
    self->sag_attack=1.0f/(0.008f*self->internal_fs);
    self->sag_release=1.0f/(0.120f*self->internal_fs);
    _Static_assert(JCM800_AA_SECTIONS<=6,"JCM800 anti-alias state capacity");
    for(unsigned i=0;i<JCM800_AA_SECTIONS;i++) {
        /* Shared designer/table uses subtract-feedback; CMSIS uses plus. */
        for(unsigned j=0;j<5;j++)
            self->aa_coeffs[5*i+j]=j<3?aa_sos[i][j]:-aa_sos[i][j];
    }
    arm_biquad_cascade_df2T_init_f32(&self->aa_up,JCM800_AA_SECTIONS,
                                   self->aa_coeffs,self->aa_up_state);
    arm_biquad_cascade_df2T_init_f32(&self->aa_down,JCM800_AA_SECTIONS,
                                   self->aa_coeffs,self->aa_down_state);
}
float SAB_jcm800_process(SAB_jcm800_tst *s,float input)
{
    if((s->control_tick++ & 31U)==0) read_controls(s);
    s->master=slew(s->master,s->master_target,0.004f);
    s->level=slew(s->level,s->level_target,0.004f);
    s->low=slew(s->low,s->low_target,0.004f);
    /* Normalize BEFORE bounding so FLT_MAX cannot overflow the tube chain.
     * Bad upstream samples become silence, without poisoning recursive state. */
    float x=isfinite(input)?bounded(input/JCM800_SCALE,-8,8):0;
    /* Codec DC protection before the high-gain nonlinear chain: otherwise
     * constant offsets excite float anti-imaging limit cycles at full gain. */
    x-=lp(x,&s->input_dc_z,s->dc_g);
    /* One existing oversampling group, not a new base-rate audio block.
     * CMSIS retains coefficients/state in registers across the group instead
     * of repeatedly walking six scalar sections for each individual phase. */
    float block[JCM800_OS]={0};
    block[0]=x*JCM800_OS;
    arm_biquad_cascade_df2T_f32(&s->aa_up,block,block,JCM800_OS);
    for(unsigned phase=0;phase<JCM800_OS;phase++) {
        float v=block[phase];
        float raw=2.0f*v; /* Assumed 1 codec FS = 2 Vpk. */
        v=lp(raw,&s->input_z,s->input_g);
        /* 2k7/.68u partial bypass: small-signal LF/HF gain ratio .391.
         * This is a linearized cathode memory around the nonlinear LUT. */
        v-=0.609f*lp(v,&s->cathode_z,s->cathode_g);
        v=triode(s,0,v);
        v=lp(v,&s->plate_z,s->plate_g); /* 100p plate-cathode C2, ~38k Z. */
        v-=lp(v,&s->coupling_z[0],s->coupling_g[0]);
        v+=s->low*(raw-v); /* LOW jack bypasses V1a AND C3, not a pad. */
        v=SAB_biquad_process(&s->gain_network,v);
        v=triode(s,1,v); /* 100k plate, UNBYPASSED 10k cathode cold clipper. */
        v-=lp(v,&s->coupling_z[1],s->coupling_g[1]);
        v=SAB_biquad_process(&s->interstage,v); /* 470k||470p /470k + Miller. */
        v=triode(s,2,v); /* V2a 100k /820R, direct-coupled to follower. */
        v=stack_process(s,0.97f*v); /* Linearized cathode follower. */
        v*=s->master/8.0f;
        v=s->presence_hf*v+(1-s->presence_hf)*lp(v,&s->presence_z,s->presence_g);
        float demand=fabsf(v);
        s->sag+=(demand>s->sag?s->sag_attack:s->sag_release)*(demand-s->sag);
        v/=1+0.04f*s->sag;
        /* Symmetric push-pull knee: explicit power-section approximation,
         * not a substitute claim for LTP + four EL34s + output transformer. */
        float root=sqrtf(1+v*v),power_input=v;
        /* First-order antiderivative antialiasing; rationalized difference
         * of sqrt(1+x*x) avoids catastrophic cancellation near x==previous. */
        v=0.12f*(v+s->power_previous)/(root+s->power_root);
        s->power_previous=power_input; s->power_root=root;
        block[phase]=v;
    }
    arm_biquad_cascade_df2T_f32(&s->aa_down,block,block,JCM800_OS);
    float out=block[JCM800_OS-1];
    out-=lp(out,&s->dc_z,s->dc_g);
    out*=s->level;
    /* Endpoint snaps prevent float smoothing stalls. Keep running states so
     * unmuting does not revive a frozen overload tail. */
    if(s->smooth[0]==0 || s->master==0 || s->level==0) out=0;
    if(fabsf(out)>0.99f) { s->guard_hits++; out=bounded(out,-0.99f,0.99f); }
    return out*JCM800_SCALE;
}
void SAB_jcm800_delete(SAB_jcm800_tst *self) { (void)self; }
