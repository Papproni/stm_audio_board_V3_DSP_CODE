"""Polyphonic pitch extraction from a single real-C guitar input."""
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
#define CHECK(c) do { if(!(c)) { fprintf(stderr,"FAIL line %d: %s\n",__LINE__,#c); return 1; } } while(0)
static SAB_triangle_tst fx;
int main(void) {
    unsigned i;
    SAB_triangle_init(&fx);
    for(i=0;i<48000;i++) {
        double t=(double)i/48000.0;
        float x=(float)(0.18*sin(2*PI*110*t)+0.08*sin(2*PI*220*t)
                       +0.03*sin(2*PI*330*t)+0.17*sin(2*PI*146.832*t)
                       +0.07*sin(2*PI*293.664*t)+0.22*sin(2*PI*164.814*t)
                       +0.09*sin(2*PI*329.628*t)+0.16*sin(2*PI*196.0*t)
                       +0.06*sin(2*PI*392.0*t))*2147483648.0f;
        float y=SAB_triangle_process(&fx,x);
        CHECK(isfinite(y));
    }
    CHECK(fx.detected_count>=4);
    {
        unsigned found110=0,found147=0,found165=0,found196=0,j;
        for(j=0;j<fx.detected_count;j++) {
            if(fabsf(fx.detected_frequencies[j]-110.0f)<4.0f) found110=1;

            if(fabsf(fx.detected_frequencies[j]-146.832f)<5.0f) found147=1;
            if(fabsf(fx.detected_frequencies[j]-164.814f)<5.0f) found165=1;
            if(fabsf(fx.detected_frequencies[j]-196.0f)<5.0f) found196=1;

        }
        CHECK(found110);

        CHECK(found147);
        CHECK(found165);
        CHECK(found196);

    }
    printf("PASS polyphonic: %u notes %.2f/%.2f Hz\n",fx.detected_count,
           fx.detected_frequencies[0],fx.detected_frequencies[1]);
    return 0;
}
'''

def compile_run(optimized):
    scratch=os.environ.get('TMPDIR') or str(Path.home()/'AppData/Local/hermes/cache/scratch')
    Path(scratch).mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='sab_triangle_poly_',dir=scratch) as d:
        b=Path(d)
        (b/'sab_intercom.h').write_text('#include "sab_i2c_protocol_types.h"\n#define NUM_OF_MAX_PARAMS 12\nvoid add_parameter(sab_fx_param_tun*,char*,param_type_ten,uint8_t);\n')
        (b/'support.c').write_text('#include "sab_intercom.h"\n#include <string.h>\nvoid add_parameter(sab_fx_param_tun*p,char*n,param_type_ten t,uint8_t v){strcpy(p->name,n);p->type_en=t;p->value_u8=v;}\n')
        (b/'test.c').write_text(HARNESS,encoding='utf-8')
        sources=[b/'test.c',b/'support.c',SRC/'SAB_triangle.c',SRC/'SAB_biquad.c']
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

class TrianglePolyphonicTests(unittest.TestCase):
    def test_two_simultaneous_fundamentals_are_detected(self):
        for optimized in (False,True):
            with self.subTest(optimized=optimized): print(compile_run(optimized))

if __name__=='__main__': unittest.main(verbosity=2)
