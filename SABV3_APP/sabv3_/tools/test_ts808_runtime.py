"""Compile the real TS808 wrapper and shared biquads; HAL/intercom shim only."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = r'''
#include "SAB_ts808.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
void add_parameter(sab_fx_param_tun *p, char *n, param_type_ten t, uint8_t v) {
    strcpy(p->name,n); p->type_en=t; p->value_u8=v;
}
#define CHECK(x) do { if(!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); exit(1); } } while(0)
/* Coherent 1-second DFT after half a second of settling. */
static double tone(int param, int raw, double hz, double amp, double *thd) {
    SAB_ts808_tst f; SAB_ts808_init(&f);
    if(param>=0) f.intercom_parameters_aun[param].value_u8=(uint8_t)raw;
    double re[6]={0}, im[6]={0}, energy=0;
    for(int i=0;i<72000;i++) {
        double phase=6.283185307179586*hz*i/48000.0;
        double y=SAB_ts808_process(&f,(float)(2147483648.0*amp*sin(phase)))/2147483648.0;
        CHECK(isfinite(y)); CHECK(fabs(y)<=0.99001);
        if(i>=24000) {
            energy+=y*y;
            for(int h=1;h<=5;h++) { re[h]+=y*cos(h*phase); im[h]+=y*sin(h*phase); }
        }
    }
    double fundamental=re[1]*re[1]+im[1]*im[1], harmonics=0;
    for(int h=2;h<=5;h++) harmonics+=re[h]*re[h]+im[h]*im[h];
    if(thd) *thd=sqrt(harmonics/fundamental);
    return sqrt(energy/48000.0);
}

static void controls(void) {
    double clean, driven;
    double lo=tone(0,0,1000,0.003,&clean), hi=tone(0,255,1000,0.003,&driven);
    printf("DRIVE: RMS %.7f -> %.7f, THD %.7f -> %.7f\n",lo,hi,clean,driven);
    CHECK(hi>lo*1.6); CHECK(clean<0.02); CHECK(driven>clean*3);
    double dark=tone(1,0,5000,0.00001,NULL), bright=tone(1,255,5000,0.00001,NULL);
    printf("TONE: 5kHz bright/dark %.4f\n",bright/dark); CHECK(bright>dark*2);
    CHECK(tone(2,0,1000,0.01,NULL)<1e-7);
    double unity=tone(2,128,1000,0.001,NULL), boost=tone(2,255,1000,0.001,NULL);
    CHECK(boost>unity*3.9 && boost<unity*4.0);
    double bass=tone(-1,0,80,0.00001,NULL), mid=tone(-1,0,1000,0.00001,NULL);
    double treble=tone(-1,0,10000,0.00001,NULL);
    printf("Mid emphasis: 1kHz/80Hz %.4f, 1kHz/10kHz %.4f\n",mid/bass,mid/treble);
    CHECK(mid>bass*2); CHECK(mid>treble*2);
}

static double response(const SAB_biquad_tst *f, double hz, double fs) {
    double w=6.283185307179586*hz/fs;
    double br=f->b0+f->b1*cos(w)+f->b2*cos(2*w);
    double bi=-f->b1*sin(w)-f->b2*sin(2*w);
    double ar=1+f->a1*cos(w)+f->a2*cos(2*w);
    double ai=-f->a1*sin(w)-f->a2*sin(2*w);
    return sqrt((br*br+bi*bi)/(ar*ar+ai*ai));
}

static void analog_filters(void) {
    /* Independent analytic double-precision reference for shared BLT. */
    SAB_biquad_tst f={0}; f.z1=0.125f; f.z2=-0.25f;
    float b[3]={1,0,0}, a[3]={1,0.002f,0.000001f};
    SAB_biquad_set_analog(&f,48000,b,a);
    CHECK(f.z1==0.125f && f.z2==-0.25f);
    const double freq[4]={100,800,4000,10000};
    for(int i=0;i<4;i++) {
        double omega=96000*tan(3.141592653589793*freq[i]/48000);
        double expected=1/(1+omega*omega*1e-6);
        CHECK(fabs(response(&f,freq[i],48000)/expected-1)<0.002);
    }
    /* Circuit equation 24, separately evaluated for every TONE byte. */
    for(int raw=0;raw<256;raw++) {
        SAB_ts808_tst s; SAB_ts808_init(&s);
        s.intercom_parameters_aun[1].value_u8=(uint8_t)raw;
        (void)SAB_ts808_process(&s,0);
        f.b0=s.tone_target[0]; f.b1=s.tone_target[1]; f.b2=s.tone_target[2];
        f.a1=s.tone_target[3]; f.a2=s.tone_target[4];
        double t=(raw+0.5)/256, rl=20000*t, rr=20000-rl, rp=rl*rr/20000;
        double y=20000*(220+rp), wz=1/(0.22e-6*(220+rp));
        double wp=1/(0.22e-6*(1000.0*10000/11000));
        double x=rr/20000*wz, k=(rl*1000+y)/(y*1000*0.22e-6), w=y/(rl*1000+y);
        for(int i=0;i<4;i++) {
            double omega=192000*tan(3.141592653589793*freq[i]/96000);
            double br=k*w*wz, bi=k*omega;
            double ar=wp*wz-omega*omega, ai=(wp+wz+x)*omega;
            double expected=sqrt((br*br+bi*bi)/(ar*ar+ai*ai));
            CHECK(fabs(response(&f,freq[i],96000)/expected-1)<0.002);
        }
    }
    puts("PASS shared analog BLT and all 256 TONE values vs analytic response");
}

static void stress(void) {
    SAB_ts808_tst a,b; SAB_ts808_init(&a); SAB_ts808_init(&b);
    unsigned rng=1234567;
    for(int i=0;i<300000;i++) {
        rng=1664525U*rng+1013904223U;
        if(i%37==0) for(int p=0;p<3;p++) {
            rng=1664525U*rng+1013904223U;
            a.intercom_parameters_aun[p].value_u8=(uint8_t)(rng>>24);
        }
        float x=((float)(rng>>8)/8388608.0f-1)*2147483648.0f;
        if(i%997==0) x=NAN;
        if(i%991==0) x=INFINITY;
        if(i%983==0) x=-3.4e38f;
        float v=SAB_ts808_process(&a,x);
        CHECK(isfinite(v)); CHECK(fabsf(v)<2147483648.0f);
        CHECK(SAB_ts808_process(&b,0)==0);
    }
    /* Clock a complete overload tail: no self oscillation/DC after release. */
    for(int i=0;i<96000;i++) (void)SAB_ts808_process(&a,0);
    CHECK(fabsf(SAB_ts808_process(&a,0))<1000);
    SAB_ts808_init(&a);
    for(int p=0;p<3;p++) a.intercom_parameters_aun[p].value_u8=255;
    (void)SAB_ts808_process(&a,0);
    CHECK(a.drive>a.drive_target*0.37f && a.drive<0.39f);
    CHECK(a.level>1 && a.level<1.01f);
    puts("PASS 300000 changing-control stress samples, NaN/Inf/extremes and tail decay");
}

static void callback(void *unused) { (void)unused; }
static float callback_process(void *unused, float x) { (void)unused; return x; }

static void symmetry_and_lifecycle(void) {
    SAB_ts808_tst a,b;
    a.init=callback; a.process=callback_process; a.delete=callback;
    SAB_ts808_init(&a); SAB_ts808_init(&b);
    CHECK(a.init==callback && a.process==callback_process && a.delete==callback);
    for(int i=0;i<48000;i++) {
        float x=0.12f*2147483648.0f*sinf((float)i*0.07f);
        float positive=SAB_ts808_process(&a,x), negative=SAB_ts808_process(&b,-x);
        CHECK(fabsf(positive+negative)<16.0f);
    }
    puts("PASS odd-symmetric clipping and manager callback preservation");
}

int main(void) {
    controls(); analog_filters(); stress();
    symmetry_and_lifecycle();
    SAB_ts808_tst a, b;
    SAB_ts808_init(&a); SAB_ts808_init(&b);
    CHECK(strcmp(a.intercom_fx_data.name,"TS808")==0);
    CHECK(a.intercom_fx_data.fx_state_en==FX_STATE_OFF);
    CHECK(strcmp(a.intercom_parameters_aun[0].name,"DRIV")==0);
    CHECK(strcmp(a.intercom_parameters_aun[1].name,"TONE")==0);
    CHECK(strcmp(a.intercom_parameters_aun[2].name,"LEVL")==0);
    for(int p=3;p<12;p++) CHECK(a.intercom_parameters_aun[p].type_en==PARAM_TYPE_UNUSED);
    for(int i=0;i<48000;i++) CHECK(SAB_ts808_process(&a,0)==0);
    for(int i=0;i<10000;i++) {
        float x=200000000.0f*sinf((float)i*0.04f);
        float y=SAB_ts808_process(&a,x);
        CHECK(isfinite(y)); CHECK(fabsf(y)<2147483648.0f);
        CHECK(y==SAB_ts808_process(&b,x));
    }
    SAB_ts808_init(&a);
    for(int i=0;i<48000;i++) CHECK(SAB_ts808_process(&a,0)==0);
    SAB_ts808_delete(&a);
    printf("PASS TS808 controls, silence, reset, independent instances; host size=%zu bytes\n",sizeof(a));
    return 0;
}
'''


def compile_run(source, optimized):
    scratch = Path(os.environ.get('TMPDIR', str(Path.home()/'AppData/Local/hermes/cache/scratch')))
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='ts808_', dir=scratch) as directory:
        build = Path(directory)
        (build/'sab_intercom.h').write_text('#include "sab_i2c_protocol_types.h"\n#define NUM_OF_MAX_PARAMS 12\nvoid add_parameter(sab_fx_param_tun*, char*, param_type_ten, uint8_t);\n')
        harness = build/'test.c'
        harness.write_text(source)
        includes = [build, ROOT/'SAB_effects/Inc', ROOT/'Core/Inc']
        sources = [harness, ROOT/'SAB_effects/Src/SAB_ts808.c', ROOT/'SAB_effects/Src/SAB_biquad.c']
        exe = build/('test.exe' if os.name=='nt' else 'test')
        if os.name=='nt':
            vswhere = Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Microsoft Visual Studio/Installer/vswhere.exe'
            vs = subprocess.check_output([str(vswhere), '-latest', '-products', '*', '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64', '-property', 'installationPath'], text=True).strip()
            vcvars = Path(vs)/'VC/Auxiliary/Build/vcvars64.bat'
            flags = '/O2' if optimized else '/Od'
            cmd = f'call "{vcvars}" >nul && cl /nologo /W4 /WX /D_CRT_SECURE_NO_WARNINGS /std:c11 /fp:precise {flags} ' + ' '.join(f'/I"{p}"' for p in includes) + ' ' + ' '.join(f'"{p}"' for p in sources) + f' /Fe:"{exe}"'
            batch = build/'build.cmd'
            batch.write_text('@echo off\n' + cmd + '\n')
            result = subprocess.run(['cmd.exe','/d','/c',str(batch)], cwd=build, text=True, capture_output=True, timeout=60)
        else:
            cmd = [shutil.which('cc') or 'clang', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2' if optimized else '-O0']
            for p in includes:
                cmd += ['-I', str(p)]
            result = subprocess.run(cmd+list(map(str,sources))+['-lm','-o',str(exe)], cwd=build, text=True, capture_output=True, timeout=60)
        if result.returncode:
            raise AssertionError(result.stdout+result.stderr)
        result = subprocess.run([str(exe)], text=True, capture_output=True, timeout=90)
        if result.returncode:
            raise AssertionError(result.stdout+result.stderr)
        return result.stdout


class TS808RuntimeTests(unittest.TestCase):
    def test_audio(self):
        self.assertTrue((ROOT/'SAB_effects/Src/SAB_ts808.c').exists(), 'TS808 implementation missing')
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(compile_run(HARNESS, optimized))


if __name__=='__main__':
    unittest.main(verbosity=2)
