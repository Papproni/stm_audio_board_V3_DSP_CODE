"""Real-C reverb shimmer octave-up feedback regression."""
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
#include "SAB_reverb.h"
#include <math.h>
#include <stdio.h>
#include <string.h>
#define CHECK(c) do { if(!(c)) { fprintf(stderr,"FAIL %d: %s\n",__LINE__,#c); return 1; } } while(0)
#define POOL_FLOATS (l_CB0 + l_CB1 + l_CB2 + l_CB3 + l_AP0 + l_AP1 + l_AP2)
float pool[POOL_FLOATS];
unsigned pool_at;
static SAB_reverb_tst fx;
static double re440, im440;

static float run_reverb(unsigned shimmer) {
    pool_at=0U;
    memset(pool,0,sizeof(pool));
    memset(&fx,0,sizeof(fx));
    SAB_reverb_init(&fx);
    fx.intercom_parameters_aun[0].value_u8=255;
    fx.intercom_parameters_aun[1].value_u8=160;
    fx.intercom_parameters_aun[2].value_u8=(uint8_t)shimmer;
    re440=im440=0.0;
    for(unsigned i=0;i<240000U;i++) {
        float in=0.4f*sinf(2.0f*3.14159265358979323846f*220.0f*(float)i/48000.0f);
        float out=SAB_reverb_process(&fx,in);
        CHECK(isfinite(out));
        if(i>=192000U) {
            double angle=2.0*3.14159265358979323846*440.0*(double)(i-192000U)/48000.0;
            re440+=(double)out*cos(angle);
            im440-=(double)out*sin(angle);
        }
    }
    return (float)(hypot(re440,im440) / 48000.0);
}

int main(void) {
    float dry_harmonic=run_reverb(85U);
    CHECK(strcmp(fx.intercom_parameters_aun[2].name,"SHM")==0);
    CHECK(fx.shimmer_amount_f32==0.0f);
    float shimmer_harmonic=run_reverb(1U);
    CHECK(shimmer_harmonic>dry_harmonic*10.0f && shimmer_harmonic>0.0001f);
    printf("PASS shimmer adds octave-up reverb energy: %.9f -> %.9f\n",dry_harmonic,shimmer_harmonic);
    return 0;
}
'''


BLOCK_HARNESS = HARNESS[:HARNESS.index('static double re440')] + r'''
void SAB_reverb_process_block(void *,const float *,float *,unsigned);
#define SAMPLES 17093U
static float input[SAMPLES], ref[SAMPLES], data[SAMPLES];
static void run(float *output, unsigned block, unsigned inplace) {
    const uint8_t time[] = {120U, 255U, 0U, 7U, 91U};
    pool_at=0;
    SAB_reverb_init(&fx);
    for(unsigned base=0, step=0;base<SAMPLES;++step){
        unsigned end=base+3079U;
        if(end>SAMPLES)end=SAMPLES;
        fx.intercom_parameters_aun[0].value_u8=(uint8_t)(35U+29U*step);
        fx.intercom_parameters_aun[1].value_u8=time[step%5U];
        fx.intercom_parameters_aun[2].value_u8=(uint8_t)(step&1U);
        while(base<end){
            unsigned n=end-base<block?end-base:block;
            const float *source=input+base;
            if(inplace){memcpy(output+base,source,n*sizeof(float));source=output+base;}
            SAB_reverb_process_block(&fx,source,output+base,n);
            base+=n;
        }
    }
}
int main(void){
    for(unsigned i=0;i<SAMPLES;++i)input[i]=0.3f*sinf(i*0.0781f)+0.1f*cosf(i*0.023f);
    run(ref,1U,0U);
    for(unsigned n=1;n<=32U;++n)for(unsigned inplace=0;inplace<2;++inplace){
        run(data,n,inplace);
        CHECK(memcmp(data,ref,sizeof data)==0);
    }
    uint64_t hash=UINT64_C(14695981039346656037);
    for(unsigned i=0;i<SAMPLES;++i){
        uint32_t bits; CHECK(isfinite(ref[i]));
        memcpy(&bits,ref+i,sizeof bits);
        hash=(hash^bits)*UINT64_C(1099511628211);
    }
    printf("PASS Reverb blocks 1-32: %llu\n",(unsigned long long)hash);
    return 0;
}
'''


def compile_run(optimized, harness=HARNESS, rate=48000, effect_src=SRC / 'SAB_reverb.c'):
    scratch = os.environ.get('TMPDIR') or str(Path.home() / 'AppData/Local/hermes/cache/scratch')
    Path(scratch).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='sab_reverb_shimmer_', dir=scratch) as d:
        b = Path(d)
        (b / 'sab_intercom.h').write_text(
            '#include "sab_i2c_protocol_types.h"\n#include <string.h>\n#define NUM_OF_MAX_PARAMS 12\n'
            'float conv_raw_to_param_value(uint8_t,float,float);\n'
            'void add_parameter(sab_fx_param_tun*,char*,param_type_ten,uint8_t);\n'
            'float *sdram_malloc_float32_t_array(unsigned);\n')
        (b / 'support.c').write_text(
            '#include "sab_intercom.h"\n#include <stdlib.h>\n'
            'extern float pool[]; extern unsigned pool_at;\n'
            'float conv_raw_to_param_value(uint8_t v,float l,float h){return l+(float)v/255.0f*(h-l);}\n'
            'float *sdram_malloc_float32_t_array(unsigned n){float*p=&pool[pool_at];pool_at+=n;return p;}\n'
            'void add_parameter(sab_fx_param_tun*p,char*n,param_type_ten t,uint8_t v){strcpy(p->name,n);p->type_en=t;p->value_u8=v;}\n')
        (b / 'test.c').write_text(harness, encoding='utf-8')
        sources = [b / 'test.c', b / 'support.c', effect_src]
        exe = b / ('test.exe' if os.name == 'nt' else 'test')
        if os.name == 'nt':
            vswhere = Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')) / 'Microsoft Visual Studio/Installer/vswhere.exe'
            install = subprocess.check_output([str(vswhere), '-latest', '-products', '*', '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64', '-property', 'installationPath'], text=True).strip()
            cmd = f'call "{Path(install)/"VC/Auxiliary/Build/vcvars64.bat"}" >nul && cl /nologo /D_CRT_SECURE_NO_WARNINGS /DSAB_EFFECT_SAMPLE_RATE_HZ={rate}U /W4 /WX /wd4100 /wd4101 /wd4189 /wd4018 /wd4305 /wd4244 /std:c11 /fp:precise {"/O2" if optimized else "/Od"} /I"{b}" /I"{INC}" /I"{ROOT / "Core/Inc"}" '+' '.join(f'"{p}"' for p in sources)+f' /Fe:"{exe}"'
            (b / 'build.cmd').write_text('@echo off\n' + cmd + '\n', encoding='utf-8')
            result = subprocess.run(['cmd.exe', '/d', '/c', str(b / 'build.cmd')], cwd=b, text=True, capture_output=True)
        else:
            cc = shutil.which('cc') or shutil.which('clang')
            result = subprocess.run([cc, '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2' if optimized else '-O0', f'-DSAB_EFFECT_SAMPLE_RATE_HZ={rate}U', '-I', str(b), '-I', str(INC), '-I', str(ROOT / 'Core/Inc'), *map(str, sources), '-lm', '-o', str(exe)], text=True, capture_output=True)
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)
        result = subprocess.run([str(exe)], text=True, capture_output=True)
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)
        return result.stdout.strip()


class ReverbShimmerTests(unittest.TestCase):
    def test_blocks_match_scalar_through_control_changes(self):
        for rate in (48000, 96000):
            with self.subTest(rate=rate):
                self.assertIn('PASS Reverb blocks 1-32', compile_run(True, BLOCK_HARNESS, rate))

    def test_shimmer_feedback_creates_octave_up_component(self):
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                self.assertIn('PASS shimmer adds octave-up', compile_run(optimized))


if __name__ == '__main__':
    unittest.main(verbosity=2)
