# NoiseGate

A low-memory 48 kHz mono gate for the SABv3 int32-scale-float effects chain.
Wire/catalogue name **NoiseGate** (nine characters), RGB **100,180,220**.
New instances start OFF; the effect manager handles bypass normally.

## Controls

All six active controls are POT bytes (0..255); six remaining slots are UNUSED.
The wire labels fit the existing four-character parameter-name limit.

| Index | Label | Meaning | Range | Default raw / approximate value |
|---|---|---|---|---|
| 0 | THRS | Opening threshold | -90..-12 dBFS | 98 / -60.02 dBFS |
| 1 | ATCK | Opening-ramp duration | 0.1..50 ms | 64 / 0.89 ms |
| 2 | REL | Closing-ramp duration | 10..1500 ms | 112 / 136.25 ms |
| 3 | HOLD | Remain open after detector falls below closing threshold | 0..300 ms | 80 / 29.53 ms |
| 4 | HYST | Closing threshold below opening threshold | 0..12 dB | 128 / 6.02 dB |
| 5 | RANG | Closed-gate attenuation | 0..96 dB, then full mute | 255 / full mute |

THRS is referenced to the signal at this effect's own input. Changing gain or
moving the gate in the chain changes the threshold needed. It is not a measured
pickup voltage or external SPL calibration.

For `u=raw/255`, the mappings are:

- THRS: `-90 + 78*u` dBFS.
- ATCK: `0.1 + 49.9*u^3` ms.
- REL: `10 + 1490*u^3` ms.
- HOLD: `300*u^2` ms.
- HYST: `12*u` dB below THRS.
- RANG raw 0..254: `96*raw/254` dB attenuation. Raw 255: exact full mute.

The timing tapers give finer adjustment at fast guitar settings. Durations are
rounded to the nearest 48 kHz sample: minimum attack is 5 samples; maximum attack
2400; release 480..72000; hold 0..14400. RANG=0 ultimately gives unity even while
the detector is closed; intermediate values offer gentler suppression instead
of completely cutting a quiet note.

## Detector and gain behavior

The detector takes an instantaneous absolute peak, with a fixed 10 ms exponential
peak decay to bridge waveform zero crossings. ATCK controls the audible gain
ramp, not detector latency. An already-open gate uses the lower closing threshold
and reloads HOLD whenever the detector is above it. A closed gate must cross the
higher opening threshold to reopen. HOLD plus HYST reduce near-threshold chatter.

Attack/release use integer sample counters and a cubic smoothstep gain shape,
`p*p*(3-2*p)`, whose slope vanishes at the fully open/closed ends. Reversing a
transition or changing its timing starts from the current position; no reset to
zero/unity is inserted. Timing controls specify the complete gain transition,
not an exponential time constant. Closing begins only after the detector decay
and HOLD, so total time since the last audible note can exceed REL.

Controls are polled every 32 samples. Thresholds and closed-gate floor slew over
approximately 10 ms to avoid parameter-change steps. Tiny residual floor error
is snapped to its target so RANG=0 becomes truly unity and full mute reaches zero.
When fully open the audio path is unity: no tonal filtering or deliberate delay.
There is no lookahead; an extremely fast transient is still subject to ATCK.

This is a gate, not spectral denoising: noise mixed with a played note remains
while the gate is open. It attenuates everything sent through it, so placing it
after delay/reverb also gates those tails. Putting it before them leaves their
generated tails outside its gain path. The detector uses this effect's input;
there is no independent external sidechain.

## State, integration and safety

- Every instance has its own detector, ramps, counters and cached controls.
- **188 bytes per STM32 instance**, measured with the project's compiler;
  MSVC host ABI size is 264 bytes. No SDRAM pool, audio buffer, secondary heap
  allocation, or mutable global state.
- No exp/log/pow in the per-sample gain/detector calculations. Decibel conversions
  run only when controls actually change. Each normal call is bounded with no
  sample-search or unbounded loop.
- Fully open gain is one, closed gain is the selected attenuation floor, and
  gain never exceeds one. Non-finite input is treated as silence. Out-of-int32
  samples are bounded to the largest safe float magnitude below 2^31.
- init preserves the callbacks installed by the manager and clears all other
  state. delete owns no additional resource; the manager frees the instance.
- Enum/catalogue entries are appended without shifting existing values or
  changing saved-preset/wire layout. Allocation is NULL-guarded, and name lookup,
  callbacks and per-slot memory telemetry are included.
- `makefile.defs` supports the new object before CubeIDE regenerates its source
  lists and avoids duplicate linking afterwards. No display changes are needed.

## Verification

From `SABV3_APP/sabv3_`:

```
py -3.11 tools/test_noisegate_runtime.py
py -3.11 tools/test_noisegate_registration.py
py -3.11 tools/test_effect_catalog_colors.py
py -3.11 -m unittest discover -s tools -p 'test_*.py' -v
```

Real C runtime tests run at /Od and /O2 with MSVC /W4 /WX /fp:precise (or POSIX cc),
using actual protocol types and only shimming the HAL-facing intercom/helper.
Verified: exact sample-count attack/release endpoint timing, 300 ms hold,
hysteresis, no low-E zero-crossing chatter, unity/no-amplification, attenuation
floor/full mute, all 256 bytes of all six mappings, reset/independent instances,
and 300000 changing-control/nonfinite/extreme samples.

The ARM build succeeds and links each gate callback once into `Debug/sabv3_APP.elf`
and `.bin`; prefix offsets match GuitarEffect. The effect object has 1354 bytes
of text and zero static data/BSS. Existing firmware warnings remain outside the
new effect. The full suite still has the already-known unrelated harmonizer
negative-sixth pitch-output regression in both host optimization modes.

No flash, live guitar audition or on-board CPU timing was performed. Host timing
and functional tests are not proof of a measured end-to-end hardware result.
