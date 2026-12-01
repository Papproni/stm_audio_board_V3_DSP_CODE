# TriWave

`TriWave` replaces the guitar input with up to six triangle-wave oscillator voices. It analyzes a 512-sample spectral window after 4 kHz detector filtering, estimates simultaneous fundamentals, then synthesizes independent triangle oscillators; it does not waveshape the guitar signal. The search range is MIDI 36–88 (about 65–1320 Hz). The first estimate needs at least 512 detector samples (about 128 ms), with updates every 128 samples; expect audible tracking latency and possible missed/ambiguous notes on harmonically dense chords. Host tests cover synthetic multi-note mixtures only; six-note chord reliability, real-guitar response, target CPU/RAM use, and listening quality still require hardware validation. Do not flash without explicit authorization.

| Control | Slot | Default | Meaning |
|---|---:|---:|---|
| VOL | 0 | 200 | Synth output level, 0–2× |

All remaining parameter slots are UNUSED; the existing 12-slot preset and wire layout is unchanged. `TRIANGLE` was appended to the effect enum, preserving earlier IDs. This has only been tested with synthetic host signals; real-guitar tracking, subjective latency, and target CPU/heap suitability still need hardware validation. Do not flash without explicit authorization.
