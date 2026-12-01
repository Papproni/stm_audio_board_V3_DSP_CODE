"""Real-C alias regression for the hard-clipping Fuzz effect."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = Path.home() / 'AppData/Local/hermes/cache/scratch'
os.environ['TMPDIR'] = str(SCRATCH)

HARNESS = r'''
#include "SAB_fuzz.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define SCALE 563647235.0f
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); return 1; } } while (0)
void add_parameter(sab_fx_param_tun *p, char *name, param_type_ten type, uint8_t value)
{
    strcpy(p->name, name); p->type_en = type; p->value_u8 = value;
}
float conv_raw_to_param_value(uint8_t raw, float lo, float hi)
{
    return lo + (hi-lo) * ((float)raw / 255.0f);
}

int main(void)
{
    SAB_fuzz_tst fx; SAB_fuzz_init(&fx);
    fx.intercom_parameters_aun[0].value_u8 = 128;
    fx.intercom_parameters_aun[1].value_u8 = 255;
    double fr=0, fi=0, ar=0, ai=0;
    for (int n=0; n<72000; ++n) {
        const double phase=6.283185307179586*9000.0*n/48000.0;
        const float input=(float)(SCALE*0.9*sin(phase));
        const float output=SAB_fuzz_process(&fx,input)/SCALE;
        if (n>=24000) {
            fr+=output*cos(phase); fi+=output*sin(phase);
            ar+=output*cos(6.283185307179586*21000.0*n/48000.0);
            ai+=output*sin(6.283185307179586*21000.0*n/48000.0);
        }
    }
    const double ratio=sqrt((ar*ar+ai*ai)/(fr*fr+fi*fi));
    printf("Fuzz 9kHz third-harmonic alias/fundamental: %.6f\n",ratio);
    CHECK(isfinite(ratio) && ratio<0.08);
    return 0;
}
'''


def compile_run(optimized):
    SCRATCH.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='fuzz_alias_', dir=SCRATCH) as directory:
        build=Path(directory)
        (build/'sab_intercom.h').write_text('#include "sab_i2c_protocol_types.h"\n#define NUM_OF_MAX_PARAMS 12\nvoid add_parameter(sab_fx_param_tun*,char*,param_type_ten,uint8_t);\nfloat conv_raw_to_param_value(uint8_t,float,float);\n')
        harness=build/'test.c'; harness.write_text(HARNESS)
        includes=[build,ROOT/'SAB_effects/Inc',ROOT/'Core/Inc']
        sources=[harness,ROOT/'SAB_effects/Src/SAB_fuzz.c',ROOT/'SAB_effects/Src/SAB_biquad.c']
        exe=build/('test.exe' if os.name=='nt' else 'test')
        if os.name=='nt':
            vswhere=Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Microsoft Visual Studio/Installer/vswhere.exe'
            vs=subprocess.check_output([str(vswhere),'-latest','-products','*','-requires','Microsoft.VisualStudio.Component.VC.Tools.x86.x64','-property','installationPath'],text=True).strip()
            vcvars=Path(vs)/'VC/Auxiliary/Build/vcvars64.bat'
            flags='/O2' if optimized else '/Od'
            command=f'call "{vcvars}" >nul && cl /nologo /W4 /WX /D_CRT_SECURE_NO_WARNINGS /std:c11 /fp:precise {flags} /wd4013 /wd4100 /wd4305 '
            command+=' '.join(f'/I"{p}"' for p in includes)+' '
            command+=' '.join(f'"{p}"' for p in sources)+f' /Fe:"{exe}"'
            batch=build/'build.cmd'; batch.write_text('@echo off\n'+command+'\n')
            result=subprocess.run(['cmd.exe','/d','/c',str(batch)],cwd=build,text=True,capture_output=True,timeout=90)
        else:
            command=[shutil.which('cc') or 'clang','-std=c11','-Wall','-Wextra','-Werror','-O2' if optimized else '-O0']
            for path in includes: command+=['-I',str(path)]
            result=subprocess.run(command+list(map(str,sources))+['-lm','-o',str(exe)],cwd=build,text=True,capture_output=True,timeout=90)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        result=subprocess.run([str(exe)],text=True,capture_output=True,timeout=90)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        return result.stdout


class FuzzAliasingTests(unittest.TestCase):
    def test_hard_clipper_filters_folded_third_harmonic(self):
        for optimized in (False,True):
            with self.subTest(optimized=optimized):
                output=compile_run(optimized)
                self.assertIn('Fuzz 9kHz',output)
