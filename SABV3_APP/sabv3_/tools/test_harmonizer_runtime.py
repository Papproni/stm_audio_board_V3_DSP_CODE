"""Real C harmonizer regressions. Run: py -3.11 tools/test_harmonizer_runtime.py.
Builds MSVC /Od and /O2 (/W4 /WX), or POSIX cc, outside the source tree.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
INC = ROOT / 'SAB_effects/Inc'
SRC = ROOT / 'SAB_effects/Src'


def compile_and_run(source, optimized=False):
    scratch = (os.environ.get('BH_AGENT_WORKSPACE') or
               str(Path.home() / 'AppData/Local/hermes/cache/scratch')) if os.name == 'nt' else os.environ.get('TMPDIR')
    if scratch:
        Path(scratch).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='sab_harmonizer_', dir=scratch) as directory:
        build = Path(directory)
        harness = build / 'test.c'
        harness.write_text(source, encoding='utf-8')
        sources = [harness, SRC / 'SAB_harmonizer_dsp.c', SRC / 'SAB_biquad.c']
        executable = build / ('test.exe' if os.name == 'nt' else 'test')
        if os.name == 'nt':
            vswhere = Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')) / 'Microsoft Visual Studio/Installer/vswhere.exe'
            installation = subprocess.check_output([str(vswhere), '-latest', '-products', '*', '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64', '-property', 'installationPath'], text=True).strip()
            vcvars = Path(installation) / 'VC/Auxiliary/Build/vcvars64.bat'
            command = f'call "{vcvars}" >nul && cl /nologo /W4 /WX /std:c11 /fp:precise {"/O2" if optimized else "/Od"} /I"{INC}" ' + ' '.join(f'"{p}"' for p in sources) + f' /Fe:"{executable}"'
            batch = build / 'build.cmd'
            batch.write_text('@echo off\n' + command + '\n', encoding='utf-8')
            result = subprocess.run(['cmd.exe', '/d', '/c', str(batch)], cwd=build, text=True, capture_output=True)
        else:
            compiler = shutil.which('cc') or shutil.which('clang')
            if not compiler:
                raise RuntimeError('Host C compiler required')
            result = subprocess.run([compiler, '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2' if optimized else '-O0', '-I', str(INC), *map(str, sources), '-lm', '-o', str(executable)], cwd=build, text=True, capture_output=True)
        if result.returncode:
            raise AssertionError('Compilation failed:\n' + result.stdout + result.stderr)
        result = subprocess.run([str(executable)], text=True, capture_output=True)
        if result.returncode:
            raise AssertionError('C regression failed:\n' + result.stdout + result.stderr)
        return result.stdout.strip()


PRELUDE = r'''
#include "SAB_harmonizer_dsp.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define PI 3.14159265358979323846
static unsigned checks;
static void check_impl(int condition, unsigned line, const char *expression) {
    ++checks;
    if (!condition) { fprintf(stderr,"FAIL line %u: %s\n",line,expression); exit(1); }
}
#define CHECK(c) check_impl(!!(c),__LINE__,#c)
'''

SCALE = PRELUDE + r'''
/* Independent ordered MIDI scale enumeration; nearest tie chooses lower note.
   Difference is relative to snapped degree, NOT the chromatic input. */
static int reference(int midi, unsigned tonic, unsigned minor, int interval) {
    const int major[7]={0,2,4,5,7,9,11}, natural_minor[7]={0,2,3,5,7,8,10};
    int notes[210], n=0, octave, d, best=0, steps;
    for(octave=-10;octave<20;octave++) for(d=0;d<7;d++)
        notes[n++]=12*octave+(int)tonic+(minor?natural_minor[d]:major[d]);
    for(d=1;d<n;d++) if(abs(notes[d]-midi)<abs(notes[best]-midi)) best=d;
    steps=interval>0?interval-1:interval+1;
    return notes[best+steps]-notes[best];
}
int main(void) {
    const int intervals[]={-6,-4,-3,3,4,5,6,7,8};
    unsigned tonic,minor,i; int midi;
    for(tonic=0;tonic<12;tonic++) for(minor=0;minor<2;minor++)
    for(midi=24;midi<=100;midi++) for(i=0;i<9;i++)
        CHECK(SAB_harmonizer_interval_semitones(midi,tonic,minor,intervals[i])==reference(midi,tonic,minor,intervals[i]));
    printf("PASS scale: %u checks\n",checks);
    return 0;
}
'''


AUDIO = PRELUDE + r'''
static SAB_harmonizer_dsp_tst s;
static float output[48000];
static double energy_at(double frequency) {
    double re=0,im=0; unsigned i;
    for(i=0;i<24000;i++) {
        double w=0.5-0.5*cos(2*PI*i/23999.0);
        re+=output[i]*w*cos(2*PI*frequency*i/48000);
        im+=output[i]*w*sin(2*PI*frequency*i/48000);
    }
    return re*re+im*im;
}
int main(void) {
    unsigned i; double best=0,peak=0,f;
    CHECK(sizeof(s)<=12288);
    SAB_harmonizer_dsp_init(&s);
    SAB_harmonizer_dsp_configure(&s,0,0,0,3,1,1);
    for(i=0;i<72000;i++) {
        float x=(float)(0.5*sin(2*PI*220*i/48000));
        float y=SAB_harmonizer_dsp_process(&s,x);
        CHECK(isfinite(y));
        CHECK(s.analysis_ops_last<=8);
        if(i>=48000) output[i-48000]=y;
    }
    CHECK(s.voiced);
    CHECK(s.midi_note==57);
    CHECK(fabs(s.frequency_hz-220)<2);
    CHECK(fabs(s.ratios[0]-pow(2,3.0/12))<0.00001);
    for(f=230;f<300;f+=0.25) {
        double e=energy_at(f);
        if(e>best) { best=e;peak=f; }
    }
    printf("A220 detected %.4f Hz shifted peak %.2f Hz want %.2f Hz size %u\n",s.frequency_hz,peak,220*pow(2,3.0/12),(unsigned)sizeof(s));
    CHECK(fabs(peak-220*pow(2,3.0/12))<2);
    CHECK(best>10000);
    printf("PASS audio: %u checks\n",checks);
    return 0;
}
'''


class HarmonizerRuntimeTests(unittest.TestCase):
    def test_extensive_regressions(self):
        harness = (ROOT / 'tools/harmonizer_regressions.c').read_text(encoding='utf-8')
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(('optimized: ' if optimized else 'unoptimized: ') +
                      compile_and_run(harness, optimized))

    def test_real_tone_shift(self):
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(compile_and_run(AUDIO, optimized))

    def test_scale_intervals(self):
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(compile_and_run(SCALE, optimized))


if __name__ == '__main__':
    unittest.main(verbosity=2)
