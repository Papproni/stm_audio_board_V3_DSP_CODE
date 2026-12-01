"""Compile the real BE-OD DSP wrapper against HAL/intercom shims."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = r'''
#include "SAB_be_od.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
void add_parameter(sab_fx_param_tun *p, char *n, param_type_ten t, uint8_t v) {
    strcpy(p->name,n); p->type_en=t; p->value_u8=v;
}
#define CHECK(x) do { if(!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); exit(1); } } while(0)
static double measure(int param, int raw, double hz, double amp, double *thd) {
    SAB_be_od_tst f; SAB_be_od_init(&f);
    if(param>=0) f.intercom_parameters_aun[param].value_u8=(uint8_t)raw;
    double re[7]={0}, im[7]={0}, energy=0;
    for(int i=0;i<72000;i++) {
        double phase=6.283185307179586*hz*i/48000.0;
        double y=SAB_be_od_process(&f,(float)(2147483648.0*amp*sin(phase)))/2147483648.0;
        CHECK(isfinite(y)); CHECK(fabs(y)<=0.99001);
        if(i>=24000) {
            energy+=y*y;
            for(int h=1;h<=6;h++) { re[h]+=y*cos(h*phase); im[h]+=y*sin(h*phase); }
        }
    }
    double fundamental=re[1]*re[1]+im[1]*im[1], harmonics=0;
    for(int h=2;h<=6;h++) harmonics+=re[h]*re[h]+im[h]*im[h];
    if(thd) *thd=sqrt(harmonics/fundamental);
    return sqrt(energy/48000.0);
}
int main(void) {
    SAB_be_od_tst f; SAB_be_od_init(&f);
    CHECK(strcmp(f.intercom_fx_data.name,"BE-OD")==0);
    const char *names[7]={"GAIN","TGHT","PRES","TREB","BASS","VOL","TRIM"};
    const unsigned indices[7]={0,1,2,3,4,5,6};
    const unsigned defaults[7]={160,96,160,160,170,96,128};
    for(unsigned i=0;i<7;i++) {
        CHECK(strcmp(f.intercom_parameters_aun[indices[i]].name,names[i])==0);
        CHECK(f.intercom_parameters_aun[indices[i]].type_en==PARAM_TYPE_POT);
        CHECK(f.intercom_parameters_aun[indices[i]].value_u8==defaults[i]);
    }
    for(int i=7;i<12;i++) CHECK(f.intercom_parameters_aun[i].type_en==PARAM_TYPE_UNUSED);
    CHECK(f.intercom_fx_data.fx_state_en==FX_STATE_OFF);
    double low_gain, high_gain;
    double a=measure(0,0,997,0.0008,&low_gain);
    double b=measure(0,255,997,0.0008,&high_gain);
    printf("GAIN RMS %.7f -> %.7f; THD %.5f -> %.5f\n",a,b,low_gain,high_gain);
    CHECK(b>a*1.05); CHECK(high_gain>low_gain+0.005);
    double tight_low=measure(1,0,220,0.0002,NULL)/measure(1,0,1000,0.0002,NULL);
    double tight_high=measure(1,255,220,0.0002,NULL)/measure(1,255,1000,0.0002,NULL);
    printf("TIGHT low/1k %.5f -> %.5f\n",tight_low,tight_high);
    CHECK(tight_high<tight_low*0.65);
    double presence_dark=measure(2,0,6000,0.0001,NULL)/measure(2,0,1000,0.0001,NULL);
    double presence_bright=measure(2,255,6000,0.0001,NULL)/measure(2,255,1000,0.0001,NULL);
    printf("PRES 6k/1k %.5f -> %.5f\n",presence_dark,presence_bright);
    CHECK(presence_bright>presence_dark*1.25);
    double treble_dark=measure(3,0,6000,0.0001,NULL)/measure(3,0,1000,0.0001,NULL);
    double treble_bright=measure(3,255,6000,0.0001,NULL)/measure(3,255,1000,0.0001,NULL);
    printf("TREB 6k/1k %.5f -> %.5f\n",treble_dark,treble_bright);
    CHECK(treble_bright>treble_dark*1.2);
    CHECK(measure(5,0,997,0.001,NULL)<1e-7);
    CHECK(measure(5,128,997,0.001,NULL)>measure(5,0,997,0.001,NULL)*1000.0);
    double bass_low=measure(4,0,70,0.00003,NULL)/measure(4,0,500,0.00003,NULL);
    double bass_high=measure(4,255,70,0.00003,NULL)/measure(4,255,500,0.00003,NULL);
    printf("BASS 70/500 %.5f -> %.5f\n",bass_low,bass_high);
    CHECK(bass_low>bass_high*1.05);
    double trim_low, trim_high;
    measure(6,0,997,0.001,&trim_low); measure(6,255,997,0.001,&trim_high);
    CHECK(trim_high>trim_low+0.005);
    puts("PASS BE-OD controls, response, distortion, output guard");
    return 0;
}
'''

def compile_run(optimized):
    scratch = Path(os.environ.get('TMPDIR', str(Path.home()/'AppData/Local/hermes/cache/scratch')))
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='beod_', dir=scratch) as directory:
        build = Path(directory)
        (build/'sab_intercom.h').write_text('#include "sab_i2c_protocol_types.h"\n#define NUM_OF_MAX_PARAMS 12\nvoid add_parameter(sab_fx_param_tun*, char*, param_type_ten, uint8_t);\n')
        harness=build/'test.c'; harness.write_text(HARNESS)
        includes=[build,ROOT/'SAB_effects/Inc',ROOT/'Core/Inc']
        sources=[harness,ROOT/'SAB_effects/Src/SAB_be_od.c',ROOT/'SAB_effects/Src/SAB_biquad.c']
        exe=build/('test.exe' if os.name=='nt' else 'test')
        if os.name=='nt':
            vswhere=Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Microsoft Visual Studio/Installer/vswhere.exe'
            vs=subprocess.check_output([str(vswhere),'-latest','-products','*','-requires','Microsoft.VisualStudio.Component.VC.Tools.x86.x64','-property','installationPath'],text=True).strip()
            vcvars=Path(vs)/'VC/Auxiliary/Build/vcvars64.bat'
            flags='/O2' if optimized else '/Od'
            cmd=f'call "{vcvars}" >nul && cl /nologo /W4 /WX /D_CRT_SECURE_NO_WARNINGS /std:c11 /fp:precise {flags} '+' '.join(f'/I"{p}"' for p in includes)+' '+' '.join(f'"{p}"' for p in sources)+f' /Fe:"{exe}"'
            batch=build/'build.cmd'; batch.write_text('@echo off\n'+cmd+'\n')
            result=subprocess.run(['cmd.exe','/d','/c',str(batch)],cwd=build,text=True,capture_output=True,timeout=60)
        else:
            cmd=[shutil.which('cc') or 'clang','-std=c11','-Wall','-Wextra','-Werror','-O2' if optimized else '-O0']
            for p in includes: cmd+=['-I',str(p)]
            result=subprocess.run(cmd+list(map(str,sources))+['-lm','-o',str(exe)],cwd=build,text=True,capture_output=True,timeout=60)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        result=subprocess.run([str(exe)],text=True,capture_output=True,timeout=90)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        return result.stdout

class BEODRuntimeTests(unittest.TestCase):
    def test_audio_and_controls(self):
        self.assertTrue((ROOT/'SAB_effects/Src/SAB_be_od.c').exists(),'BE-OD implementation missing')
        for optimized in (False,True):
            with self.subTest(optimized=optimized): print(compile_run(optimized))

if __name__=='__main__': unittest.main(verbosity=2)
