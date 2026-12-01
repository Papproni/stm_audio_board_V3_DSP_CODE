"""Real-C triangle synth regression, optimized and unoptimized."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
INC = ROOT / 'SAB_effects/Inc'
SRC = ROOT / 'SAB_effects/Src'

HARNESS = r'''
#include "SAB_triangle.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define PI 3.14159265358979323846
#define CHECK(c) do { if(!(c)) { fprintf(stderr,"FAIL line %d: %s\\n",__LINE__,#c); return 1; } } while(0)
static SAB_triangle_tst fx;
static double re1,im1,re3,im3;

int main(void) {
    unsigned i;
    SAB_triangle_init(&fx);
    CHECK(strcmp(fx.intercom_fx_data.name,"TriWave")==0);
    CHECK(fx.intercom_parameters_aun[0].value_u8==200);
    for(i=0;i<96000;i++) {
        float x=(float)(0.5*sin(2*PI*220*i/48000))*2147483648.0f;
        float y=SAB_triangle_process(&fx,x);
        CHECK(isfinite(y));

        if(i>=48000) {
            double w=0.5-0.5*cos(2*PI*(i-48000)/47999.0);
            re1+=y*w*cos(2*PI*220*(i-48000)/48000);
            im1-=y*w*sin(2*PI*220*(i-48000)/48000);
            re3+=y*w*cos(2*PI*660*(i-48000)/48000);
            im3-=y*w*sin(2*PI*660*(i-48000)/48000);
        }
    }
    CHECK(fx.detected_count>=1);
    fprintf(stderr,"FREQ %.3f count %u\\n",fx.detected_frequencies[0],fx.detected_count);
    CHECK(fabs(fx.detected_frequencies[0]-220)<2);
    CHECK(hypot(re1,im1)>1000);
    CHECK(hypot(re3,im3)>100);
    CHECK(hypot(re1,im1)>hypot(re3,im3)*3);
    printf("PASS triangle: f0 %.2f Hz, third/fund %.3f\n",fx.detected_frequencies[0],hypot(re3,im3)/hypot(re1,im1));
    return 0;
}
'''


def compile_run(optimized):
    scratch = os.environ.get('TMPDIR') or str(Path.home() / 'AppData/Local/hermes/cache/scratch')
    Path(scratch).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='sab_triangle_', dir=scratch) as d:
        b = Path(d)
        (b/'sab_intercom.h').write_text('#include "sab_i2c_protocol_types.h"\n#define NUM_OF_MAX_PARAMS 12\nvoid add_parameter(sab_fx_param_tun*,char*,param_type_ten,uint8_t);\n')
        (b/'support.c').write_text('#include "sab_intercom.h"\n#include <string.h>\nvoid add_parameter(sab_fx_param_tun*p,char*n,param_type_ten t,uint8_t v){strcpy(p->name,n);p->type_en=t;p->value_u8=v;}\n')
        (b/'test.c').write_text(HARNESS, encoding='utf-8')
        sources=[b/'test.c',b/'support.c',SRC/'SAB_triangle.c',SRC/'SAB_harmonizer_dsp.c',SRC/'SAB_biquad.c']
        exe=b/('test.exe' if os.name=='nt' else 'test')
        if os.name=='nt':
            vswhere=Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Microsoft Visual Studio/Installer/vswhere.exe'
            install=subprocess.check_output([str(vswhere),'-latest','-products','*','-requires','Microsoft.VisualStudio.Component.VC.Tools.x86.x64','-property','installationPath'],text=True).strip()
            cmd=f'call "{Path(install)/"VC/Auxiliary/Build/vcvars64.bat"}" >nul && cl /nologo /D_CRT_SECURE_NO_WARNINGS /W4 /WX /std:c11 /fp:precise {"/O2" if optimized else "/Od"} /I"{b}" /I"{INC}" /I"{ROOT / "Core/Inc"}" '+' '.join(f'"{p}"' for p in sources)+f' /Fe:"{exe}"'
            (b/'build.cmd').write_text('@echo off\n'+cmd+'\n',encoding='utf-8')
            result=subprocess.run(['cmd.exe','/d','/c',str(b/'build.cmd')],cwd=b,text=True,capture_output=True)
        else:
            cc=shutil.which('cc') or shutil.which('clang')
            result=subprocess.run([cc,'-std=c11','-Wall','-Wextra','-Werror','-O2' if optimized else '-O0','-I',str(b),'-I',str(INC),'-I',str(ROOT/'Core/Inc'),*map(str,sources),'-lm','-o',str(exe)],text=True,capture_output=True)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        result=subprocess.run([str(exe)],text=True,capture_output=True)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        return result.stdout.strip()

class TriangleRuntimeTests(unittest.TestCase):
    def test_synth_tracks_pitch_and_emits_triangle_harmonics(self):
        for optimized in (False,True):
            with self.subTest(optimized=optimized): print(compile_run(optimized))

if __name__=='__main__': unittest.main(verbosity=2)
