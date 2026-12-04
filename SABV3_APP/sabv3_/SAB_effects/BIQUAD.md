# Shared biquad filters

`Inc/SAB_biquad.h` and `Src/SAB_biquad.c` are the single implementation of
second-order filter coefficient design used by the effects. They depend only on
standard C `math.h`, not STM32 HAL or CMSIS, so the design code is also executable
in host-side regression tests.

## Interfaces and signs

- `SAB_biquad_coeffs(out, type, fs, fc, q, gain_db)` designs a low-pass,
  high-pass, constant-peak-gain band-pass, notch, peaking EQ, low shelf, or high
  shelf. Frequencies and sample rate are in Hz; peaking/shelf gain is in dB.
  The other types ignore gain. Valid inputs require positive sample rate and Q,
  a cutoff strictly between zero and Nyquist, and finite values.
- Its five output floats are **CMSIS format**: `b0,b1,b2,-a1,-a2`, normalized
  by `a0`. Use these directly with CMSIS DF1 or DF2T; do not negate them again.
- `SAB_biquad_tst` stores scalar DF2T coefficients with the **standard
  subtract-feedback** convention (`a1,a2`) and two state floats (`z1,z2`).
  `SAB_biquad_set_lpf/hpf/peak/lowshelf/highshelf` adapt the common design to
  this representation; `SAB_biquad_process` processes one sample.
- Setting coefficients leaves state untouched. `SAB_biquad_reset` clears state
  only. Effects retain their existing reset/update timing.
- `SAB_biquad_set_analog(f, fs, b, a)` transforms a stable second-order analog
  prototype into scalar DF2T coefficients, preserving state. Arrays contain
  ascending powers of s: `{constant, linear, quadratic}`. It applies the
  bilinear substitution `s=2*fs*(1-z^-1)/(1+z^-1)` without prewarping. Inputs
  must be finite, fs positive, and the transformed denominator nonzero. TS808's
  coupled tone network uses this API; `tools/test_ts808_runtime.py` verifies
  its analytic response across every TONE byte and the state-preservation rule.
- Scalar shelf setters retain Overdrive's Q of `0.7071`; use the general
  coefficient API for a shelf with a different Q (MarkIIc uses `0.7`).

## Compatibility, not retuning

This refactor preserves existing control ranges, topology, gain staging and
CMSIS processing calls. It deliberately does not optimize control-rate updates
or redesign filters that had unusual existing coefficients:

- `SAB_biquad_coeffs_legacy` preserves the generated LPF/HPF/Bandpass/Custom/
  Envelope filters' old `3.14` angular-frequency arithmetic. New designs should
  use `SAB_biquad_coeffs`, which uses full single-precision pi.
- `SAB_biquad_octave_sub_coeffs` preserves Octave's 3 kHz/Q=3 legacy design,
  including its unusual `b1 = 1 - cos(omega)/(1+alpha)` expression. Correcting
  its missing parentheses would change its audio gain/response and is a
  separate change, not hidden in a refactor.
- `SAB_biquad_octave_hp50` and `SAB_biquad_pitch_lp500` centralize the existing
  fixed coefficient tables verbatim. The pitch table has negative numerator
  values; its name is historical, not a newly verified 500 Hz design.
- Octave's MATLAB-designed subband filter-bank tables remain effect-specific
  data: they are not copies of the RBJ coefficient algorithm. Octave and the
  tuner retarget their 48 kHz reference coefficients with `SAB_biquad_retarget`
  at initialization, preserving the original bytes at 48 kHz. Reverb's one-pole
  damping and other first-order filters are not biquads and remain unchanged.

Do not reintroduce local coefficient calculators in an effect or future code
generator. Although several effect files retain historical generated-file
banners, no matching generation templates are part of this effect directory.
External copies exist under `C:/Projects/Guitar_effects/CodeGen/CodeGeneratorApp`,
`C:/Projects/dipterv2/DIPMUNKA/CodeGeneratorApp`, and
`C:/Projects/dipterv2/Dipmunka_stripped/CodeGeneratorApp`. Their
`customfx_templates/effect_src_template.jinja` and
`gui_blocks/jinja_templates/filters/process/BIQUAD_FILTER_BLOCK_template_process.jinja`
still emit the old local calculator. These separate projects were not modified:
update their templates to include/call this module before regenerating effects.

## Build and tests

CubeIDE discovers `SAB_biquad.c` with the other effect sources. The user-owned
`../makefile.defs` fragment also includes its object in existing generated
command-line builds until CubeIDE regenerates its source/object lists. It
avoids a duplicate object once those lists include the module.

From `SABV3_APP/sabv3_`:

- `py -3.11 -m unittest discover -s tools -p 'test_biquad*.py' -v`
- Build using the installed STM32CubeIDE toolchain and the explicit target
  `make -f makefile all` from `Debug` (never bare `make`).

The numerical tests compile and execute the real shared C code with a host C
compiler. A successful firmware build/test does not establish listening-test
or on-device timing results. Flashing is a separate, explicitly requested step.
