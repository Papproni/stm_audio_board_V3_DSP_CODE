# HTML pedal profiler — bring-up and TS808 validation

## Run

1. Restart the existing `run_html_gui.bat` bridge. Open **Tools → Pedal profiler**. Demo is selected by default; real capture uses the bridge's existing serial connection and pauses ordinary DSP polling and controls while it records.
2. For hardware, mute monitoring and run **Direct loopback calibration** with OUT1 cabled directly to IN2. The browser workflow records two of each sweep at −36, −24 and −12 dBFS. Choose that calibration for a pedal session. Its tested level is a bound, not a voltage calibration.
3. Connect OUT1 → pedal → IN2. Use **Fixed sound**, **Sweep one knob**, or **All knob combinations**. Confirm the wiring/positions at each setting, then record. Start with **Quick** if diagnosing frequency response and sustain; USB transfer, pre-roll and settling add to the tone durations. To build from an existing recording, choose it under **Inspect and build → Recorded session**. The list includes both the HTML profiler Output and the original desktop profiler Output. Choose the matching saved loopback if none is attached, then generate Capture. Original desktop recordings are available for building, not re-recording; the build is saved beside the recordings.
4. Review the clean and return tracks and the matrix heatmap. The raw WAV keeps both channels; diagnostics in `session.json` include gain, phase after fixed loopback alignment, THD, harmonic levels, noise, and the 100 ms decay windows. `Generate Capture firmware` builds but does not flash. The PC comparison WAV channels are input, aligned physical return, model and error.

**Capture post EQ** runs after the model and before LEVL. New builds add BASS (120 Hz low shelf), MID (800 Hz bell), TREBLE (6.5 kHz high shelf) and PRESENCE (3.2 kHz bell) after PRE in the control list. All four are ±12 dB and flat at 50%. The saved validation audio and scores are for flat EQ. Reduce LEVL if boosting causes clipping. Older images need a new build, not a new recording. Four zero bytes together on preset recall are interpreted as legacy unused slots and restored flat.

**Fixed sound** defaults to **Auto drive · Feedback / Cascade**. Open a completed 96 kHz session and select its matching loopback. Auto compares TS808-derived 3× feedback with a StingingSun-derived single-rate cascade on amplitude recordings, not pedal names. Only the winner runs on the MCU. Feedback uses 24 slow correction weights and 20 samples of delay compensation. Cascade has no added buffering delay. If feedback exceeds 1% on tuning, Auto also tries refitting seven cascade parameters on sweeps and noise. These two starting points are not a guarantee of accuracy on other pedals or settings.

If both candidates exceed 1% on tuning, Auto tries **Adaptive cascade**. It fits separate positive and negative corrections to the two saturation stages and feedback, with fast and slow envelopes controlling the response. The PC adjusts 80 curve knots, seven envelope/feedback coefficients and seven circuit parameters on sweeps, noise and decay recordings. The starting values came from a fixed StingingSun recording. The new fit must improve the tuning score over the starting values and pass a silence recovery check. Auto compares the best stable candidate with the previous models before scoring held-out recordings. The 1% threshold is not a guarantee of test accuracy.

Windows needs Visual Studio x64 C++ tools for float32 C scoring. The comparison plays the first held-out take; `build.json` includes the full scores and separate tuning results under `reports[0].selection`. Reopening a session does not regenerate firmware. Generate a new image to use Auto; previous builds remain on disk.

**Sweep one knob** and **All knob combinations** also default to Optimized feedback 3× when multiple settings are present. Choose an audible sweep minimum if a knob mutes the pedal at zero. All swept knobs use the same range. The optimized path requires a complete usable grid; it does not guess missing positions. Only swept knobs get controls, between LEVL and PRE. Each position stores 36 floats; the effect shares one diode table, interpolates the nearest measured corners, clamps outside the measured range and smooths changes over 8 ms. Select a setting under the tracking table to compare its recorded and fitted sound. The report scores measured positions only, not the sound between them.

For other pedal types or missing C++ tools, choose Original training or Experimental balanced loss. Staged fit remains available for fixed sound. The optimized path exports generated C, coefficient archives and the linked application in an isolated build folder. Host validation does not measure live MCU load.

## Implementation

- `web/multieffect.html` and `web/server.py`: entry point, route registration, shared serial ownership.
- `profiler/service.py`, `profiler/profiler.html`: session creation, resume, download, playback, calibrated recording, and isolated build jobs.
- `profiler/diagnostics.py`, `measurement.py`, `precision_capture.py`, `profile_core.py`: buffered 96 kHz/64 capture, paired PCM24, settling and windowed sinusoidal fits, exact loopback repeats, and configurable 12×6 through 96×24 stepped tests. Decays use 1.6 seconds of signal rather than spanning discontinuous two-second captures.
- `profiler/fixed_model.py`, `seed_fit.py`, `build_capture.py`, `capture_grid.py`, `capture_grid_runtime.c.in`: original model flow, optional bounded local/spectral loss, and staged quiet-signal / nonlinear fitting against absolute-gain waveforms. The fitter searches generic bounded filters and asymmetric waveshaping candidates, and exports the existing stable SOS + LUT format; it does not apply a TS808-specific EQ.

## Controlled result: physical TS808 recordings, offline inference

Session `pedal-profile-20261208-220110-696941`, knobs 50/50/50. Same 16 held-out multitone, band noise, AM noise and burst takes for all three variants. Alignment uses the existing 232-sample direct loopback; outputs were not independently gain-normalized. Lower is better.

| Method | Mean waveform NRMSE | Treble-band level error (1.8–5.5 kHz) | Quiet/loud burst ratio error |
|---|---:|---:|---:|
| Original compact trainer, 1,000 steps | 69.44% | 3.18 dB | 2.34 dB |
| Bounded local + spectral loss only, 1,000 steps | 75.30% | 4.80 dB | 2.30 dB |
| Staged compact fit | **30.65%** | **0.77 dB** | **1.68 dB** |

The loss-only change regressed overall and is not the default. The staged fit's improvement with the same runtime topology suggests the previous initialization/optimization was a significant limitation of the stock trainer. This does not isolate a defect in the analog capture chain, and the staged fit is still behind the task-specific PC-only neural model. Burst-ratio error is a dynamics proxy, not a test of guitar sustain or harmonic decay.

The generated DSP application links at `0x08020000`, is 232,532 bytes, and includes the `Capture` effect. No flash or hardware A/B was performed. No deployed RAM or DWT cycle measurement was performed; image size is flash size, not memory utilization. Browser demo recording, repeat calibration and new profiler unit tests passed. The existing preset-visibility test concerning the L12/L23/L34 label still fails independently of profiling.

## Remaining work

Run fresh physical loopback + Quick TS808 matrix + decay captures at unchanged settings. Compare measured versus predicted gain, phase, harmonics and decay at the same frequencies and levels, and compare the linked STM32 kernel against PC output. The current report does not include physical stepped-sine/decay comparisons, fractional delay compensation, calibrated volts, guitar DI upload in the browser, longer continuous decays, model/target heatmaps, ESP/embedded playback, interpolation holdout, optional architectures, or DWT timing alongside other effects. Do not treat either the 1% waveform goal or the audible sustain acceptance criteria as passed.
