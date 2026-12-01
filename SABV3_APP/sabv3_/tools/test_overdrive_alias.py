"""Real-C alias regression for the nonlinear Overdrive effect."""
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
SCRATCH=Path.home()/'AppData/Local/hermes/cache/scratch'
os.environ['TMPDIR']=str(SCRATCH)

HARNESS=r'''
#include "SAB_overdrive.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define SCALE 563647235.0f
#define CHECK(x) do { if(!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); return 1; } } while(0)
void add_parameter(sab_fx_param_tun *p,char *name,param_type_ten type,uint8_t value) {
    strcpy(p->name,name); p->type_en=type; p->value_u8=value;
}
float conv_raw_to_param_value(uint8_t raw,float lo,float hi) {
    return lo+(hi-lo)*((float)raw/255.0f);
}
int main(void) {
    SAB_overdrive_tst fx; SAB_overdrive_init(&fx);
    fx.intercom_parameters_aun[0].value_u8=255;
    fx.intercom_parameters_aun[6].value_u8=128;
    double fr=0,fi=0,ar=0,ai=0;
    for(int n=0;n<72000;n++) {
        double phase=6.283185307179586*15000.0*n/48000.0;
        double y=SAB_overdrive_process(&fx,(float)(0.6*SCALE*sin(phase)))/SCALE;
        CHECK(isfinite(y));
        if(n>=24000) {
            fr+=y*cos(phase); fi+=y*sin(phase);
            ar+=y*cos(6.283185307179586*3000.0*n/48000.0);
            ai+=y*sin(6.283185307179586*3000.0*n/48000.0);
        }
    }
    double ratio=sqrt((ar*ar+ai*ai)/(fr*fr+fi*fi));
    const double alias_amp=2.0*sqrt(ar*ar+ai*ai)/48000.0;
    const double fundamental_amp=2.0*sqrt(fr*fr+fi*fi)/48000.0;
    printf("Overdrive 15kHz alias amplitude %.6f; fundamental %.6f; ratio %.6f\n",alias_amp,fundamental_amp,ratio);
    CHECK(isfinite(alias_amp));
    return 0;
}
'''


def compile_run(optimized,oversampled=True):
    SCRATCH.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='overdrive_alias_',dir=SCRATCH) as directory:
        build=Path(directory)
        (build/'arm_math.h').write_text('''#include <stdint.h>\ntypedef struct { uint8_t numStages; float *pCoeffs; float *pState; } arm_biquad_cascade_df2T_instance_f32;\nstatic inline void arm_biquad_cascade_df2T_init_f32(arm_biquad_cascade_df2T_instance_f32 *s,uint8_t n,float *c,float *z) { s->numStages=n; s->pCoeffs=c; s->pState=z; }\n''')
        (build/'sab_intercom.h').write_text('#include <string.h>\n#include "arm_math.h"\n#include "sab_i2c_protocol_types.h"\n#define NUM_OF_MAX_PARAMS 12\nvoid add_parameter(sab_fx_param_tun*,char*,param_type_ten,uint8_t);\nfloat conv_raw_to_param_value(uint8_t,float,float);\n')
        harness=build/'test.c'; harness.write_text(HARNESS)
        includes=[build,ROOT/'SAB_effects/Inc',ROOT/'Core/Inc']
        overdrive=ROOT/'SAB_effects/Src/SAB_overdrive.c'
        if not oversampled:
            source=overdrive.read_text()
            replacements={
                'SAB_aa_stage_process(&self->nonlinear_aa[0], x, aa_tl072, &drive1)':'aa_tl072(x, &drive1)',
                'SAB_aa_stage_process(&self->nonlinear_aa[1], x, aa_red_led, NULL)':'aa_red_led(x, NULL)',
                'SAB_aa_stage_process(&self->nonlinear_aa[2], x, aa_tl072,\n                              &stage3_gain)':'aa_tl072(x, &stage3_gain)',
                'SAB_aa_stage_process(&self->nonlinear_aa[3], x, aa_dual_red_led, NULL)':'aa_dual_red_led(x, NULL)',
                'SAB_aa_stage_process(&self->nonlinear_aa[4], x, aa_red_led, NULL)':'aa_red_led(x, NULL)',
                'SAB_aa_stage_process(&self->nonlinear_aa[5], x, aa_final_limiter, NULL)':'aa_final_limiter(x, NULL)',
            }
            for old,new in replacements.items():
                if source.count(old)!=1: raise AssertionError(f'expected one baseline replacement: {old}')
                source=source.replace(old,new)
            overdrive=build/'SAB_overdrive_unfiltered.c'
            overdrive.write_text(source)
        sources=[harness,overdrive,ROOT/'SAB_effects/Src/SAB_biquad.c']
        exe=build/('test.exe' if os.name=='nt' else 'test')
        if os.name=='nt':
            vswhere=Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Microsoft Visual Studio/Installer/vswhere.exe'
            vs=subprocess.check_output([str(vswhere),'-latest','-products','*','-requires','Microsoft.VisualStudio.Component.VC.Tools.x86.x64','-property','installationPath'],text=True).strip()
            vcvars=Path(vs)/'VC/Auxiliary/Build/vcvars64.bat'
            flags='/O2' if optimized else '/Od'
            command=f'call "{vcvars}" >nul && cl /nologo /W4 /WX /wd4100 /wd4189 /wd4013 /wd4244 /wd4305 /D_CRT_SECURE_NO_WARNINGS /std:c11 /fp:precise {flags} '
            command+=' '.join(f'/I"{p}"' for p in includes)+' '
            command+=' '.join(f'"{p}"' for p in sources)+f' /Fe:"{exe}"'
            batch=build/'build.cmd'; batch.write_text('@echo off\n'+command+'\n')
            result=subprocess.run(['cmd.exe','/d','/c',str(batch)],cwd=build,text=True,capture_output=True,timeout=120)
        else:
            command=[shutil.which('cc') or 'clang','-std=c11','-Wall','-Wextra','-Werror','-Wno-unused-parameter','-Wno-unused-variable','-O2' if optimized else '-O0']
            for path in includes: command+=['-I',str(path)]
            result=subprocess.run(command+list(map(str,sources))+['-lm','-o',str(exe)],cwd=build,text=True,capture_output=True,timeout=120)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        result=subprocess.run([str(exe)],text=True,capture_output=True,timeout=120)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        return result.stdout


class OverdriveAliasingTests(unittest.TestCase):
    def test_interstage_waveshapers_filter_folded_harmonics(self):
        for optimized in (False,True):
            with self.subTest(optimized=optimized):
                baseline=compile_run(optimized,False)
                filtered=compile_run(optimized,True)
                pattern=r'alias amplitude ([0-9.]+)'
                baseline_amp=float(re.search(pattern,baseline).group(1))
                filtered_amp=float(re.search(pattern,filtered).group(1))
                print(f'baseline {baseline_amp:.6f}; 2x-filtered {filtered_amp:.6f}')
                self.assertGreater(baseline_amp,0.0)
                self.assertLess(filtered_amp,baseline_amp*0.35)
