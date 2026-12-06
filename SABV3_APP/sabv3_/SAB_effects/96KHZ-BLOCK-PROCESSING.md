# SABv3 96 kHz block processing

## Configuration and audio transport

- Set `SAB_EFFECT_SAMPLE_RATE_HZ` in `SAB_fx_manager.h` (48 or 96 kHz; this branch defaults to 96 kHz). Set `SAB_EFFECT_BLOCK_SAMPLES` in `SAB_fx_block.h` (1–64 frames; this branch defaults to 64). A frame contains one sample per active channel. One DMA half holds one audio block, with eight 32-bit TDM slots per frame and separate RX/TX ping-pong buffers.
- SAI DMA callbacks transfer complete halves to/from the DSP through mailboxes. Cache maintenance is limited to the owned, aligned halves. Overrun, underrun and dropped-output counters distinguish missed handoffs from effect output. USB capture remains at 48 kHz; the 96 kHz path filters and decimates it. CDC CPU statistics report cycles per input sample rather than cycles per block.
- The FX manager dispatches one block per enabled slot. The router normalizes at the wet-route input and scales back at its output; consecutive same-format effects share that representation. Legacy PCM-scale kernels and Mark IIc's calibrated scale have explicit format boundaries. Fully dry routes copy integer PCM exactly. Scalar compatibility entry points retain their previous PCM interface.
- The delay pool is in external SDRAM and now holds 192,000 floats. The reverb delay-line length multiplier is 4 on this branch. Those are configuration changes, distinct from the measured reverb kernel optimization.

## DSP changes

| Effect | Change |
| --- | --- |
| Octave | The SUB and octave-up high-pass biquads process whole blocks. The octave-up bank runs each of its 55 filters across successive samples and accumulates the rectified bands directly. The SUB read heads still advance in sample order. |
| Reverb | The four combs process independent contiguous ring spans, then the three allpasses process the block in cascade order. Unrolled inner loops give the M7 independent operations to schedule. Shimmer reads taps before committing new wet history, with chunk lengths bounded by the interpolation delay. Off mode skips interpolation but keeps phase and history for re-enable. |
| Mark IIc and JCM800 | Mark IIc batches its tone stack, graphic EQ and presence shelf. JCM800 batches its gain network and interstage biquad without crossing nonlinear stages or coefficient updates. Both share one interpolated `tanh` table; their tube-stage oversampling stays at 2×. |
| TS808 and BE-OD | Cache settled controls. TS808 also reuses evaluated diode-search endpoints. Both default to 1× at 96 kHz and 2× at 48 kHz; `TS808_OVERSAMPLE=2` and `BEOD_OVERSAMPLE=2` restore the higher-quality path independently. The 1× builds remove resampling and retune rate-dependent stages, including TS808's capacitor model. |
| Dumble | Cache gains, mixes and coefficients only when the smoothers reach a floating-point fixed point. Knob changes resume the original sample-rate updates. Skip the sag division only when the divisor would be unity. Clipping and 2× oversampling are unchanged. |
| Phase 90 | Read speed once per block and keep oscillator state local during processing. Replace four per-sample divisions with a factored polynomial for the same all-pass coefficient. LFO and allpass state continue across blocks. |
| Pitch Shift | Use fractional delay reads, preserve phase over ring wraps, and fade out the head crossing its wrap point. Add a rate-dependent low-pass before upward shifting. Unity shift bypasses the pitch resampler. |
| Tuner | Filter whole input blocks, decimate the analysis input to 6 kHz, and spread correlation over subsequent blocks while capturing into a second window. The tuner still mutes the routed output. |

The block interface does not imply SIMD or eliminate every sample loop. Feedback, nonlinear stages and audio-dependent filter coefficients still update in chronological order. No Mark IIc noise expander or CORDIC audio path was added. Envelope Filter's biquad follows the configured rate; its attack/release steps are still defined per sample.

## Verification and performance

These are separate before/after effect benchmarks at 96 kHz on STM32H723, built with GCC `-O3 -flto`. Timings are cycles per input sample from RAM execution, excluding live DMA and USB overhead. The rows use different baseline revisions/settings and should not be added together as a chain budget.

| Benchmark | Frames | Before → after | Cycles saved |
| --- | ---: | ---: | ---: |
| Octave, SUB + Up | 4 | 2,996 → 1,488 | 50% |
| Reverb, shimmer off / on | 32 | 1,988 → 795 / 1,989 → 897 | 60% / 55% |
| JCM800, default gain | 32 | 2,394 → 1,255 | 48% |
| Mark IIc, default preamp gain | 32 | 2,794 → 1,297 | 54% |
| TS808, 2× → 1× | 32 | 965 → 440 | 54% |
| BE-OD, 2× → 1× | 32 | 787 → 514 | 35% |
| Dumble, settled default / max gain | 64 | 1,302 → 1,043 / 1,221 → 961 | 20% / 21% |
| Phase 90, default speed | 64 | 291 → 235 | 19% |
| Router scaling, TS808 → BE-OD → JCM800 → ImRe | 32 | 3,231 → 3,217 | 0.4% |

- The Dumble output matched bit for bit in the differential tests. Phase 90's worst measured sample difference was about 0.0000011 full scale. Both were tested at 48 and 96 kHz across 1–64 frames. Dumble's fixed-point checks can cost slightly more during a large knob transition.
- TS808/BE-OD 1× is a CPU/aliasing trade-off, not an equivalent refactor: in a maximum-gain 15 kHz sine stress test the 9 kHz alias relative to the fundamental increased by about 11 dB and 9 dB, respectively. Pitch Shift's upward-shift alias stress test improved by about 47 dB, at a higher compute cost.
- The firmware linked at 48 kHz/1 frame and 96 kHz/64 frames. Focused host regressions are in `tools/test_fx_scaling.c`, `tools/test_pitchshift_runtime.py`, `tools/test_tuner_runtime.py`, and `tools/test_reverb_shimmer.py` relative to the firmware project root. The broader runtime suites are not all green; existing Dumble and amp/cabinet response assertions were reproduced on their baselines.
- RAM benchmarks do not verify live audio deadlines, analog sound, or USB behavior. These builds were not flashed as part of this verification.
