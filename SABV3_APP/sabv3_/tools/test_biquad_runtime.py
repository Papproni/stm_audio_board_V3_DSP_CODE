"""Compile and execute the real shared C biquad (no CMSIS/STM32 dependency).

Run directly with Python; MSVC is discovered via vswhere/vcvars64 on Windows.
Build products are temporary, outside the source tree. GCC/Clang work on POSIX.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

HARNESS = r'''
#include "SAB_biquad.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

static unsigned checks;
static void near_value(float got, double want, double tolerance) {
    ++checks;
    if (!isfinite(got) || fabs(got - want) > tolerance) {
        fprintf(stderr, "check %u: got %.12g expected %.12g tolerance %.3g\n",
                checks, got, want, tolerance);
        exit(1);
    }
}
/* Independent double-precision RBJ reference, returned in CMSIS order. */
static void reference(double out[5], int type, double fs, double fc,
                      double q, double gain) {
    double w = 2.0 * acos(-1.0) * fc / fs;
    double c = cos(w), a = sin(w)/(2.0*q), A = pow(10.0,gain/40.0);
    double b0=0,b1=0,b2=0,a0=1+a,a1=-2*c,a2=1-a;
    switch(type) {
    case SAB_BIQUAD_LPF: b0=b2=(1-c)/2; b1=1-c; break;
    case SAB_BIQUAD_HPF: b0=b2=(1+c)/2; b1=-(1+c); break;
    case SAB_BIQUAD_BANDPASS: b0=a; b2=-a; break;
    case SAB_BIQUAD_NOTCH: b0=b2=1; b1=-2*c; break;
    case SAB_BIQUAD_PEAK:
        b0=1+a*A; b1=-2*c; b2=1-a*A;
        a0=1+a/A; a2=1-a/A; break;
    case SAB_BIQUAD_LOWSHELF: {
        double t=2*sqrt(A)*a;
        b0=A*((A+1)-(A-1)*c+t); b1=2*A*((A-1)-(A+1)*c);
        b2=A*((A+1)-(A-1)*c-t);
        a0=(A+1)+(A-1)*c+t; a1=-2*((A-1)+(A+1)*c);
        a2=(A+1)+(A-1)*c-t; break;
    }
    case SAB_BIQUAD_HIGHSHELF: {
        double t=2*sqrt(A)*a;
        b0=A*((A+1)+(A-1)*c+t); b1=-2*A*((A-1)+(A+1)*c);
        b2=A*((A+1)+(A-1)*c-t);
        a0=(A+1)-(A-1)*c+t; a1=2*((A-1)-(A+1)*c);
        a2=(A+1)-(A-1)*c-t; break;
    }
    }
    out[0]=b0/a0; out[1]=b1/a0; out[2]=b2/a0;
    out[3]=-a1/a0; out[4]=-a2/a0;
}
static void scalar_regressions(void) {
    const int types[]={SAB_BIQUAD_LPF,SAB_BIQUAD_HPF,SAB_BIQUAD_PEAK,
                       SAB_BIQUAD_LOWSHELF,SAB_BIQUAD_HIGHSHELF};
    const float gains[]={-12,0,12};
    unsigned t,g,i;
    near_value((float)sizeof(SAB_biquad_tst),7*sizeof(float),0);
    for(t=0;t<5;t++) for(g=0;g<3;g++) {
        SAB_biquad_tst filter={0,0,0,0,0,0.125f,-0.25f};
        float coeffs[5], saved[5], d1=0,d2=0;
        double x1=0,x2=0,y1=0,y2=0;
        float q=t>=3 ? 0.7071f : 1.3f;
        switch(types[t]) {
        case SAB_BIQUAD_LPF: SAB_biquad_set_lpf(&filter,48000,1700,q); break;
        case SAB_BIQUAD_HPF: SAB_biquad_set_hpf(&filter,48000,1700,q); break;
        case SAB_BIQUAD_PEAK: SAB_biquad_set_peak(&filter,48000,1700,q,gains[g]); break;
        case SAB_BIQUAD_LOWSHELF: SAB_biquad_set_lowshelf(&filter,48000,1700,gains[g]); break;
        case SAB_BIQUAD_HIGHSHELF: SAB_biquad_set_highshelf(&filter,48000,1700,gains[g]); break;
        }
        near_value(filter.z1,0.125,0); near_value(filter.z2,-0.25,0);
        SAB_biquad_coeffs(coeffs,(SAB_biquad_type_ten)types[t],48000,1700,q,t<2?0:gains[g]);
        saved[0]=filter.b0; saved[1]=filter.b1; saved[2]=filter.b2;
        saved[3]=filter.a1; saved[4]=filter.a2;
        for(i=0;i<5;i++) near_value(saved[i],i<3?coeffs[i]:-coeffs[i],0);
        SAB_biquad_reset(&filter);
        near_value(filter.z1,0,0); near_value(filter.z2,0,0);
        near_value(filter.b0,saved[0],0); near_value(filter.b1,saved[1],0);
        near_value(filter.b2,saved[2],0); near_value(filter.a1,saved[3],0);
        near_value(filter.a2,saved[4],0);
        for(i=0;i<512;i++) {
            float x=i==0?1.0f:0.0f;
            float cmsis=coeffs[0]*x+d1;
            double reference_y=coeffs[0]*x+coeffs[1]*x1+coeffs[2]*x2+coeffs[3]*y1+coeffs[4]*y2;
            float got=SAB_biquad_process(&filter,x);
            d1=coeffs[1]*x+coeffs[3]*cmsis+d2;
            d2=coeffs[2]*x+coeffs[4]*cmsis;
            near_value(got,cmsis,0);
            near_value(got,reference_y,2e-5);
            near_value(filter.z1,d1,0); near_value(filter.z2,d2,0);
            x2=x1; x1=x; y2=y1; y1=reference_y;
        }
        SAB_biquad_reset(&filter);
        near_value(SAB_biquad_process(&filter,0),0,0);
    }
}
int main(void) {
    const float rates[]={44100,48000,96000};
    const float frequencies[]={50,1000,9000,18000};
    const float qualities[]={0.5f,0.7071f,3.0f};
    const float gains[]={-18,-6,0,6,18};
    unsigned r,f,q,g,i; int t;
    for(t=0;t<=SAB_BIQUAD_HIGHSHELF;t++)
    for(r=0;r<3;r++) for(f=0;f<4;f++) for(q=0;q<3;q++) for(g=0;g<5;g++) {
        float got[5]; double want[5];
        SAB_biquad_coeffs(got,(SAB_biquad_type_ten)t,rates[r],frequencies[f],qualities[q],gains[g]);
        reference(want,t,rates[r],frequencies[f],qualities[q],gains[g]);
        for(i=0;i<5;i++) near_value(got[i],want[i],3e-6*(1+fabs(want[i])));
    }
    /* Legacy generated filters must retain every single-precision bit. */
    for(t=0;t<=SAB_BIQUAD_NOTCH;t++)
    for(r=0;r<3;r++) for(f=0;f<4;f++) for(q=0;q<3;q++) {
        float w=(float)(2.0f*3.14*frequencies[f]/rates[r]);
        float a=sinf(w)/(2.0f*qualities[q]), c=cosf(w), d=1.0f+a;
        float want[5], got[5], modern[5];
        if(t==SAB_BIQUAD_LPF) {
            want[0]=want[2]=(1.0f-c)/2.0f; want[1]=1.0f-c;
        } else if(t==SAB_BIQUAD_HPF) {
            want[0]=want[2]=(1.0f+c)/2.0f; want[1]=-(1.0f+c);
        } else if(t==SAB_BIQUAD_BANDPASS) {
            want[0]=a; want[1]=0; want[2]=-a;
        } else { want[0]=want[2]=1; want[1]=-2.0f*c; }
        want[3]=-2.0f*c; want[4]=1.0f-a;
        for(i=0;i<5;i++) want[i]/=d;
        want[3]=-want[3]; want[4]=-want[4];
        SAB_biquad_coeffs_legacy(got,(SAB_biquad_type_ten)t,rates[r],frequencies[f],qualities[q]);
        for(i=0;i<5;i++) near_value(got[i],want[i],0);
        SAB_biquad_coeffs(modern,(SAB_biquad_type_ten)t,rates[r],frequencies[f],qualities[q],0);
        if(got[3]==modern[3]) { fprintf(stderr,"Legacy pi unexpectedly modernized\n"); return 1; }
        ++checks;
    }
    {
        float got[5], want[5];
        float w=(float)(2.0f*3.14*3000.0f/48000);
        float a=sinf(w)/(2.0f*3.0f), c=cosf(w);
        want[0]=(float)((1.0f-c)/2.0f/(1.0+a));
        want[1]=(float)(1.0f-c/(1.0+a)); /* Intentional historical precedence bug. */
        want[2]=want[0];
        want[3]=-(float)(-2.0f*c/(1.0+a));
        want[4]=-(float)((1.0f-a)/(1.0+a));
        SAB_biquad_octave_sub_coeffs(got);
        for(i=0;i<5;i++) near_value(got[i],want[i],0);
        {
            const float hp[]={0.99538200f,-1.99076399f,0.99538200f,1.99074267f,-0.99078531f};
            const float lp[]={-0.0010257f,-0.0020514f,-0.0010257f,1.9021130f,-0.9070295f};
            for(i=0;i<5;i++) {
                near_value(SAB_biquad_octave_hp50[i],hp[i],0);
                near_value(SAB_biquad_pitch_lp500[i],lp[i],0);
            }
        }
    }
    scalar_regressions();
    printf("PASS: %u compiled C numerical checks\n",checks);
    return 0;
}
'''


def compile_and_run(source, optimized=False):
    scratch = (os.environ.get('BH_AGENT_WORKSPACE') or
               str(Path.home() / 'AppData/Local/hermes/cache/scratch')) if os.name == 'nt' else None
    if scratch:
        Path(scratch).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='sab_biquad_', dir=scratch) as build:
        build = Path(build)
        harness = build / 'biquad_test.c'
        harness.write_text(source, encoding='utf-8')
        implementation = ROOT / 'SAB_effects/Src/SAB_biquad.c'
        include = ROOT / 'SAB_effects/Inc'
        executable = build / ('biquad_test.exe' if os.name == 'nt' else 'biquad_test')
        if os.name == 'nt':
            vswhere = Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')) / 'Microsoft Visual Studio/Installer/vswhere.exe'
            installation = subprocess.check_output([str(vswhere), '-latest', '-products', '*', '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64', '-property', 'installationPath'], text=True).strip()
            vcvars = Path(installation) / 'VC/Auxiliary/Build/vcvars64.bat'
            optimization = '/O2' if optimized else '/Od'
            command = f'call "{vcvars}" >nul && cl /nologo /W4 /WX /std:c11 /fp:precise {optimization} /I"{include}" "{harness}" "{implementation}" /Fe:"{executable}"'
            batch = build / 'build.cmd'
            batch.write_text('@echo off\n' + command + '\n', encoding='utf-8')
            result = subprocess.run(['cmd.exe', '/d', '/c', str(batch)], cwd=build, text=True, capture_output=True)
        else:
            compiler = shutil.which('cc') or shutil.which('clang')
            if not compiler:
                raise RuntimeError('A host C compiler is required')
            optimization = '-O2' if optimized else '-O0'
            result = subprocess.run([compiler, '-std=c11', '-Wall', '-Wextra', '-Werror', optimization, '-I', str(include), str(harness), str(implementation), '-lm', '-o', str(executable)], cwd=build, text=True, capture_output=True)
        if result.returncode:
            raise AssertionError('Host C compilation failed:\n' + result.stdout + result.stderr)
        result = subprocess.run([str(executable)], text=True, capture_output=True)
        if result.returncode:
            raise AssertionError('Host C regression failed:\n' + result.stdout + result.stderr)
        return result.stdout.strip()


class BiquadRuntimeTests(unittest.TestCase):
    def test_compiled_numerical_regressions(self):
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(('optimized: ' if optimized else 'unoptimized: ') +
                      compile_and_run(HARNESS, optimized=optimized))


if __name__ == '__main__':
    unittest.main(verbosity=2)
