"""Real-C regression for the shared 2x waveshaper anti-alias stage."""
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
#include "SAB_biquad.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); return 1; } } while (0)

typedef struct { float drive; } ShapeConfig;
static float soft_clip(float x, const void *context)
{
    const ShapeConfig *config = (const ShapeConfig *)context;
    return tanhf(config->drive * x);
}

static double alias_ratio(int use_oversampling)
{
    SAB_aa_stage_t stage;
    ShapeConfig config = {8.0f};
    if (use_oversampling) SAB_aa_stage_init(&stage, 48000.0f, 18000.0f);
    double fundamental_re = 0.0, fundamental_im = 0.0;
    double alias_re = 0.0, alias_im = 0.0;
    for (int n = 0; n < 72000; ++n) {
        const double phase = 6.283185307179586 * 9000.0 * n / 48000.0;
        const float input = (float)(0.9 * sin(phase));
        const float output = use_oversampling ?
            SAB_aa_stage_process(&stage, input, soft_clip, &config) : soft_clip(input, &config);
        if (n >= 24000) {
            fundamental_re += output * cos(phase);
            fundamental_im += output * sin(phase);
            alias_re += output * cos(6.283185307179586 * 21000.0 * n / 48000.0);
            alias_im += output * sin(6.283185307179586 * 21000.0 * n / 48000.0);
        }
    }
    return sqrt((alias_re*alias_re + alias_im*alias_im) /
                (fundamental_re*fundamental_re + fundamental_im*fundamental_im));
}

int main(void)
{
    const double base_rate_alias = alias_ratio(0);
    const double filtered_alias = alias_ratio(1);
    printf("9kHz third-harmonic alias ratio: base %.6f, 2x-filtered %.6f\n",
           base_rate_alias, filtered_alias);
    CHECK(isfinite(filtered_alias));
    CHECK(filtered_alias < base_rate_alias * 0.35);
    return 0;
}
'''


def compile_run(optimized):
    SCRATCH.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='waveshaper_alias_', dir=SCRATCH) as directory:
        build = Path(directory)
        harness = build / 'test.c'
        harness.write_text(HARNESS)
        includes = [ROOT / 'SAB_effects/Inc']
        sources = [harness, ROOT / 'SAB_effects/Src/SAB_biquad.c']
        exe = build / ('test.exe' if os.name == 'nt' else 'test')
        if os.name == 'nt':
            vswhere = Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')) / 'Microsoft Visual Studio/Installer/vswhere.exe'
            vs = subprocess.check_output([str(vswhere), '-latest', '-products', '*', '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64', '-property', 'installationPath'], text=True).strip()
            vcvars = Path(vs) / 'VC/Auxiliary/Build/vcvars64.bat'
            flags = '/O2' if optimized else '/Od'
            command = f'call "{vcvars}" >nul && cl /nologo /W4 /WX /D_CRT_SECURE_NO_WARNINGS /std:c11 /fp:precise {flags} '
            command += ' '.join(f'/I"{path}"' for path in includes) + ' '
            command += ' '.join(f'"{path}"' for path in sources) + f' /Fe:"{exe}"'
            batch = build / 'build.cmd'
            batch.write_text('@echo off\n' + command + '\n')
            result = subprocess.run(['cmd.exe', '/d', '/c', str(batch)], cwd=build, text=True, capture_output=True, timeout=90)
        else:
            command = [shutil.which('cc') or 'clang', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2' if optimized else '-O0']
            for path in includes:
                command += ['-I', str(path)]
            result = subprocess.run(command + list(map(str, sources)) + ['-lm', '-o', str(exe)], cwd=build, text=True, capture_output=True, timeout=90)
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)
        result = subprocess.run([str(exe)], text=True, capture_output=True, timeout=90)
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)
        return result.stdout


class WaveshaperAliasTests(unittest.TestCase):
    def test_oversampling_filter_reduces_folded_third_harmonic(self):
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                output = compile_run(optimized)
                self.assertIn('2x-filtered', output)
