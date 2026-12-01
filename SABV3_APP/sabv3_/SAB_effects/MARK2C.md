# Mark II-C DSP model

This is a **circuit-informed lead-preamp approximation**, not a measured or component-exact Mesa/Boogie Mark II-C clone. The model uses a lead-channel-oriented cascade: input coupling, V1A-like stage, TMB tone shaping, Volume 1, recovery/lead-drive stages, five-band graphic EQ, Presence shaping, and Lead Master. Its nonlinear blocks are centered tube-like transfer approximations; the TMB and graphic-EQ sections are digital filters, not solved analog networks.

## Control mapping

The parameter defaults use the manual's example knob positions for the controls this effect exposes: BASS 0, MIDL 5, TREB 8, PRE/Volume 1 5, LDRV 10, Lead Master 3, graphic EQ centered, Presence 7. Important: the manual's example has Rhythm mode selected, while this DSP effect models the Lead preamp path only; these bytes are a convenient reference starting point, not an equivalent reproduction of the complete manual setup or a factory calibration.

| Slot | Wire name | Current behavior |
|---:|---|---|
| 0 | BASS | Low shelf, approximately 100 Hz, -12 to +12 dB |
| 1 | MIDL | Mid contour, approximately 750 Hz, -12 to +12 dB |
| 2 | TREB | High shelf, approximately 2.8 kHz, -12 to +12 dB; Treble Shift is fixed in this approximation |
| 3 | PRE | Volume 1 attenuation, squared taper |
| 4 | LDRV | Lead Drive, 0 to 8 internal drive units |
| 5 | MAST | Lead Master output level, 0 to 2 linear gain |
| 6 | 80 | Graphic EQ band, 80 Hz, -12 to +12 dB |
| 7 | 240 | Graphic EQ band, 240 Hz, -12 to +12 dB |
| 8 | 750 | Graphic EQ band, 750 Hz, -12 to +12 dB |
| 9 | 2k2 | Graphic EQ band, 2.2 kHz, -12 to +12 dB |
| 10 | 6k6 | Graphic EQ band, 6.6 kHz, -12 to +12 dB |
| 11 | PRES | Presence; below 4 it cuts highs and reduces overall level; from 4 upward it boosts both, approximating the manual's described taper |

At the graphic-EQ midpoint the model is neutral (its approximation of EQ Out); the hardware's EQ footswitch itself is not modeled.
**Preset note:** all twelve parameter indices, wire labels, and widths are retained. TMB/graphic-EQ voicing, PRE/LDRV/Presence mappings, and initial defaults were revised; old saved bytes remain loadable but may sound different. No parameter was inserted or shifted.

## Deliberate limitations

- Rhythm channel, Lead/Rhythm switching, pull-switch options, exact passive tone-stack interaction, exact component tolerances, power-amplifier/6L6 and phase-inverter behavior, speaker/cabinet response, and reverb are not modeled.
- The high-pass corners and nonlinear curves are practical approximations. The available RP11A schematic copy is not treated as a definitive source for component-level values.
- The manual-based control defaults do not prove tonal similarity. A level-matched recording or measured reference from a real Mark II-C is still needed for calibration.

## Verification

`tools/test_mark2c_runtime.py` compiles and executes the real C implementation against a host CMSIS-DSP compatibility layer at `-O0` and `-O2`. It checks silence/DC behavior, 82.4 Hz coupling response, fixed control slots/defaults, direction and magnitude of TMB/graphic-EQ controls, Lead Drive harmonic increase, Master mute, and finite/int32-safe output under overload and non-finite inputs. These are behavioral regressions, not listening validation or a target CPU measurement.
