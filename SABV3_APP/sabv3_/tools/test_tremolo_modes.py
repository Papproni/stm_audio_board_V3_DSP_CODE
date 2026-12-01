"""Real-C tremolo synchronization, inversion, and envelope mode tests."""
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
#include "SAB_tremolo.h"
#include <math.h>
#include <stdio.h>
#include <string.h>
#define CHECK(c) do { if(!(c)) { fprintf(stderr,"FAIL %d: %s\n",__LINE__,#c); return 1; } } while(0)
static SAB_tremolo_tst fx;

int main(void) {
    static const uint8_t raw_divisions[7]={0,37,74,110,147,183,220};
    static const uint8_t raw_division_ends[7]={36,73,109,146,182,219,255};
    static const float rates[7]={2.0f,2.6666667f,3.0f,4.0f,6.0f,8.0f,16.0f};
    SAB_tremolo_init(&fx);
    CHECK(strcmp(fx.intercom_parameters_aun[4].name,"BPM")==0);
    CHECK(strcmp(fx.intercom_parameters_aun[5].name,"DIV")==0);
    CHECK(strcmp(fx.intercom_parameters_aun[9].name,"EVR")==0);
    CHECK(strcmp(fx.intercom_parameters_aun[10].name,"EVD")==0);
    fx.intercom_parameters_aun[6].value_u8=69;
    fx.intercom_parameters_aun[7].value_u8=69;
    fx.intercom_parameters_aun[8].value_u8=69;
    (void)SAB_tremolo_process(&fx,0.0f);
    CHECK(fx.sync_mode_u8==0U && fx.invert_mode_u8==0U && fx.envelope_mode_u8==0U);
    fx.intercom_parameters_aun[6].value_u8=1;
    fx.intercom_parameters_aun[4].value_u8=102;
    for(unsigned i=0;i<7;i++) {
        fx.intercom_parameters_aun[5].value_u8=raw_divisions[i];
        (void)SAB_tremolo_process(&fx,0.0f);
        CHECK(fabsf(fx.rate_f32-rates[i])<0.03f);
    }
    for(unsigned i=0;i<7;i++) {
        fx.intercom_parameters_aun[5].value_u8=raw_division_ends[i];
        (void)SAB_tremolo_process(&fx,0.0f);
        CHECK(fabsf(fx.rate_f32-rates[i])<0.03f);
    }

    SAB_tremolo_init(&fx);
    fx.intercom_parameters_aun[1].value_u8=255;
    fx.intercom_parameters_aun[3].value_u8=85;
    float normal=SAB_tremolo_process(&fx,1.0f);
    SAB_tremolo_init(&fx);
    fx.intercom_parameters_aun[1].value_u8=255;
    fx.intercom_parameters_aun[3].value_u8=85;
    fx.intercom_parameters_aun[7].value_u8=1;
    float inverted=SAB_tremolo_process(&fx,1.0f);
    CHECK(fabsf(normal+inverted-1.0f)<0.02f);

    SAB_tremolo_init(&fx);
    fx.intercom_parameters_aun[0].value_u8=0;
    fx.intercom_parameters_aun[8].value_u8=1;
    fx.intercom_parameters_aun[9].value_u8=255;
    fx.intercom_parameters_aun[10].value_u8=0;
    for(unsigned i=0;i<2000;i++) (void)SAB_tremolo_process(&fx,1.0f);
    float picked_rate=fx.rate_f32;
    for(unsigned i=0;i<24000;i++) (void)SAB_tremolo_process(&fx,0.0f);
    CHECK(picked_rate>fx.rate_f32+1.0f);
    CHECK(fx.rate_f32<1.0f);

    SAB_tremolo_init(&fx);
    fx.intercom_parameters_aun[0].value_u8=0;
    fx.intercom_parameters_aun[8].value_u8=1;
    fx.intercom_parameters_aun[9].value_u8=128;
    for(unsigned i=0;i<2000;i++) (void)SAB_tremolo_process(&fx,1.0f);
    CHECK(fabsf(fx.rate_f32-0.5f)<0.001f);

    SAB_tremolo_init(&fx);
    fx.intercom_parameters_aun[0].value_u8=255;
    fx.intercom_parameters_aun[8].value_u8=1;
    fx.intercom_parameters_aun[9].value_u8=0;
    for(unsigned i=0;i<2000;i++) (void)SAB_tremolo_process(&fx,1.0f);
    CHECK(fx.rate_f32<9.0f && fx.rate_f32>0.1f);

    SAB_tremolo_init(&fx);
    fx.intercom_parameters_aun[0].value_u8=0;
    fx.intercom_parameters_aun[8].value_u8=1;
    fx.intercom_parameters_aun[9].value_u8=255;
    fx.intercom_parameters_aun[10].value_u8=255;
    for(unsigned i=0;i<2000;i++) (void)SAB_tremolo_process(&fx,1.0f);
    CHECK(fx.depth_f32>0.9f);
    printf("PASS seven note values, inversion, envelope rate/depth response\n");
    SAB_tremolo_init(&fx);
    fx.intercom_parameters_aun[8].value_u8=1;
    fx.intercom_parameters_aun[9].value_u8=255;
    (void)SAB_tremolo_process(&fx,0.1f);
    CHECK(fx.env_follower_f32>0.0002f && fx.env_follower_f32<0.0003f);
    return 0;
}
'''


def compile_run(optimized):
    scratch = os.environ.get('TMPDIR') or str(Path.home() / 'AppData/Local/hermes/cache/scratch')
    Path(scratch).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='sab_tremolo_modes_', dir=scratch) as d:
        b = Path(d)
        (b / 'arm_math.h').write_text('#include <math.h>\n#define PI 3.14159265358979323846f\nstatic inline float arm_sin_f32(float x){return sinf(x);}\n')
        (b / 'sab_intercom.h').write_text(
            '#include "sab_i2c_protocol_types.h"\n#include <string.h>\n#define NUM_OF_MAX_PARAMS 12\n'
            'float conv_raw_to_param_value(uint8_t,float,float);\n'
            'void add_parameter(sab_fx_param_tun*,char*,param_type_ten,uint8_t);\n')
        (b / 'support.c').write_text(
            '#include "sab_intercom.h"\n#include <string.h>\n'
            'float conv_raw_to_param_value(uint8_t v,float l,float h){return l+(float)v/255.0f*(h-l);}\n'
            'void add_parameter(sab_fx_param_tun*p,char*n,param_type_ten t,uint8_t v){strcpy(p->name,n);p->type_en=t;p->value_u8=v;}\n')
        (b / 'test.c').write_text(HARNESS, encoding='utf-8')
        sources = [b / 'test.c', b / 'support.c', SRC / 'SAB_tremolo.c']
        exe = b / ('test.exe' if os.name == 'nt' else 'test')
        if os.name == 'nt':
            vswhere = Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')) / 'Microsoft Visual Studio/Installer/vswhere.exe'
            install = subprocess.check_output([str(vswhere), '-latest', '-products', '*', '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64', '-property', 'installationPath'], text=True).strip()
            cmd = f'call "{Path(install)/"VC/Auxiliary/Build/vcvars64.bat"}" >nul && cl /nologo /D_CRT_SECURE_NO_WARNINGS /W4 /WX /wd4100 /wd4101 /wd4189 /wd4244 /std:c11 /fp:precise {"/O2" if optimized else "/Od"} /I"{b}" /I"{INC}" /I"{ROOT / "Core/Inc"}" '+' '.join(f'"{p}"' for p in sources)+f' /Fe:"{exe}"'
            (b / 'build.cmd').write_text('@echo off\n' + cmd + '\n', encoding='utf-8')
            result = subprocess.run(['cmd.exe', '/d', '/c', str(b / 'build.cmd')], cwd=b, text=True, capture_output=True)
        else:
            cc = shutil.which('cc') or shutil.which('clang')
            result = subprocess.run([cc, '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2' if optimized else '-O0', '-I', str(b), '-I', str(INC), '-I', str(ROOT / 'Core/Inc'), *map(str, sources), '-lm', '-o', str(exe)], text=True, capture_output=True)
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)
        result = subprocess.run([str(exe)], text=True, capture_output=True)
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)
        return result.stdout.strip()


class TremoloModeTests(unittest.TestCase):
    def test_sync_inversion_and_envelope_modes(self):
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                self.assertIn('PASS seven note values', compile_run(optimized))


if __name__ == '__main__':
    unittest.main(verbosity=2)
