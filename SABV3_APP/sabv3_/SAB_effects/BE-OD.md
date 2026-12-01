# BE-OD circuit-informed distortion

`BE-OD` is a four-stage, high-gain distortion approximation inspired by the Friedman BE-OD / PedalPCB Thermionic Distortion circuit discussed in the [Prentiss Effects article](https://prentisseffects.blogspot.com/2018/01/thermionic-distortion-friedman-be-od.html). It is a DSP interpretation of the described topology, not a component-exact circuit simulation, an original-pedal capture, or a verified tone match.

## Modeled signal path

- The input is given a modest first-stage boost, then `TGHT`, a variable high-pass filter spanning the article's approximate 152 Hz to 3.39 kHz range. A roughly 16 kHz low-pass follows `TGHT` before the main distortion stages.
- `GAIN` controls the second non-inverting stage's drive. Its higher-threshold LED-like feedback clip is rounded, followed by high-frequency smoothing.
- The third stage uses an inverting gain of about 10, a lower-threshold silicon-diode-like feedback knee, and coupling/high-frequency filtering; the knee is softened to represent the added series resistance.
- `TRIM` models the internal 100 kΩ gain trimmer in the fourth stage. The signal then passes the `PRES` low-pass (about 1.3–7.2 kHz) and a harder, LED-like limiter.
- `TREB` is a post-clipping low-pass (about 338 Hz to 16 kHz). `BASS` approximates the active bridged-T boost around 70 Hz; the article describes the boost as strongest at the knob's low end, so the digital control follows that direction. `VOL` is the final output level.

The effect accepts and returns 48 kHz int32-scale samples; its nonlinear path runs at 2× (96 kHz) with 18 kHz reconstruction/anti-alias filters. This is intended to reduce, not eliminate, aliasing at the pedal's hard-clipping stage. The filter responses and clipping knees are approximations; the article does not establish a measured, voltage-calibrated reference response for the physical pedal. No cabinet or speaker simulation is included.

## Controls and defaults

| Slot | Control | Default | Behavior |
|---:|---|---:|---|
| 0 | GAIN | 160 | Second-stage gain and distortion |
| 1 | TGHT | 96 | Pre-distortion low-frequency cut; higher is tighter |
| 2 | PRES | 160 | Upper-frequency roll-off before LED-like clipping |
| 3 | TREB | 160 | Post-clipping high-frequency roll-off |
| 4 | BASS | 170 | Bass boost amount; lower values boost more |
| 5 | VOL | 96 | Output level; 128 is unity-scale |
| 6 | TRIM | 128 | Fourth-stage internal gain-trimmer approximation |

Effect name is `BE-OD`; catalogue color is `(180, 38, 45)`. The effect enum is appended after the existing values to preserve their IDs. All 12 parameter slots are initialized; slots 7–11 remain UNUSED.

## Verification

Run the native real-C tests from this directory:

```sh
py -3.11 tools/test_beod_runtime.py -v
py -3.11 tools/test_beod_registration.py -v
py -3.11 tools/test_effect_catalog_colors.py
```

These check real wrapper audio behavior at optimized and unoptimized settings, parameter responses, output bounds, manager registration, catalogue RGB, and the real-time no-allocation/no-filter-redesign contract. They do not replace listening on the target board or comparison against a level-matched original BE-OD.
