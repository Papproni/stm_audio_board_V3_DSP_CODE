# Harmonizer

The wire/catalogue name is **Harmonizr**: the existing protocol and preset format
have a 10-byte name field including the terminating zero. No protocol or preset
record layout changes are required. Existing effect enum values are preserved.

This is a **monophonic guitar harmonizer**, not a polyphonic/chord harmonizer.
The incoming note controls the diatonic interval in the selected scale; the dry
note is not pitch-corrected. Pitch changes need a tracking/acquisition interval.

## Controls (existing POT/BTN protocol)

| Slot | Name | Type | Meaning |
|---|---|---|---|
| 1 | NOTE | POT, 7 quantized bins | C, D, E, F, G, A, B |
| 2 | KEY | BTN | Off: natural tonic; On: tonic + one semitone |
| 3 | MIN | BTN | Off: major; On: natural minor |
| 4 | MIX | POT | 0: dry only; 255: harmony only |
| 5 | VOL | POT | Linear 0..2 overall gain |
| 6 | PTCH | POT, 11 quantized bins | Signed diatonic interval / two-voice combination |

KEY raises B to C, E to F, etc.; it does not change major/minor. MIN uses natural
minor, not harmonic or melodic minor. A positive third is two scale steps above;
a negative third is two scale steps below, not three semitones. For example,
C-major thirds vary with the detected source note (C->E, D->F, E->G).

PTCH order and raw byte ranges:

| Raw | Position |
|---|---|
| 0..23 | -6 |
| 24..46 | -4 |
| 47..69 | -3 |
| 70..93 | +3 |
| 94..116 | +4 |
| 117..139 | +5 |
| 140..162 | +6 |
| 163..186 | +7 |
| 187..209 | 3rd + 5th |
| 210..232 | 3rd + 7th |
| 233..255 | 5th + octave |

NOTE ranges: C 0..36, D 37..73, E 74..109, F 110..146, G 147..182,
A 183..219, B 220..255. The existing GUI represents POTs numerically; these are
quantized choices behind the knob, not a new protocol enum parameter type.

Defaults: C major, +3, approximately 50% mix and unity volume; effect initially
OFF, consistent with the other effects. All 12 protocol parameter slots are
initialized; the final six are UNUSED.

## Integration and verification

`SAB_harmonizer.c` adapts the existing signed-32-bit-sample-as-float signal path
to the normalized DSP core, and updates configuration only on control changes.
The core owns its buffers per instance and requires no SDRAM-pool allocation.
The manager still owns/frees the enclosing heap-allocated effect instance.

The library and DEFINE_FX_DATA catalogue both use RGB (80, 180, 255).
`makefile.defs` includes both new objects in pre-existing generated command-line
builds without double-linking once CubeIDE regenerates its lists.

Run from `SABV3_APP/sabv3_`:

```
py -3.11 -m unittest discover -s tools -p 'test_*.py' -v
```

Build firmware with the STM32CubeIDE toolchain and `make -f makefile all` in
`Debug`. Host runtime tests exercise generated/shifted tones and musical mapping;
firmware compilation is not a listening test or proof of on-target CPU timing.
Flashing and physical audio/timing validation are separate steps.
