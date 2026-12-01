"""Execute real Dumble C DSP + metadata with only the HAL-facing header shimmed."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = r'''
#include "SAB_dumble.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
void add_parameter(sab_fx_param_tun *p, char *n, param_type_ten t, uint8_t v) {
    strcpy(p->name,n); p->type_en=t; p->value_u8=v;
}
#define CHECK(x) do { if(!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); exit(1); } } while(0)
/* Coherent 1-second DFT after 0.5 second settling, normalized RMS. */
static double tone(int param, int raw, double hz, double amp, double *thd) {
    SAB_dumble_tst f; SAB_dumble_init(&f);
    if(param>=0) f.intercom_parameters_aun[param].value_u8=(uint8_t)raw;
    double re[6]={0},im[6]={0},energy=0;
    for(int i=0;i<72000;i++) {
        double phase=6.283185307179586*hz*i/48000.0;
        double y=SAB_dumble_process(&f,(float)(2147483648.0*amp*sin(phase)))/2147483648.0;
        CHECK(isfinite(y)); CHECK(fabs(y)<=0.99001);
        if(i>=24000) {
            energy+=y*y;
            for(int h=1;h<=5;h++) { re[h]+=y*cos(h*phase); im[h]+=y*sin(h*phase); }
        }
    }
    double fundamental=re[1]*re[1]+im[1]*im[1],harmonics=0;
    for(int h=2;h<=5;h++) harmonics+=re[h]*re[h]+im[h]*im[h];
    if(thd) *thd=sqrt(harmonics/fundamental);
    return sqrt(energy/48000.0);
}
static void controls(void) {
    double clean,driven;
    double a=tone(0,0,400,0.08,&clean), b=tone(0,255,400,0.08,&driven);
    printf("gain RMS %.6f -> %.6f; THD %.6f -> %.6f\n",a,b,clean,driven);
    CHECK(b>a*3); CHECK(clean<0.01); CHECK(driven>clean*4);
    CHECK(tone(7,0,400,0.1,NULL)<1e-6);
    CHECK(tone(7,255,400,0.03,NULL)>tone(7,128,400,0.03,NULL)*1.8);
    const double hz[5]={0,90,750,6000,5000};
    for(int p=1;p<=4;p++) CHECK(tone(p,255,hz[p],0.003,NULL)>tone(p,0,hz[p],0.003,NULL)*1.4);
    CHECK(tone(5,255,60,0.01,NULL)>tone(5,0,60,0.01,NULL)*2);
    CHECK(tone(6,255,9000,0.01,NULL)>tone(6,0,9000,0.01,NULL)*2);
    CHECK(tone(8,1,6000,0.01,NULL)>tone(8,0,6000,0.01,NULL)*1.1);
    CHECK(tone(9,1,100,0.01,NULL)>tone(9,0,100,0.01,NULL)*1.1);
    CHECK(tone(10,1,400,0.01,NULL)>tone(10,0,400,0.01,NULL)*1.5);
    double cab=tone(11,1,10000,0.01,NULL)/tone(11,0,10000,0.01,NULL);
    printf("cab 10 kHz ratio %.6f\n",cab); CHECK(cab<0.4);
}
static void stress(void) {
    SAB_dumble_tst a,b; SAB_dumble_init(&a); SAB_dumble_init(&b);
    unsigned rng=1234567;
    for(int i=0;i<300000;i++) {
        rng=1664525U*rng+1013904223U;
        if((i%37)==0) for(int p=0;p<12;p++) {
            rng=1664525U*rng+1013904223U;
            a.intercom_parameters_aun[p].value_u8=(uint8_t)(rng>>24);
        }
        float x=((float)(rng>>8)/8388608.0f-1.0f)*2147483648.0f;
        if(i%997==0) x=NAN;
        if(i%991==0) x=INFINITY;
        if(i%983==0) x=-3.4e38f;
        float y=SAB_dumble_process(&a,x);
        CHECK(isfinite(y)); CHECK(fabsf(y)<2147483648.0f);
        CHECK(SAB_dumble_process(&b,0)==0); /* no shared mutable DSP state */
    }
    SAB_dumble_init(&a);
    for(int i=0;i<48000;i++) CHECK(SAB_dumble_process(&a,0)==0);
    /* All 256 raw bytes select the documented bin (observe first slew step). */
    const int edges[6]={0,43,86,128,171,214};
    for(int raw=0;raw<256;raw++) {
        SAB_dumble_init(&a);
        a.intercom_parameters_aun[5].value_u8=(uint8_t)raw;
        a.intercom_parameters_aun[6].value_u8=(uint8_t)raw;
        int bin=0;
        for(int k=1;k<6;k++) if(raw>=edges[k]) bin=k;
        float lo=a.low.b0+0.00208f*(a.low_table[bin][0]-a.low.b0);
        float hi=a.high.b0+0.00208f*(a.high_table[bin][0]-a.high.b0);
        (void)SAB_dumble_process(&a,0);
        CHECK(fabsf(a.low.b0-lo)<1e-7f); CHECK(fabsf(a.high.b0-hi)<1e-7f);
    }
    double prevlo=0,prevhi=0;
    for(int k=0;k<6;k++) {
        double lo=tone(5,edges[k],60,0.002,NULL),hi=tone(6,edges[k],9000,0.002,NULL);
        CHECK(lo>prevlo); CHECK(hi>prevhi); prevlo=lo; prevhi=hi;
    }
    /* Switching every control must slew rather than jump to its endpoint. */
    SAB_dumble_init(&a);
    for(int p=0;p<12;p++) a.intercom_parameters_aun[p].value_u8=255;
    (void)SAB_dumble_process(&a,0);
    CHECK(a.smooth[0]>32 && a.smooth[0]<33);
    CHECK(a.smooth[11]>0 && a.smooth[11]<0.01f);
    SAB_dumble_delete(&a);
    printf("PASS stress: 300000 changing-config samples incl NaN/Inf/FLT extremes\n");
}
static void alias_check(void) {
    SAB_dumble_tst f; SAB_dumble_init(&f);
    f.intercom_parameters_aun[0].value_u8=255;
    f.intercom_parameters_aun[6].value_u8=255;
    f.intercom_parameters_aun[7].value_u8=64;
    double re=0,im=0,ar=0,ai=0;
    for(int i=0;i<72000;i++) {
        double phase=6.283185307179586*i/48000;
        double y=SAB_dumble_process(&f,(float)(2147483648.0*0.2*sin(9000*phase)))/2147483648.0;
        if(i>=24000) {
            re+=y*cos(9000*phase); im+=y*sin(9000*phase);
            ar+=y*cos(21000*phase); ai+=y*sin(21000*phase);
        }
    }
    double ratio=sqrt((ar*ar+ai*ai)/(re*re+im*im));
    printf("9kHz driven tone 21kHz folded third/fundamental %.8f\n",ratio);
    CHECK(ratio<0.01);
}
int main(void) {
    controls(); stress(); alias_check();
    SAB_dumble_tst a, b;
    SAB_dumble_init(&a); SAB_dumble_init(&b);
    CHECK(strcmp(a.intercom_fx_data.name,"Dumble")==0);
    CHECK(a.intercom_parameters_aun[11].value_u8==0);
    for(int i=0;i<48000;i++) CHECK(SAB_dumble_process(&a,0)==0);
    for(int i=0;i<10000;i++) {
        float x=200000000.0f*sinf((float)i*0.04f);
        float y=SAB_dumble_process(&a,x);
        CHECK(isfinite(y)); CHECK(fabsf(y)<2147483648.0f);
        CHECK(y==SAB_dumble_process(&b,x));
    }
    SAB_dumble_init(&a); SAB_dumble_init(&b);
    CHECK(SAB_dumble_process(&a,0)==0);
    printf("PASS Dumble silence/reset/independent state; host instance=%zu bytes\n",sizeof(a));
    return 0;
}
'''

def compile_run(source, optimized):
    scratch = Path.home()/'AppData/Local/hermes/cache/scratch'
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='dumble_', dir=scratch) as directory:
        build = Path(directory)
        (build/'sab_intercom.h').write_text('#include "sab_i2c_protocol_types.h"\n#define NUM_OF_MAX_PARAMS 12\nvoid add_parameter(sab_fx_param_tun*, char*, param_type_ten, uint8_t);\n')
        harness = build/'test.c'
        harness.write_text(source)
        inc = [build, ROOT/'SAB_effects/Inc', ROOT/'Core/Inc']
        src = [harness, ROOT/'SAB_effects/Src/SAB_dumble.c', ROOT/'SAB_effects/Src/SAB_biquad.c']
        exe = build/('test.exe' if os.name=='nt' else 'test')
        if os.name=='nt':
            vswhere=Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Microsoft Visual Studio/Installer/vswhere.exe'
            vs=subprocess.check_output([str(vswhere),'-latest','-products','*','-requires','Microsoft.VisualStudio.Component.VC.Tools.x86.x64','-property','installationPath'],text=True).strip()
            vcvars=Path(vs)/'VC/Auxiliary/Build/vcvars64.bat'
            flags='/O2' if optimized else '/Od'
            cmd=f'call "{vcvars}" >nul && cl /nologo /W4 /WX /D_CRT_SECURE_NO_WARNINGS /std:c11 /fp:precise {flags} '+ ' '.join(f'/I"{p}"' for p in inc)+' '+ ' '.join(f'"{p}"' for p in src)+f' /Fe:"{exe}"'
            batch=build/'build.cmd'; batch.write_text('@echo off\n'+cmd+'\n')
            result=subprocess.run(['cmd.exe','/d','/c',str(batch)],cwd=build,text=True,capture_output=True)
        else:
            cmd=[shutil.which('cc') or 'clang','-std=c11','-Wall','-Wextra','-Werror','-O2' if optimized else '-O0']
            for p in inc: cmd+=['-I',str(p)]
            result=subprocess.run(cmd+list(map(str,src))+['-lm','-o',str(exe)],cwd=build,text=True,capture_output=True)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        result=subprocess.run([str(exe)],text=True,capture_output=True)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        return result.stdout

class DumbleRuntimeTests(unittest.TestCase):
    def test_audio(self):
        self.assertTrue((ROOT/'SAB_effects/Src/SAB_dumble.c').exists(), 'Dumble implementation missing')
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(compile_run(HARNESS,optimized))

if __name__=='__main__': unittest.main(verbosity=2)
