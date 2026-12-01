# Dumble — Steel String Singer-inspired clean amp

`Dumble` is an **original approximate DSP voicing**, not a circuit-accurate
simulation, capture/profile, endorsed product, or reproduction of a particular
serial-number amplifier. It aims for a full, dynamic clean sound with
rounded asymmetric breakup when pushed. The revised drive path gives low
fundamentals more swing than the upper band and keeps output overload inside
oversampling rather than using the int32 guard as a distortion effect.
No reverb is built in; use the existing
Reverb effect separately.

The voicing/control reference is the Amplified Nation *Steel String Singer*
manual (a modern derivative, not measurements of an original Dumble):
https://amplifiednation.com/wp-content/uploads/2020/10/Amplified-Nation-Manual_Steel-String-Singer.pdf
The reference motivates six-position LOW/HIGH bandwidth controls, bright/deep,
FET boost and presence. All frequencies, gains, smoothing and nonlinear curves
below are original engineering choices, **not claimed component values**.

## Controls

Eight POT bytes, then four BTN bytes; every one of the 12 slots is initialized.
Wire name: `Dumble` (six characters). Slot/catalog color: gold RGB 212,175,55.
New instances start OFF, matching the manager's normal activation workflow.

| Slot | Name | Mapping | Default byte |
|---|---|---|---:|
| 1 | GAIN | Preamp drive `1 + 7*(raw/255)^2`, 1x–8x, with gain compensation | 32 |
| 2 | BASS | Low shelf basis at 150 Hz, roughly -6 to +6 dB | 128 |
| 3 | MID | Broad peak basis at 750 Hz, Q 0.7, roughly -6 to +6 dB | 128 |
| 4 | TREB | High shelf basis at 2.5 kHz, roughly -6 to +6 dB | 128 |
| 5 | PRES | Post-preamp high shelf basis at 3.5 kHz, before the power knee | 128 |
| 6 | LOW | Six-position input high-pass; clockwise passes more bass | 192 |
| 7 | HIGH | Six-position preamp low-pass; clockwise passes more treble | 192 |
| 8 | VOL | Linear level 0–255/128 into the smooth power knee | 128 |
| 9 | BRIT | Off/on; adds 0.6 of treble shelf residual | 0 |
| 10 | DEEP | Off/on; adds 0.7 bass and 0.2 mid residual | 0 |
| 11 | FET | Off/on; doubles preamp drive when on | 0 |
| 12 | CAB | Off/on; optional 4.5 kHz two-pole low-pass voicing | 0 |

Buttons use 0=off, any nonzero=on (normal UI writes 0/1). Tone controls are
exactly neutral at 128. Their basis blending is not a physical passive TMB
network: cuts blend a negative half-residual, boosts a full residual, with
parallel preamp bands; the dB ranges are approximate and interact.

LOW/HIGH position is `floor(raw * 6 / 256)`, with no wrap at byte 255:

| Position | Raw bytes | LOW HPF, Hz | HIGH LPF, Hz |
|---:|---|---:|---:|
| 1 | 0–42 | 180 | 2500 |
| 2 | 43–85 | 130 | 3500 |
| 3 | 86–127 | 95 | 5000 |
| 4 | 128–170 | 65 | 7500 |
| 5 | 171–213 | 45 | 12000 |
| 6 | 214–255 | 30 | 16000 |

Default byte 192 selects position 5 for both filters. CAB is intentionally OFF
for external IR/cab processing. Even with CAB off, the amp's bandwidth filters
and oversampling reconstruction filters remain active. CAB is just a useful
low-pass voicing, **not a cabinet IR or speaker/microphone model**.

## Signal path and real-time behavior

- Fixed 48 kHz mono; the firmware chain carries signed-int32-scale floats.
  Input/output normalization is 2147483648, **not** normalized-float input and
  not MarkIIc/Overdrive's older measured calibration constant 563647235.
- LOW HPF -> parallel bass/mid/treble residual EQ (+BRIT/DEEP) -> HIGH LPF ->
  2x reconstruction -> complementary 180 Hz body/edge split -> separately
  biased soft knees (+GAIN/FET) -> 9 kHz interstage low-pass -> gain makeup ->
  subtle envelope compression -> PRES -> VOL -> smooth power knee -> optional
  CAB blend -> anti-alias decimation -> 20 Hz DC blocker -> final int32 guard.
- A first-order TPT lowpass extracts body, with edge computed as input minus
  body: they reconstruct exactly before nonlinear processing. Body gets 2.2x
  headroom with 0.035 bias, edge 1.1x with 0.12 bias. Each branch subtracts its
  zero-input biased output, preserving exact silence. Both use the original
  rational `soft(x)=x*(27+x*x)/(27+9*x*x)` on [-3,3], saturated outside.
  This is an original frequency-dependent voicing, not a measured tube circuit.
- Gain compensation is `1/(1+0.8*gain+0.3*FET)` after the interstage filter.
  GAIN/FET can now increase breakup without automatically forcing output
  clipping. Existing presets remain compatible but may need VOL rebalancing.
- Presence and volume now precede a `0.9*soft(x/0.9)` power knee at 96 kHz.
  The cabinet filter also runs at 96 kHz and is always clocked, including off.
  High gain, bright/presence boost and VOL overload are thus rounded before
  anti-alias decimation rather than hard-clipped at the final base-rate guard.
- The power-stage-like compression is deliberately subtle: a 96 kHz envelope
  follower (about 3 ms attack / 80 ms release) feeds
  from the driven body band into `1/(1 + 0.035*max(envelope-0.6,0))`.
  This is not heavy sag or a tube/power-supply
  circuit model.
- 2x oversampling uses linear interpolation plus fourth-order Butterworth
  low-passes at 18 kHz/96 kHz both before and after the nonlinear stage.
  It reduces imaging/foldback, **does not eliminate aliasing**, and has some
  high-frequency droop/phase delay. The final safety clamp is not oversampled;
  it remains only as protection against extreme transients/DC-filter overshoot,
  not the intended source of amp breakup.
- Raw controls are polled every 32 base-rate samples. Gains and button mixes
  slew per sample with coefficient 0.00208 (~10 ms); LOW/HIGH coefficients
  slew toward precomputed six-position targets at the same rate. No allocation,
  trig, exp, pow, or filter redesign occurs in the sample path.
- All filter designs use shared `SAB_biquad`; fixed tone residuals avoid
  coefficient redesign while moving controls. CAB state runs even while off.
  Tables are created only at init. All mutable state belongs to the instance.
- Non-finite input becomes zero; extreme finite input is bounded before DSP.
  Init restores defaults and clears DSP state without overwriting callbacks.
  Delete owns no resource; the manager frees the one instance allocation.

## Integration and verification

Effect enum is appended (existing values and persisted names are unchanged).
Name lookup, guarded allocation/callback assignment, per-slot heap telemetry,
and catalogue entry are included. No wire-format or display changes are needed.
The user-owned `makefile.defs` adds the object for stale CubeIDE generated lists
only when it is absent from `OBJS`, avoiding a second link after regeneration.

From `SABV3_APP/sabv3_`:

```
py -3.11 tools/test_dumble_runtime.py
py -3.11 tools/test_dumble_dynamics.py
py -3.11 tools/test_dumble_registration.py
py -3.11 tools/test_effect_catalog_colors.py
py -3.11 -m unittest discover -s tools -p 'test_*.py' -v
```

The runtime test compiles the real effect and shared biquad with MSVC /Od and
/O2, /W4 /WX (or POSIX cc). Only the HAL-facing intercom include/helper is
shimmed; protocol structs are from the actual firmware header. Tests exercise
silence/reset/independent states, gain/THD, every control, six filter positions,
CAB attenuation, smoothing and 300000 changing-control stress samples including
NaN, infinity and extreme finite values. A driven 9 kHz test measures the
21 kHz folded third; this is one test condition, not an alias-free guarantee.

Measured host results for the revised implementation:
- 400 Hz, 0.08 full-scale sine: GAIN 0 -> 255 gives RMS 0.055807 -> 0.230049;
  harmonics 2–5 THD 0.3173% -> 2.9869%.
- At 80 Hz, GAIN=255, VOL=64 and otherwise neutral settings, input increasing
  from 0.04 to 0.32 FS gives a fundamental-amplitude ratio of **5.880206**,
  versus **3.881776** in the previous model: less bass compression.
- At 400 Hz / 0.45 FS, GAIN=255, FET on, BASS/PRES=200 and VOL=128, steady
  guard hits drop from **16178/48000** to **0/48000**; revised peak is 0.8464172.
- CAB on/off magnitude ratio at 10 kHz: 0.187551.
- GAIN=255, HIGH=255, VOL=64, 9 kHz at 0.2 FS: folded-third/fundamental
  **0.00066766**, versus 0.00989449 previously. This is a single test condition.
- ARM instance: **840 bytes** (compiler-measured); no SDRAM-pool use or extra
  allocations. Host MSVC instance is 920 bytes due to ABI differences.
- ARM `SAB_dumble.o`: 2094 bytes text, zero data/BSS; shared math excluded.
  Compiler `.su` reports 16-byte process frame, 32-byte init frame (not a
  whole-call-tree stack measurement). Prefix offsets checked with ARM static
  assertions against `GuitarEffect`.
- CubeIDE GNU 14.3 `make -f makefile all` linked ELF/HEX/BIN successfully.
  Build snapshot: text 92836, data 696, BSS 296212 bytes; BIN 93536 bytes.
  Existing const/volatile/unused warnings and linker RWX warning remain;
  the new effect compiled without warnings.

Full-suite caveat: the unrelated existing harmonizer extensive audio regression
fails in both host optimization modes (130.841 Hz vs expected 138.591 Hz).
That harness still exhibits the same pre-existing failure. The shared library
also contains the independently tested TS808 analog-design addition; existing
coefficient paths and the harmonizer were not changed by this retuning task.
The harmonizer was not repaired here. Its registration test
was minimally relaxed to permit a trailing enum comma when later effects are
appended; it still requires HARMONIZER immediately after IMRE.

No target flashing, listening test, latency measurement, or on-board CPU-load
measurement was performed. Hardware audition and chain-level CPU budget remain
necessary before treating this as production amp modelling.

These spectral/headroom tests are engineering proxies for the reported lack of
bass dynamics and smooth overdrive, not proof of subjective sound quality.
The comparison harness rendered old/new real C code on the same synthetic
plucked-string signal and applied whole-clip RMS matching for a listening aid;
that is explicitly synthetic audio, not a live guitar recording or amp capture.
