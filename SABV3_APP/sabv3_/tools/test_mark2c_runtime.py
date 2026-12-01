"""Real-C behavioral tests for the Mark II-C DSP wrapper."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

import cmsis_host

ROOT = Path(__file__).resolve().parents[1]
os.environ['TMPDIR'] = str(Path.home()/'AppData/Local/hermes/cache/scratch')

PRELUDE = r'''
#include "SAB_mark2c.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
float32_t mark2c_hpf_process(SAB_mark2c_tst*,float32_t);
void add_parameter(sab_fx_param_tun *p,char *name,param_type_ten type,uint8_t value) {
    strcpy(p->name,name); p->type_en=type; p->value_u8=value;
}
float32_t conv_raw_to_param_value(uint8_t value,float32_t low,float32_t high) {
    return low+((float32_t)value/255.0f)*(high-low);
}
#define CHECK(x) do { if(!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); exit(1); } } while(0)
'''

SILENCE_HAS_NO_DC = r'''
int main(void) {
    SAB_mark2c_tst fx;
    SAB_mark2c_init(&fx);
    double peak=0.0, mean=0.0;
    for(int n=0;n<48000;n++) {
        double y=(double)SAB_mark2c_process(&fx,0.0f)/563647235.0;
        CHECK(isfinite(y));
        if(fabs(y)>peak) peak=fabs(y);
        mean+=y;
    }
    printf("zero-input peak %.9g mean %.9g\n",peak,mean/48000.0);
    CHECK(peak<1e-8);
    return 0;
}'''

LOW_E_INPUT_RESPONSE = r'''
int main(void) {
    SAB_mark2c_tst fx;
    SAB_mark2c_init(&fx);
    double in_energy=0.0,out_energy=0.0;
    for(int n=0;n<48000;n++) {
        float x=(float)sin(6.283185307179586*82.4*n/48000.0);
        float y=mark2c_hpf_process(&fx,x);
        if(n>=24000) { in_energy+=(double)x*x; out_energy+=(double)y*y; }
    }
    double ratio=sqrt(out_energy/in_energy);
    printf("82.4 Hz input coupling gain %.9g\n",ratio);
    CHECK(ratio>0.95);
    return 0;
}'''

LIFECYCLE = r'''
int main(void) {
    SAB_mark2c_tst fx;
    SAB_mark2c_init(&fx);
    const int defaults[12]={0,128,204,128,255,77,128,128,128,128,128,179};
    const char *names[12]={"BASS","MIDL","TREB","PRE","LDRV","MAST",
                           "80","240","750","2k2","6k6","PRES"};
    CHECK(strcmp(fx.intercom_fx_data.name,"MarkIIc")==0);
    CHECK(fx.intercom_fx_data.fx_state_en==FX_STATE_OFF);
    for(int p=0;p<12;p++) {
        CHECK(fx.intercom_parameters_aun[p].type_en==PARAM_TYPE_POT);
        CHECK(strcmp(fx.intercom_parameters_aun[p].name,names[p])==0);
        CHECK(fx.intercom_parameters_aun[p].value_u8==defaults[p]);
    }
    printf("MarkIIc lifecycle and manual-based starting controls PASS\n");
    return 0;
}'''


TONE_AND_EQ_CONTROLS = r'''
static double rms_for(int slot,int raw,int hz) {
    SAB_mark2c_tst fx; SAB_mark2c_init(&fx);
    for(int p=0;p<12;p++) fx.intercom_parameters_aun[p].value_u8=128;
    fx.intercom_parameters_aun[3].value_u8=255;
    fx.intercom_parameters_aun[4].value_u8=128;
    fx.intercom_parameters_aun[slot].value_u8=(uint8_t)raw;
    double e=0.0;
    for(int n=0;n<48000;n++) {
        float x=(float)(1e-5*563647235.0*sin(6.283185307179586*hz*n/48000.0));
        double y=(double)SAB_mark2c_process(&fx,x)/563647235.0;
        CHECK(isfinite(y));
        if(n>=24000)e+=y*y;
    }
    return sqrt(e/24000.0);
}
int main(void) {
    double b0=rms_for(0,0,80),b1=rms_for(0,255,80);
    double m0=rms_for(1,0,750),m1=rms_for(1,255,750);
    double t0=rms_for(2,0,5000),t1=rms_for(2,255,5000);
    double e0=rms_for(6,0,80),e1=rms_for(6,255,80);
    printf("TMB/GEQ ratios B %.6g M %.6g T %.6g EQ80 %.6g",b1/b0,m1/m0,t1/t0,e1/e0);
    CHECK(b1>b0*4.0); CHECK(m1>m0*8.0); CHECK(t1>t0*8.0); CHECK(e1>e0*8.0);
    return 0;
}'''

LEAD_DRIVE_AND_MASTER = r'''
static double thd_at(int lead) {
    SAB_mark2c_tst fx; SAB_mark2c_init(&fx);
    for(int p=0;p<12;p++) fx.intercom_parameters_aun[p].value_u8=128;
    fx.intercom_parameters_aun[3].value_u8=255;
    fx.intercom_parameters_aun[4].value_u8=(uint8_t)lead;
    fx.intercom_parameters_aun[5].value_u8=128;
    double re[6]={0},im[6]={0};
    for(int n=0;n<48000;n++) {
        double phase=6.283185307179586*1000*n/48000.0;
        double y=(double)SAB_mark2c_process(&fx,(float)(0.002*563647235.0*sin(phase)))/563647235.0;
        CHECK(isfinite(y));
        if(n>=24000) for(int h=1;h<=5;h++) {
            re[h]+=y*cos(h*phase); im[h]+=y*sin(h*phase);
        }
    }
    double f=re[1]*re[1]+im[1]*im[1],harm=0.0;
    for(int h=2;h<=5;h++)harm+=re[h]*re[h]+im[h]*im[h];
    return sqrt(harm/f);
}
int main(void) {
    double low=thd_at(32),high=thd_at(255);
    printf("Lead Drive THD %.6g -> %.6g",low,high);
    CHECK(high>low*1.5);
    SAB_mark2c_tst fx; SAB_mark2c_init(&fx);
    fx.intercom_parameters_aun[5].value_u8=0;
    for(int n=0;n<1000;n++)
        CHECK(SAB_mark2c_process(&fx,(float)(0.1*563647235.0*sin(6.283185307179586*440*n/48000.0)))==0.0f);
    return 0;
}'''

OVERLOAD_FINITE = r'''
int main(void) {
    SAB_mark2c_tst fx; SAB_mark2c_init(&fx);
    const float inputs[]={0.0f,1e9f,-1e9f,3.4e38f,-3.4e38f,NAN,INFINITY,-INFINITY};
    for(int n=0;n<5000;n++) {
        for(int p=0;p<12;p++) fx.intercom_parameters_aun[p].value_u8=(uint8_t)((n*73+p*97)&255);
        float y=SAB_mark2c_process(&fx,inputs[n%8]);
        CHECK(isfinite(y));
        CHECK(y<=2147483520.0f); CHECK(y>=-2147483648.0f);
    }
    puts("overload and non-finite input cases stay finite");
    return 0;
}'''

def compile_run(body, optimized):
    with tempfile.TemporaryDirectory(prefix='mark2c_', dir=os.environ['TMPDIR']) as directory:
        build=Path(directory)
        (build/'sab_intercom.h').write_text(
            '#include "arm_math.h"\n'
            '#include "sab_i2c_protocol_types.h"\n'
            '#define NUM_OF_MAX_PARAMS 12\n'
            'void add_parameter(sab_fx_param_tun*,char*,param_type_ten,uint8_t);\n'
            'float32_t conv_raw_to_param_value(uint8_t,float32_t,float32_t);\n')
        (build/'arm_math.h').write_text('#include "filtering_functions.h"\n')
        kernels=cmsis_host.prepare(build)
        harness=build/'test.c'
        harness.write_text(PRELUDE+body)
        includes=[build,build/'dsp',ROOT/'SAB_effects/Inc',ROOT/'Core/Inc',ROOT/'SAB_effects/Src']
        sources=[harness,ROOT/'SAB_effects/Src/SAB_mark2c.c',ROOT/'SAB_effects/Src/SAB_biquad.c',*kernels]
        exe=build/('test.exe' if os.name=='nt' else 'test')
        if os.name=='nt':
            vswhere=Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Microsoft Visual Studio/Installer/vswhere.exe'
            vs=subprocess.check_output([str(vswhere),'-latest','-products','*','-requires','Microsoft.VisualStudio.Component.VC.Tools.x86.x64','-property','installationPath'],text=True).strip()
            vcvars=Path(vs)/'VC/Auxiliary/Build/vcvars64.bat'
            cmd=f'call "{vcvars}" >nul && cl /nologo /W4 /WX /wd4100 /wd4244 /D_CRT_SECURE_NO_WARNINGS /std:c11 /fp:precise {"/O2" if optimized else "/Od"} /DARM_MATH_LOOPUNROLL '
            cmd+=' '.join(f'/I"{p}"' for p in includes)+' '+' '.join(f'"{p}"' for p in sources)+f' /Fe:"{exe}"'
            batch=build/'build.cmd'; batch.write_text('@echo off\n'+cmd+'\n')
            result=subprocess.run(['cmd.exe','/d','/c',str(batch)],cwd=build,text=True,capture_output=True,timeout=90)
        else:
            cmd=[shutil.which('cc') or 'clang','-std=c11','-Wall','-Wextra','-Werror','-Wno-unused-parameter','-Wno-float-conversion','-O2' if optimized else '-O0','-DARM_MATH_LOOPUNROLL']
            for path in includes: cmd+=['-I',str(path)]
            result=subprocess.run(cmd+list(map(str,sources))+['-lm','-o',str(exe)],cwd=build,text=True,capture_output=True,timeout=90)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        result=subprocess.run([str(exe)],capture_output=True,text=True,timeout=120)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        return result.stdout


class Mark2CRuntimeTests(unittest.TestCase):
    def test_oversampled_waveshapers_limit_folded_harmonics(self):
        source=r'''
int main(void) {
    SAB_mark2c_tst fx; SAB_mark2c_init(&fx);
    fx.intercom_parameters_aun[3].value_u8=255;
    fx.intercom_parameters_aun[4].value_u8=255;
    fx.intercom_parameters_aun[5].value_u8=64;
    double fr=0,fi=0,ar=0,ai=0;
    for(int n=0;n<72000;n++) {
        double phase=6.283185307179586*9000.0*n/48000.0;
        double y=(double)SAB_mark2c_process(&fx,(float)(0.6*563647235.0*sin(phase)))/563647235.0;
        CHECK(isfinite(y));
        if(n>=24000) {
            fr+=y*cos(phase); fi+=y*sin(phase);
            ar+=y*cos(6.283185307179586*21000.0*n/48000.0);
            ai+=y*sin(6.283185307179586*21000.0*n/48000.0);
        }
    }
    double ratio=sqrt((ar*ar+ai*ai)/(fr*fr+fi*fi));
    printf("Mark2c 9kHz third-harmonic alias/fundamental %.6f\n",ratio);
    CHECK(isfinite(ratio) && ratio<0.15);
    return 0;
}'''
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(('O2' if optimized else 'Od')+': '+compile_run(source,optimized))

    def test_zero_input_has_no_dc_from_asymmetric_stages(self):
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(('O2' if optimized else 'Od')+': '+compile_run(SILENCE_HAS_NO_DC, optimized))

    def test_input_coupling_preserves_low_e(self):
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(('O2' if optimized else 'Od')+': '+compile_run(LOW_E_INPUT_RESPONSE, optimized))

    def test_lifecycle_and_stable_control_slots(self):
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(('O2' if optimized else 'Od')+': '+compile_run(LIFECYCLE, optimized))

    def test_tone_and_graphic_eq_controls(self):
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(('O2' if optimized else 'Od')+': '+compile_run(TONE_AND_EQ_CONTROLS, optimized))

    def test_lead_drive_and_master_controls(self):
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(('O2' if optimized else 'Od')+': '+compile_run(LEAD_DRIVE_AND_MASTER, optimized))

    def test_overload_and_nonfinite_input(self):
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(('O2' if optimized else 'Od')+': '+compile_run(OVERLOAD_FINITE, optimized))


if __name__ == '__main__':
    unittest.main(verbosity=2)
