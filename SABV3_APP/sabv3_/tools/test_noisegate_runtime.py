"""Execute the real NoiseGate C wrapper with actual protocol types."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = r'''
#include "SAB_noisegate.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
void add_parameter(sab_fx_param_tun *p,char *n,param_type_ten t,uint8_t v) {
    strcpy(p->name,n); p->type_en=t; p->value_u8=v;
}
#define CHECK(x) do { if(!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); exit(1); } } while(0)
#define SCALE 2147483648.0f
static void setup(SAB_noisegate_tst *s,int threshold,int attack,int release,int hold,int hyst,int range) {
    SAB_noisegate_init(s);
    const int values[6]={threshold,attack,release,hold,hyst,range};
    for(int i=0;i<6;i++) s->intercom_parameters_aun[i].value_u8=(uint8_t)values[i];
    for(int i=0;i<12000;i++) (void)SAB_noisegate_process(s,0);
}

static void range_control(void) {
    SAB_noisegate_tst s;
    setup(&s,255,0,0,0,0,0);
    for(int i=0;i<1000;i++) CHECK(fabsf(SAB_noisegate_process(&s,0.01f*SCALE)-0.01f*SCALE)<64);
    setup(&s,255,0,0,0,0,127);
    double expected=pow(10,-48.0/20);
    double actual=SAB_noisegate_process(&s,0.01f*SCALE)/(0.01*SCALE);
    printf("Range127 closed gain %.9f expected %.9f\n",actual,expected);
    CHECK(fabs(actual/expected-1)<0.001);
    setup(&s,255,0,0,0,0,255);
    CHECK(SAB_noisegate_process(&s,0.01f*SCALE)==0);
}

static double smooth(double t) { return t*t*(3-2*t); }

static void timing(void) {
    const int raw[3]={0,128,255};
    for(int k=0;k<3;k++) {
        SAB_noisegate_tst s; setup(&s,200,raw[k],0,0,0,255);
        double t=raw[k]/255.0;
        unsigned n=(unsigned)(48*(0.1+49.9*t*t*t)+0.5);
        CHECK(s.attack_samples==n);
        for(unsigned i=1;i<=n;i++) {
            (void)SAB_noisegate_process(&s,0.5f*SCALE);
            CHECK(s.gate_open);
            CHECK(fabs(s.gain-smooth((double)i/n))<2e-6);
        }
        CHECK(s.gain==1);
        printf("Attack raw%d reached unity in %u samples\n",raw[k],n);

        setup(&s,200,0,raw[k],0,0,255);
        for(int i=0;i<100;i++) (void)SAB_noisegate_process(&s,0.5f*SCALE);
        for(int i=0;s.gate_open && i<20000;i++) (void)SAB_noisegate_process(&s,0);
        CHECK(!s.gate_open); CHECK(s.ramp_elapsed==1);
        n=(unsigned)(48*(10+1490*t*t*t)+0.5);
        CHECK(abs((int)s.release_samples-(int)n)<=1);
        n=s.release_samples;
        for(unsigned i=1;i<=n;i++) {
            if(i>1) (void)SAB_noisegate_process(&s,0);
            CHECK(fabs(s.gain-smooth(1-(double)i/n))<2e-6);
        }
        CHECK(s.gain==0); CHECK(SAB_noisegate_process(&s,0.00001f*SCALE)==0);
        printf("Release raw%d reached closed in %u samples\n",raw[k],n);
    }
}

static void hysteresis_hold(void) {
    SAB_noisegate_tst s; setup(&s,200,0,0,0,255,255);
    float middle=0.5f*(s.open_threshold+s.close_threshold);
    for(int i=0;i<6000;i++) CHECK(SAB_noisegate_process(&s,middle*SCALE)==0);
    for(int i=0;i<100;i++) (void)SAB_noisegate_process(&s,0.5f*SCALE);
    for(int i=0;i<6000;i++) {
        (void)SAB_noisegate_process(&s,middle*SCALE);
        CHECK(s.gate_open); CHECK(s.gain==1);
    }
    setup(&s,200,0,0,255,128,255);
    for(int i=0;i<100;i++) (void)SAB_noisegate_process(&s,0.5f*SCALE);
    unsigned below=0;
    for(int i=0;i<30000;i++) {
        (void)SAB_noisegate_process(&s,0);
        if(!s.gate_open) break;
        if(s.envelope<s.close_threshold) below++;
    }
    CHECK(!s.gate_open); CHECK(below==14400);
    printf("HOLD maintained open for %u samples below closing threshold\n",below);
    setup(&s,200,0,0,80,128,255);
    unsigned opens=0,closes=0; int previous=0;
    for(int i=0;i<48000;i++) {
        float x=(float)(0.06*sin(6.283185307179586*82.4069*i/48000)*SCALE);
        float y=SAB_noisegate_process(&s,x);
        if(s.gate_open && !previous) opens++;
        if(!s.gate_open && previous) closes++;
        previous=s.gate_open;
        if(i>100) CHECK(y==x);
    }
    CHECK(opens==1 && closes==0);
    puts("PASS hysteresis, hold, and no zero-crossing chatter on low E");
}

static void all_bytes(void) {
    for(int raw=0;raw<256;raw++) {
        SAB_noisegate_tst s; setup(&s,raw,raw,raw,raw,raw,raw);
        double t=raw/255.0, threshold=pow(10,(-90+78*t)/20);
        CHECK(fabs(s.open_target/threshold-1)<2e-6);
        CHECK(fabs(s.close_target/(threshold*pow(10,-12*t/20))-1)<2e-6);
        CHECK(abs((int)s.attack_samples-(int)(48*(0.1+49.9*t*t*t)+0.5))<=1);
        CHECK(abs((int)s.release_samples-(int)(48*(10+1490*t*t*t)+0.5))<=1);
        CHECK(abs((int)s.hold_samples-(int)(48*300*t*t+0.5))<=1);
        CHECK(s.close_threshold<=s.open_threshold);
        if(raw==255) CHECK(s.floor_target==0);
        else CHECK(fabs(s.floor_target/pow(10,-96.0*raw/254/20)-1)<2e-6);
    }
    puts("PASS all 256 bytes of all six controls against independent mappings");
}

static void stress(void) {
    SAB_noisegate_tst a,b; SAB_noisegate_init(&a); SAB_noisegate_init(&b);
    unsigned rng=1234567;
    for(int i=0;i<300000;i++) {
        rng=1664525U*rng+1013904223U;
        if(i%37==0) for(int p=0;p<6;p++) {
            rng=1664525U*rng+1013904223U;
            a.intercom_parameters_aun[p].value_u8=(uint8_t)(rng>>24);
        }
        float x=((float)(rng>>8)/8388608.0f-1)*SCALE;
        if(i%997==0) x=NAN;
        if(i%991==0) x=INFINITY;
        if(i%983==0) x=-3.4e38f;
        float y=SAB_noisegate_process(&a,x);
        CHECK(isfinite(y)); CHECK(fabsf(y)<SCALE);
        CHECK(a.gain>=0 && a.gain<=1);
        CHECK(a.openness>=0 && a.openness<=1);
        CHECK(isfinite(a.envelope));
        if(isfinite(x)) CHECK(fabsf(y)<=fabsf(x));
        else CHECK(y==0);
        CHECK(SAB_noisegate_process(&b,0)==0);
    }
    puts("PASS 300000 changing-control/nonfinite/extreme samples; no amplification");
}

static void retrigger(void) {
    SAB_noisegate_tst s; setup(&s,200,255,255,0,0,255);
    for(int i=0;i<2400;i++) (void)SAB_noisegate_process(&s,0.5f*SCALE);
    CHECK(s.gain==1);
    for(int i=0;s.gate_open && i<20000;i++) (void)SAB_noisegate_process(&s,0);
    CHECK(!s.gate_open);
    for(int i=0;i<10000;i++) (void)SAB_noisegate_process(&s,0);
    float before=s.openness, gain=s.gain;
    (void)SAB_noisegate_process(&s,0.5f*SCALE);
    CHECK(s.gate_open);
    CHECK(s.openness>=before && s.openness<before+0.001f);
    CHECK(s.gain>=gain && s.gain<gain+0.001f);
    puts("PASS reopening during release starts from current gain without reset");
}

static void callback(void *p) { (void)p; }
static float callback_process(void *p,float x) { (void)p; return x; }

int main(void) {
    range_control();
    timing(); hysteresis_hold(); all_bytes(); stress();
    retrigger();
    SAB_noisegate_tst a,b;
    a.init=callback; a.process=callback_process; a.delete=callback;
    SAB_noisegate_init(&a); SAB_noisegate_init(&b);
    CHECK(a.init==callback && a.process==callback_process && a.delete==callback);
    CHECK(strcmp(a.intercom_fx_data.name,"NoiseGate")==0);
    CHECK(a.intercom_fx_data.fx_state_en==FX_STATE_OFF);
    const char *names[6]={"THRS","ATCK","REL","HOLD","HYST","RANG"};
    for(int p=0;p<6;p++) {
        CHECK(strcmp(a.intercom_parameters_aun[p].name,names[p])==0);
        CHECK(a.intercom_parameters_aun[p].type_en==PARAM_TYPE_POT);
    }
    for(int p=6;p<12;p++) CHECK(a.intercom_parameters_aun[p].type_en==PARAM_TYPE_UNUSED);
    for(int i=0;i<48000;i++) CHECK(SAB_noisegate_process(&a,0)==0);
    for(int i=0;i<48000;i++) CHECK(SAB_noisegate_process(&a,0.00001f*SCALE)==0);
    for(int i=0;i<1000;i++) CHECK(isfinite(SAB_noisegate_process(&a,0.1f*SCALE)));
    CHECK(fabsf(SAB_noisegate_process(&a,0.1f*SCALE)-0.1f*SCALE)<64);
    CHECK(SAB_noisegate_process(&b,0)==0);
    SAB_noisegate_init(&a);
    CHECK(SAB_noisegate_process(&a,0)==0);
    SAB_noisegate_delete(&a);
    printf("PASS NoiseGate metadata, closed noise, open unity, reset; host size %zu\n",sizeof(a));
    return 0;
}
'''


def compile_run(source, optimized, effect='noisegate', shared=False):
    scratch = Path(os.environ.get('TMPDIR', str(Path.home()/'AppData/Local/hermes/cache/scratch')))
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='noisegate_', dir=scratch) as directory:
        build = Path(directory)
        (build/'sab_intercom.h').write_text('#include "sab_i2c_protocol_types.h"\n#define NUM_OF_MAX_PARAMS 12\nvoid add_parameter(sab_fx_param_tun*, char*, param_type_ten, uint8_t);\n')
        harness = build/'test.c'; harness.write_text(source)
        includes = [build, ROOT/'SAB_effects/Inc', ROOT/'Core/Inc']
        sources = [harness, ROOT/f'SAB_effects/Src/SAB_{effect}.c']
        if shared:
            sources.append(ROOT/'SAB_effects/Src/SAB_biquad.c')
        exe = build/('test.exe' if os.name=='nt' else 'test')
        if os.name=='nt':
            vswhere = Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Microsoft Visual Studio/Installer/vswhere.exe'
            vs = subprocess.check_output([str(vswhere),'-latest','-products','*','-requires','Microsoft.VisualStudio.Component.VC.Tools.x86.x64','-property','installationPath'],text=True).strip()
            vcvars = Path(vs)/'VC/Auxiliary/Build/vcvars64.bat'
            cmd = f'call "{vcvars}" >nul && cl /nologo /W4 /WX /D_CRT_SECURE_NO_WARNINGS /std:c11 /fp:precise {"/O2" if optimized else "/Od"} ' + ' '.join(f'/I"{p}"' for p in includes) + ' ' + ' '.join(f'"{p}"' for p in sources) + f' /Fe:"{exe}"'
            batch=build/'build.cmd'; batch.write_text('@echo off\n'+cmd+'\n')
            result=subprocess.run(['cmd.exe','/d','/c',str(batch)],cwd=build,text=True,capture_output=True,timeout=60)
        else:
            cmd=[shutil.which('cc') or 'clang','-std=c11','-Wall','-Wextra','-Werror','-O2' if optimized else '-O0']
            for p in includes: cmd+=['-I',str(p)]
            result=subprocess.run(cmd+list(map(str,sources))+['-lm','-o',str(exe)],cwd=build,text=True,capture_output=True,timeout=60)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        result=subprocess.run([str(exe)],text=True,capture_output=True,timeout=60)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        return result.stdout


class NoiseGateRuntimeTests(unittest.TestCase):
    def test_audio(self):
        self.assertTrue((ROOT/'SAB_effects/Src/SAB_noisegate.c').exists(), 'NoiseGate implementation missing')
        for optimized in (False,True):
            with self.subTest(optimized=optimized):
                print(compile_run(HARNESS,optimized))


if __name__=='__main__': unittest.main(verbosity=2)
