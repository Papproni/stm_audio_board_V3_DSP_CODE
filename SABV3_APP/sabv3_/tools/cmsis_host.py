"""Host declarations for executing the real pinned CMSIS-DSP scalar kernels.

Only platform/type declarations are shimmed. No replacement filtering algorithm.
Target firmware continues to link the project's existing CMSIS binary library.
"""
from pathlib import Path
import hashlib

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT/'tools/fixtures/cmsis_dsp'
HASHES = {
    'arm_biquad_cascade_df2T_f32.c': '3720bfe4cd72f3e398552d4741527858f7baca6ddda8b6465aac75a8c4ef7716',
    'arm_biquad_cascade_df2T_init_f32.c': 'e88b79a137b5e9fb108c74e9f4322a2fc1f6b70156b164d86a97f359ee3e4037',
}
HEADER = '''#ifndef SAB_CMSIS_HOST_FILTERING_H
#define SAB_CMSIS_HOST_FILTERING_H
#include <stdint.h>
#include <string.h>
typedef float float32_t;
typedef struct {
    uint8_t numStages;
    float32_t *pState;
    const float32_t *pCoeffs;
} arm_biquad_cascade_df2T_instance_f32;
void arm_biquad_cascade_df2T_f32(const arm_biquad_cascade_df2T_instance_f32*,const float32_t*,float32_t*,uint32_t);
void arm_biquad_cascade_df2T_init_f32(arm_biquad_cascade_df2T_instance_f32*,uint8_t,const float32_t*,float32_t*);
#endif
'''


def prepare(build):
    """Create host-only type header and return actual Arm kernel sources."""
    directory = Path(build)/'dsp'
    directory.mkdir(exist_ok=True)
    (directory/'filtering_functions.h').write_text(HEADER)
    paths = []
    for name, expected in HASHES.items():
        path = FIXTURES/name
        # Normalize platform line endings, but not any source tokens.
        actual = hashlib.sha256(path.read_text().encode()).hexdigest()
        if actual != expected:
            raise AssertionError('CMSIS fixture changed: '+name)
        paths.append(path)
    return paths
