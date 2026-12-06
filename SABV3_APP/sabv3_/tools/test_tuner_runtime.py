"""Real-C pitch and block-state regression for the tuner."""
import os, shutil, subprocess, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
def compile_run(source, optimized, rate):
    scratch = Path(os.environ.get('TMPDIR', str(Path.home()/'AppData/Local/hermes/cache/scratch')))
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='tuner_', dir=scratch) as directory:
        build = Path(directory)
        (build/'sab_intercom.h').write_text('#include "sab_i2c_protocol_types.h"\n#define NUM_OF_MAX_PARAMS 12\n#include <math.h>\n#include <string.h>\nfloat conv_raw_to_param_value(uint8_t,float,float);\nvoid add_parameter(sab_fx_param_tun*, char*, param_type_ten, uint8_t);\n')
        (build/'arm_math.h').write_text(CMSIS_SHIM)
        harness = build/'test.c'
        harness.write_text(source)
        includes = [build, ROOT/'SAB_effects/Inc', ROOT/'Core/Inc']
        sources = [harness, ROOT/'SAB_effects/Src/SAB_pitchdetector.c', ROOT/'SAB_effects/Src/SAB_biquad.c']
        exe = build/('test.exe' if os.name=='nt' else 'test')
        if os.name=='nt':
            vswhere = Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Microsoft Visual Studio/Installer/vswhere.exe'
            vs = subprocess.check_output([str(vswhere), '-latest', '-products', '*', '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64', '-property', 'installationPath'], text=True).strip()
            vcvars = Path(vs)/'VC/Auxiliary/Build/vcvars64.bat'
            flags = '/O2' if optimized else '/Od'
            cmd = f'call "{vcvars}" >nul && cl /nologo /W4 /WX /wd4100 /wd4244 /D_CRT_SECURE_NO_WARNINGS /std:c11 /DSAB_EFFECT_SAMPLE_RATE_HZ={rate}U /fp:precise {flags} ' + ' '.join(f'/I"{p}"' for p in includes) + ' ' + ' '.join(f'"{p}"' for p in sources) + f' /Fe:"{exe}"'
            batch = build/'build.cmd'
            batch.write_text('@echo off\n' + cmd + '\n')
            result = subprocess.run(['cmd.exe','/d','/c',str(batch)], cwd=build, text=True, capture_output=True, timeout=60)
        else:
            cmd = [shutil.which('cc') or 'clang', '-std=c11', f'-DSAB_EFFECT_SAMPLE_RATE_HZ={rate}U', '-Wall', '-Wextra', '-Werror', '-O2' if optimized else '-O0']
            for p in includes:
                cmd += ['-I', str(p)]
            result = subprocess.run(cmd+list(map(str,sources))+['-lm','-o',str(exe)], cwd=build, text=True, capture_output=True, timeout=60)
        if result.returncode:
            raise AssertionError(result.stdout+result.stderr)
        result = subprocess.run([str(exe)], text=True, capture_output=True, timeout=90)
        if result.returncode:
            raise AssertionError(result.stdout+result.stderr)
        return result.stdout

CMSIS_SHIM = r'''
#pragma once
#include <stdint.h>
#include <string.h>
typedef int8_t q7_t;
typedef int32_t q31_t;
typedef struct {const float *c; float *s;} arm_biquad_casd_df1_inst_f32;
static inline void arm_biquad_cascade_df1_init_f32(arm_biquad_casd_df1_inst_f32 *f, unsigned stages, const float *c, float *s){(void)stages; f->c=c;f->s=s;memset(s,0,4*sizeof(float));}
static inline void arm_biquad_cascade_df1_f32(const arm_biquad_casd_df1_inst_f32 *f,const float *in,float *out,unsigned n){
    const float *c=f->c;float *s=f->s;
    for(unsigned i=0;i<n;++i){const float x=in[i];const float y=c[0]*x+c[1]*s[0]+c[2]*s[1]+c[3]*s[2]+c[4]*s[3];s[1]=s[0];s[0]=x;s[3]=s[2];s[2]=y;out[i]=y;}
}
static inline void arm_dot_prod_q7(const q7_t *a,const q7_t *b,unsigned n,q31_t *out){q31_t sum=0;for(unsigned i=0;i<n;++i)sum+=(q31_t)a[i]*b[i];*out=sum;}
'''

HARNESS = r'''
#include "SAB_pitchdetector.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#include <stdio.h>
#include <math.h>
#include <stdlib.h>
#define CHECK(x) do { if(!(x)) { fprintf(stderr,"line %u: %s\n",(unsigned)__LINE__,#x); exit(1); } } while(0)
void add_parameter(sab_fx_param_tun *p,char *s,param_type_ten t,uint8_t v){strcpy(p->name,s);p->type_en=t;p->value_u8=v;}
void SAB_pitchdetector_process_block(void *,const float *,float *,unsigned);
static float measure(double note,unsigned size,unsigned inplace){
    SAB_pitchdetector_tst tuner;
    SAB_pitchdetector_init(&tuner);
    float iobuf[32],out[32];
    for(unsigned base=0;base<SAB_EFFECT_SAMPLE_RATE_HZ/2;){
        unsigned n=SAB_EFFECT_SAMPLE_RATE_HZ/2-base;if(n>size)n=size;
        for(unsigned k=0;k<n;++k){const double a=6.283185307179586*note*(base+k)/SAB_EFFECT_SAMPLE_RATE_HZ;iobuf[k]=(float)(1e8*(sin(a)+0.4*sin(2*a)));}
        float *dest=inplace?iobuf:out;
        SAB_pitchdetector_process_block(&tuner,iobuf,dest,n);
        for(unsigned k=0;k<n;++k)CHECK(dest[k]==0.0f);
        base+=n;
    }
    return tuner.detected_freq_f32;
}
int main(void){
    const double notes[]={0,41.2034,82.4069,110,146.8324,196,246.9417,329.6276,440};
    for(unsigned i=0;i<sizeof(notes)/sizeof(notes[0]);++i){
        const float ref=measure(notes[i],1,0);
        printf("%.3f Hz -> %.3f Hz\n",notes[i],(double)ref);
        CHECK(notes[i]==0 ? ref==0 : fabs(1200*log2(ref/notes[i]))<12);
        for(unsigned n=2;n<=32;++n) CHECK(measure(notes[i],n,n&1U)==ref);
    }
    return 0;
}
'''

if __name__ == '__main__':
    for rate in (48000, 96000):
        print(f'{rate} Hz, 1–32 frames:\n{compile_run(HARNESS, True, rate)}')
