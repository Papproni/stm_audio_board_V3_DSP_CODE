"""Real-C spectral and block-state regression for Pitch Shift."""
import os, shutil, subprocess, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
def compile_run(source, optimized, rate):
    scratch = Path(os.environ.get('TMPDIR', str(Path.home()/'AppData/Local/hermes/cache/scratch')))
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='pitchshift_', dir=scratch) as directory:
        build = Path(directory)
        (build/'sab_intercom.h').write_text('#include "sab_i2c_protocol_types.h"\n#define NUM_OF_MAX_PARAMS 12\n#include <math.h>\n#include <string.h>\nfloat conv_raw_to_param_value(uint8_t,float,float);\nvoid add_parameter(sab_fx_param_tun*, char*, param_type_ten, uint8_t);\n')
        harness = build/'test.c'
        harness.write_text(source)
        includes = [build, ROOT/'SAB_effects/Inc', ROOT/'Core/Inc']
        sources = [harness, ROOT/'SAB_effects/Src/SAB_pitchshift.c', ROOT/'SAB_effects/Src/SAB_biquad.c']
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

HARNESS = r'''
#include "SAB_pitchshift.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
void add_parameter(sab_fx_param_tun *p,char *s,param_type_ten t,uint8_t v){strcpy(p->name,s);p->type_en=t;p->value_u8=v;}
float conv_raw_to_param_value(uint8_t v,float lo,float hi){return lo+((float)v/255.0f)*(hi-lo);}
void SAB_pitchshift_process_block(void *,const float *,float *,unsigned);
#define N 65536U
static SAB_pitchshift_tst fx;
static float in[N], out[N], ref[N];
static void run(unsigned shift, double f, unsigned n, int inplace, int reset){
 if(reset)memset(&fx,0,sizeof fx);
 SAB_pitchshift_init(&fx); fx.intercom_parameters_aun[0].value_u8=85;fx.intercom_parameters_aun[1].value_u8=255;fx.intercom_parameters_aun[2].value_u8=(uint8_t)shift;
 for(unsigned i=0;i<N;++i)in[i]=(float)sin(6.283185307179586*f*i);
 for(unsigned i=0;i<N;){unsigned k=N-i<n?N-i:n;if(inplace){memcpy(out+i,in+i,k*sizeof(float));SAB_pitchshift_process_block(&fx,out+i,out+i,k);}else SAB_pitchshift_process_block(&fx,in+i,out+i,k);i+=k;}
}
static double rms(void){double z=0;for(unsigned i=N/2;i<N;++i)z+=(double)out[i]*out[i];return sqrt(z/(N/2));}
static double band(double f){double re=0,im=0;for(unsigned i=N/2;i<N;++i){double a=6.283185307179586*f*i; re+=cos(a)*out[i];im+=sin(a)*out[i];}return 4.0*hypot(re,im)/N;}
int main(void){
 run(250,.40,32,0,1);printf("alias %.9g\n",rms());
 run(250,.01,32,0,1);printf("octave-up %.9g\n",band(.02));
 run(0,.01,32,0,1);printf("octave-down %.9g\n",band(.005));
 run(123,.01,32,0,1);printf("unity %.9g\n",fabs((double)out[N-1]-in[N-1]));
 run(187,.093,1,0,1);memcpy(ref,out,sizeof ref);
 for(unsigned n=1;n<=32;++n){run(187,.093,n,n&1,0);if(memcmp(out,ref,sizeof ref)){fprintf(stderr,"block mismatch: %u\n",n);return 1;}}
 return 0;
}
'''

if __name__ == '__main__':
    for rate in (48000, 96000):
        output = compile_run(HARNESS, True, rate)
        values = {key: float(value) for key, value in map(str.split, output.splitlines())}
        assert values['alias'] < 0.006, output
        assert values['octave-up'] > 0.95 and values['octave-down'] > 0.95, output
        assert values['unity'] == 0, output
        print(f'{rate} Hz, 1–32 frames (including in-place):\n{output.strip()}')
