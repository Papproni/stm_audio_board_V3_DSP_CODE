# Native-test fixtures

## `cmsis_dsp/`

Unmodified Arm CMSIS-DSP processing and initialization sources retrieved from
CMSIS_5 tag **5.9.0**, matching the API of the project's installed V1.10.0 headers:

- https://github.com/ARM-software/CMSIS_5/tree/5.9.0/CMSIS/DSP/Source/FilteringFunctions
- `arm_biquad_cascade_df2T_f32.c`
- `arm_biquad_cascade_df2T_init_f32.c`

The files retain their original Arm copyright/SPDX notices and Apache-2.0 license
(`LICENSE.txt`). Their individual revision comments read V1.9.0; this is the
function-file revision, not a claim that the package tag or installed headers
are V1.9.0. `tools/cmsis_host.py` checks normalized source SHA-256 values and
provides only the platform/type declarations required for host compilation.
There is **no substitute filtering implementation**. The native regression
harness compiles Arm's real scalar C kernels, including loop-unroll branches.
Target firmware uses the already-linked `libarm_cortexM7lfdp_math.a`, not these
host fixtures. Native tests do not execute the target library's ARM binary or
measure STM32 cycles.

## `jcm800_scalar/`

Frozen original JCM800 C wrapper and header from before the CMSIS block-filter
conversion. The source has the original sample-major scalar up/down cascades;
the current generator's unchanged physical tube/filter tables are shared via
the source include path. No complete duplicate of the generated tables is needed.
These fixtures are native-test inputs only, not CubeIDE effect sources.

Normalized LF source hashes at capture:

- C: `9aca14c22bd6fea583deaf2ef6dcc3c27534ea563c05b1ca7756e5eafcf53463`
- header: `77de28bf15be5a7fdc5191183ae81d46f4b997ead6639e2fdf091de198cc2b0b`

`test_jcm800_cmsis.py` compares complete old/new wrappers under both optimization
modes at 8x and 16x. CMSIS uses a different floating-point summation order in the
DF2T state update. A separate controlled test changes **only** the scalar AA
filter summation order to CMSIS's order; that must match the CMSIS wrapper
sample-for-sample. It does not alter the checked-in original fixture.
