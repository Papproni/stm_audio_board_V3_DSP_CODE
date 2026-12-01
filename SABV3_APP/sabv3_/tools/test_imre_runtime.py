"""Real ImRe cabinet DSP + radio-selection regressions."""
from pathlib import Path
import re
import unittest
from test_noisegate_runtime import compile_run

ROOT=Path(__file__).resolve().parents[1]
HARNESS=r'''
#include "SAB_step_response.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
void add_parameter(sab_fx_param_tun *p,char *n,param_type_ten t,uint8_t v) {
    strcpy(p->name,n); p->type_en=t; p->value_u8=v;
}
#define CHECK(x) do { if(!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); exit(1); } } while(0)
static int selected(const SAB_step_response_tst *s) {
    int total=0,choice=-1;
    for(int i=0;i<6;i++) { total+=s->intercom_parameters_aun[2+i].value_u8!=0; if(s->intercom_parameters_aun[2+i].value_u8) choice=i; }
    CHECK(total==1); return choice;
}
static void prepare(SAB_step_response_tst *s,unsigned cab) {
    SAB_step_response_init(s);
    for(unsigned i=0;i<6;i++) s->intercom_parameters_aun[2+i].value_u8=(uint8_t)(i==cab);
    SAB_step_response_restore_parameters(s);
    CHECK(s->cab_preset_en==(cab_preset_t)cab);
}

static double magnitude(const SAB_step_response_tst *s,unsigned cab,double hz) {
    const double w=6.283185307179586*hz/48000;
    double m=1;
    for(unsigned i=0;i<SAB_CAB_FILTERS;i++) {
        const float *c=s->coefficients[cab][i];
        double br=c[0]+c[1]*cos(w)+c[2]*cos(2*w),bi=-c[1]*sin(w)-c[2]*sin(2*w);
        double ar=1-c[3]*cos(w)-c[4]*cos(2*w),ai=c[3]*sin(w)+c[4]*sin(2*w);
        m*=sqrt((br*br+bi*bi)/(ar*ar+ai*ai));
    }
    return m*s->input_gain_f32*s->output_gain_f32;
}

static double tone(unsigned cab,double hz) {
    SAB_step_response_tst s; prepare(&s,cab);
    double re=0,im=0;
    for(int i=0;i<72000;i++) {
        double phase=6.283185307179586*hz*i/48000;
        double y=SAB_step_response_process(&s,(float)(2147483648.0*0.001*sin(phase)))/2147483648.0;
        CHECK(isfinite(y));
        if(i>=24000) { re+=y*cos(phase); im+=y*sin(phase); }
    }
    return 2*sqrt(re*re+im*im)/(48000*0.001);
}

static void filter_profiles(void) {
    const double hz[8]={20,80,120,400,1000,3000,8000,16000};
    double fingerprints[6][8],worst=0;
    for(unsigned c=0;c<6;c++) {
        SAB_step_response_tst s; prepare(&s,c);
        printf("Cab%u response dB:",c);
        for(int i=0;i<8;i++) {
            double measured=tone(c,hz[i]), expected=magnitude(&s,c,hz[i]);
            double error=fabs(measured/expected-1);
            if(error>worst) worst=error;
            CHECK(error<0.01);
            fingerprints[c][i]=20*log10(measured);
            printf(" %.2f",fingerprints[c][i]);
        }
        puts("");
        CHECK(fingerprints[c][0]<fingerprints[c][2]-12);
        CHECK(fingerprints[c][7]<fingerprints[c][4]-30);
    }
    for(unsigned a=0;a<6;a++) for(unsigned b=a+1;b<6;b++) {
        double distance=0;
        for(int i=0;i<8;i++) distance+=fabs(fingerprints[a][i]-fingerprints[b][i]);
        CHECK(distance>4);
    }
    printf("PASS six distinct profiles, bass/treble rolloffs, measured TF worst error %.6f%%\n",worst*100);
}

static void linearity_impulse_stress(void) {
    for(unsigned c=0;c<6;c++) {
        SAB_step_response_tst a,b; prepare(&a,c); prepare(&b,c);
        double energy=0;
        for(int i=0;i<96000;i++) {
            float x=i==0 ? 0.001f*2147483648.0f : 0;
            float y=SAB_step_response_process(&a,x),twice=SAB_step_response_process(&b,2*x);
            CHECK(isfinite(y)); CHECK(fabsf(twice-2*y)<8);
            energy+=(double)y*y;
            if(i>90000) CHECK(fabsf(y)<8);
        }
        CHECK(energy>1);
        a.intercom_parameters_aun[1].value_u8=0;
        for(int i=0;i<24000;i++) (void)SAB_step_response_process(&a,0.001f*2147483648.0f);
        CHECK(SAB_step_response_process(&a,0.001f*2147483648.0f)==0);
        SAB_step_response_init(&a); CHECK(SAB_step_response_process(&a,0)==0);
    }
    SAB_step_response_tst s,other; prepare(&s,0); prepare(&other,0);
    unsigned rng=1234567;
    for(int i=0;i<300000;i++) {
        rng=1664525U*rng+1013904223U;
        if(i%37==0) {
            unsigned cab=(rng>>24)%6;
            s.intercom_parameters_aun[2+cab].value_u8=69;
            (void)SAB_step_response_normalize_parameters(s.intercom_parameters_aun,(int)(2+cab));
            s.intercom_parameters_aun[0].value_u8=(uint8_t)(rng>>16);
            s.intercom_parameters_aun[1].value_u8=(uint8_t)(rng>>8);
        }
        float x=((float)(rng>>8)/8388608.0f-1)*2147483648.0f;
        if(i%997==0) x=NAN;
        if(i%991==0) x=INFINITY;
        if(i%983==0) x=-3.4e38f;
        float y=SAB_step_response_process(&s,x);
        CHECK(isfinite(y)); CHECK(fabsf(y)<2147483648.0f);
        CHECK(selected(&s)>=0);
        for(int b=0;b<SAB_CAB_FILTERS;b++) {
            CHECK(1+s.filters[b].a1+s.filters[b].a2>0);
            CHECK(1-s.filters[b].a1+s.filters[b].a2>0);
            CHECK(1-s.filters[b].a2>0);
        }
        CHECK(SAB_step_response_process(&other,0)==0);
    }
    puts("PASS all cabinet impulses/linearity/tails/mute, independent instances, 300000 switching samples");
    printf("Host ImRe instance %zu bytes\n",sizeof(s));
}

int main(void) {
    SAB_step_response_tst s; SAB_step_response_init(&s);
    CHECK(selected(&s)==0);
    for(int i=0;i<6;i++) {
        s.intercom_parameters_aun[2+i].value_u8=69;
        CHECK(SAB_step_response_normalize_parameters(s.intercom_parameters_aun,2+i)==(unsigned)i);
        CHECK(selected(&s)==i);
        s.intercom_parameters_aun[2+i].value_u8=0;
        (void)SAB_step_response_normalize_parameters(s.intercom_parameters_aun,2+i);
        CHECK(selected(&s)==i);
    }
    for(unsigned mask=0;mask<64;mask++) {
        for(unsigned i=0;i<6;i++) s.intercom_parameters_aun[2+i].value_u8=(mask&(1U<<i))?69:0;
        unsigned expect=0;
        if(mask) while(!(mask&(1U<<expect))) expect++;
        CHECK(SAB_step_response_normalize_parameters(s.intercom_parameters_aun,-1)==expect);
        CHECK(selected(&s)==(int)expect);
    }
    puts("PASS one-hot cabinet selection, nonzero legacy bytes, all64 saved masks");
    filter_profiles(); linearity_impulse_stress();
    return 0;
}
'''


class ImReRuntimeTests(unittest.TestCase):
    def test_actual_common_parameter_writer_while_off(self):
        text=(ROOT/'Core/Src/sab_intercom.c').read_text()
        match=re.search(r'void sab_intercom_process_i2c_data\([^\n]+\)\n\{.*?\n\}',text,re.S)
        self.assertIsNotNone(match)
        # Compile the actual common write function against a minimal host
        # intercom fixture. uintptr_t replaces the target's 32-bit address ABI.
        fixture=r'''
#define NUM_OF_LOOPS 4
#define NUM_OF_FX_SLOTS_IN_LOOP 3
struct sab_intercom_st {
    uintptr_t (*get_reg_data_ptr)(struct sab_intercom_st*);
    uint8_t register_addr_u8,current_fx_in_edit,change_occured_flg;
    sab_fx_param_tun *fx_param_pun[12];
    sab_loop_num_tun loop_data[4];
};
static uintptr_t reg_pointer(struct sab_intercom_st *s) {
    return (uintptr_t)&s->fx_param_pun[s->current_fx_in_edit][s->register_addr_u8-SAB_I2C_REG_FXPARAM1];
}
'''
        body=r'''
int main(void) {
    struct sab_intercom_st bus={0};
    SAB_step_response_tst cabs[12];
    bus.get_reg_data_ptr=reg_pointer;
    for(unsigned fx=0;fx<12;fx++) {
        SAB_step_response_init(&cabs[fx]);
        bus.fx_param_pun[fx]=cabs[fx].intercom_parameters_aun;
        fx_data_tst *metadata=fx%3==0 ? &bus.loop_data[fx/3].slot1 : fx%3==1 ? &bus.loop_data[fx/3].slot2 : &bus.loop_data[fx/3].slot3;
        *metadata=cabs[fx].intercom_fx_data;
        CHECK(metadata->fx_state_en==FX_STATE_OFF);
        bus.current_fx_in_edit=(uint8_t)fx;
        for(int cab=0;cab<6;cab++) {
            sab_fx_param_tun packet=cabs[fx].intercom_parameters_aun[2+cab];
            packet.value_u8=1;
            bus.register_addr_u8=(uint8_t)(SAB_I2C_REG_FXPARAM1+2+cab);
            sab_intercom_process_i2c_data(&bus,(uint8_t*)&packet,(uint8_t)sizeof(packet));
            CHECK(selected(&cabs[fx])==cab);
            CHECK(bus.change_occured_flg==bus.register_addr_u8);
            packet.value_u8=0;
            sab_intercom_process_i2c_data(&bus,(uint8_t*)&packet,(uint8_t)sizeof(packet));
            CHECK(selected(&cabs[fx])==cab);
        }
    }
    strcpy(bus.loop_data[0].slot1.name,"Other"); bus.current_fx_in_edit=0;
    sab_fx_param_tun packet=cabs[0].intercom_parameters_aun[2]; packet.value_u8=1;
    bus.register_addr_u8=SAB_I2C_REG_FXPARAM3;
    sab_intercom_process_i2c_data(&bus,(uint8_t*)&packet,(uint8_t)sizeof(packet));
    CHECK(cabs[0].intercom_parameters_aun[7].value_u8==1);
    CHECK(cabs[0].intercom_parameters_aun[2].value_u8==1);
    puts("PASS actual common USB/I2C parameter write seam: all12 OFF slots, exclusive cabinets, unrelated effects untouched");
    return 0;
}
'''
        source=HARNESS.split('static void prepare',1)[0]+fixture+match.group(0)+body
        for optimized in (False,True):
            with self.subTest(optimized=optimized):
                print(compile_run(source,optimized,'step_response',True))

    def test_selection_is_enforced_off_and_on_preset_load(self):
        intercom=(ROOT/'Core/Src/sab_intercom.c').read_text()
        manager=(ROOT/'SAB_effects/Src/SAB_fx_manager.c').read_text()
        self.assertIn('SAB_step_response_normalize_parameters',intercom)
        load=manager.split('inline void SAB_load_current_config',1)[-1] if 'inline void SAB_load_current_config' in manager else manager.split('void SAB_load_current_config',1)[-1]
        self.assertIn('SAB_step_response_restore_parameters',load.split('// THis init',1)[0])

    def test_one_cabinet_active(self):
        header=(ROOT/'SAB_effects/Inc/SAB_step_response.h').read_text()
        self.assertIn('SAB_step_response_normalize_parameters',header,'missing exclusive cabinet selection')
        for optimized in (False,True):
            with self.subTest(optimized=optimized):
                print(compile_run(HARNESS,optimized,'step_response',True))


if __name__=='__main__': unittest.main(verbosity=2)
