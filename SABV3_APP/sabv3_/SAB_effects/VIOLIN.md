# Violin-like guitar swell with body coloration

`Violin` combines pick-onset detection, a retriggerable swell, bounded sustain support, a low-pass tone control, subtle bow-motion amplitude modulation, and a short FIR body response. A pick resets the swell gain, rapidly suppressing that attack; gain then rises over `ATCK`. The body response adds measured violin-body coloration. This still is not a physical bow model, violin synthesizer, or pitch shifter, and cannot generate the changing harmonics and bow friction of a real violin. It is intended as a more violin-like guitar effect, not a claim of acoustic equivalence.

The FIR coefficients in `Src/SAB_violin_ir.inc` come from pe_mace's **Violin1IR.wav**, a 359 ms stereo violin-body impulse response recorded in a living room and marked **Creative Commons 0** on Freesound. The original download requires a Freesound login, so the public low-quality MP3 preview was decoded, resampled to 48 kHz, and averaged to mono. The first 128 taps are retained and normalized to unity magnitude at 1 kHz; this excerpt contains about 86% of the preview's measured energy. The 128-tap filter has no block buffering or added frame latency. Its room/body coloration is approximate, and preview compression plus truncation affect fidelity. Source/license: https://freesound.org/people/pe_mace/sounds/693495/.

## Controls

| Wire name | Behavior | Default |
|---|---|---:|
| `ATCK` | Swell time, 8–800 ms with a slow-end-weighted taper | 160 |
| `SUST` | Automatic level support, note hold, and release; leveler makeup is capped at 4× | 192 |
| `BOW` | Smooth ~4.2 Hz amplitude motion, 0–15% depth | 48 |
| `TONE` | One-pole low-pass from about 1.2 kHz to 11 kHz | 190 |
| `VOL` | Output level, 0–2× | 128 |
| `BODY` | Blend of dry signal with the violin-body IR, 0–75% wet | 160 |
| `THRS` | Pick sensitivity threshold, 0.00025–0.08 normalized input amplitude; higher is less sensitive | 96 |

The detector compares a fast envelope with a slower background level, requires both the absolute `THRS` level and a rapid rise, then applies a 25 ms lockout and re-arms after the envelopes settle. `ATCK` controls the rise after each detected pick (8–800 ms); the background tracking times and relative-rise ratio are fixed. Slots 7–11 are `UNUSED`; the 12-parameter wire layout and first five control indices are unchanged. Slots 5 and 6 were previously unused, so an older saved Violin preset may restore `BODY=0` and `THRS=0`; raise BODY for IR coloration and raise THRS if noise causes false picks. `BODY=0` bypasses FIR convolution work; the filter still tracks input so enabling it does not need a history reset. At full BODY, the bounded kernel performs 128 multiply-accumulates per sample (6.144 million per second at 48 kHz for each active instance); target CPU load has not been measured. The processor accepts int32-scale float samples and clamps output to the int32-safe range. Bow-motion rate remains fixed.

The real-C tests check threshold discrimination, pick retrigger/attack suppression, attack-time response, sustain-energy change, tone response, bow-motion depth, IR-driven spectral change, silence, control layout, and int32/non-finite robustness at optimized and unoptimized host settings. These tests establish signal behavior, not whether the resulting tone is convincing; hardware listening and target CPU profiling remain necessary.
