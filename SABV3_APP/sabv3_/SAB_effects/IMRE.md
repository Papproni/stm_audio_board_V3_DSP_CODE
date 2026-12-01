# ImRe — selectable cabinet filter simulator

ImRe is a **filter-based guitar cabinet approximation**, not a measured IR
convolution engine or WAV IR loader. Every selected cabinet has an impulse
response, but the profiles here are original IIR voicings, not recordings of
particular speakers, microphones, placements or commercial cabinets.

The wire name `ImRe`, RGB (0,200,100), existing IMRE enum value, and parameter
indices/labels remain unchanged. Historical source/type names
`SAB_step_response.c/.h` / `SAB_step_response_tst` remain for compatibility.
The unused legacy commented WAV/FIR data and global FIR state were removed.

## Controls and selection

| Index | Label | Type | Default |
|---|---|---|---|
| 0 | In | POT, 0..2 gain (`2*raw/255`) | 128, near unity |
| 1 | Out | POT, 0..2 gain (`2*raw/255`) | 128, near unity |
| 2 | 4x12 | BTN | ON |
| 3 | 4x10 | BTN | OFF |
| 4 | 4x8 | BTN | OFF |
| 5 | 2x12 | BTN | OFF |
| 6 | 2x10 | BTN | OFF |
| 7 | 1x12 | BTN | OFF |
| 8..11 | NONE | UNUSED | 0 |

Cabinet buttons are **radio selections**: exactly one is selected, never a
parallel mix of the enabled buttons. Enabling one clears the other five.
Clicking the sole selected button OFF keeps it selected. To bypass cabinet
processing, use the effect's normal ON/OFF state, not an empty speaker selection.

The shared incoming parameter-write path in `Core/Src/sab_intercom.c` enforces
this for both CDC and display I2C writes, **including while the effect is OFF**.
The IRQ-safe normalization helper only edits six bytes; it does no allocation,
filter design or other heavy DSP. Other effects are not modified by the hook.
Audio-side selection validation also handles direct parameter-memory edits.

A newly enabled button wins. A bulk preset load with several nonzero speaker
bytes keeps the first enabled configuration in the table; all-off chooses 4x12.
Legacy values such as 69 are accepted as ON and normalized to 1. Bulk restore
applies the selected coefficients immediately to the freshly created instance,
including when OFF, and mirrors the repaired flags into the current RAM preset.
Ordinary live switching slews one filter chain toward the new profile instead
of running/mixing six cabinets.

## Cabinet profiles

All figures below are **voicing choices**, not measured cabinet specifications.
Cabinet layout alone does not identify an actual speaker/mic impulse response.

| Cabinet | Intended character | Input HPF Hz | Bass resonance Hz / dB | HF rolloff Hz |
|---|---|---:|---|---:|
| 4x12 | Full, pronounced low resonance, scooped middle | 70 | 115 / +3.8 | 5200 |
| 4x10 | Tighter low end, brighter upper middle | 85 | 135 / +3.0 | 6000 |
| 4x8 | Leaner lows, forward bright middle | 110 | 180 / +2.2 | 7000 |
| 2x12 | Warm, low-mid shaping, rounded treble | 65 | 100 / +3.2 | 5000 |
| 2x10 | Balanced, mildly forward upper middle | 80 | 125 / +2.5 | 6200 |
| 1x12 | Round low resonance, darker top | 55 | 90 / +4.0 | 4700 |

Each configuration uses eight shared-library biquads:

1. Second-order highpass, Q=0.7071.
2. Low resonance peak, Q=1.
3. Low-mid/body shaping, Q=0.8.
4. Middle shaping, Q=0.85.
5. Upper-mid shaping, Q=1.
6. Cone-breakup-style attenuation peak, Q=3 (not an infinitely deep notch).
7–8. Fourth-order Butterworth lowpass as two sections, Q=0.5411961/1.3065630.

The source `profiles[]` lists all band frequencies and gains. All designs use
`SAB_biquad_coeffs`; there is no local coefficient designer. Six coefficient
sets are prepared at init. Switching interpolates coefficients over approximately
10 ms, preserves state, and retains just one active signal chain. Denominator
interpolation remains in the stability triangle; stress tests check that rule.
In/Out gains also slew. Processing is linear below the final output safety clamp;
there is no distortion/speaker saturation stage pretending to be an IR.

## Compatibility and resources

- Existing preset names, labels, parameter order and raw In/Out mapping remain
  valid. Saved In/Out values are not replaced with defaults. Existing ImRe sound
  changes intentionally because the old selection/filter implementation was
  incomplete. Constructor defaults are now sensible rather than all six BTN
  values being 69.
- Repairing cabinet flags occurs in RAM; no preset sector is erased/written by
  this feature. Save a repaired preset explicitly to persist its normalized flags.
  Binary backup loading uses the deterministic bulk rule; a sequence of separate
  parameter writes uses ordinary last-enabled-wins behavior.
- The common effect prefix now has the correct process callback signature.
  Manager allocation is NULL-guarded and size telemetry uses the actual struct.
- **1316 bytes per ARM instance**, measured with the project compiler; MSVC host
  ABI size is 1400. No SDRAM pool or secondary allocations, mutable global
  filter state, or sample-rate coefficient design. There is no block/convolution
  latency, though IIR filters have frequency-dependent phase/group delay.
- Input/output are signed-int32-scale floats at 48 kHz. Non-finite inputs become
  zero; extreme input is bounded and output has the standard +/-0.99 full-scale
  guard. Input/Out boosts can still overload it: keep sensible gain staging.

## Verified

```
py -3.11 tools/test_imre_runtime.py
py -3.11 tools/test_effect_catalog_colors.py
py -3.11 -m unittest discover -s tools -p 'test_*.py' -v
```

Real C tests pass at MSVC /Od and /O2 with /W4 /WX:

- All 64 possible cabinet masks normalize to exactly one selection; legacy
  nonzero bytes and attempts to deselect the active cabinet are handled.
- The actual common incoming parameter-write function is compiled/exercised
  through a host intercom fixture on all 12 OFF slots. This checks the seam used
  by USB and I2C, not live USB/I2C electrical transport. Unrelated effects remain
  unchanged. Preset-loader hookup has a source-contract check.
- All six audio responses are distinct and exhibit bass/treble rolloff. Measured
  sine responses at 20,80,120,400,1000,3000,8000,16000 Hz agree with their designed
  transfer functions within 0.024395% in the test run.
- All six impulses have finite decaying tails and correct small-signal linearity.
  Output mute, independent instances and 300000 rapidly switching/gain-changing
  samples (including non-finite/extreme inputs) pass.
- The project ARM build links ELF/BIN successfully, exports the selection and
  restore helpers, and passes effect-prefix ABI assertions. The ImRe object has
  1676 bytes text, zero static data/BSS in this build.

The already-known unrelated harmonizer extensive pitch-output regression still
fails in both host optimization modes. No flash, live guitar listening, display
UI audition, or on-board CPU timing was performed for this change.
