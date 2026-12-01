# Tremolo

The existing first four parameter indices keep their meanings: `SPD` is the free-running rate (0.5–10 Hz), `DPH` is modulation depth, `TRI` selects sine/triangle, and `VOL` is output level. New controls reuse only previously UNUSED slots; preset/wire layouts are unchanged. New mode buttons activate only for the display's BTN value `1`, so old saved unused values such as 69 remain off.

| Slot | Label | Type | Meaning / default |
|---:|---|---|---|
| 4 | BPM | POT | Sync tempo, 40–240 BPM; raw 102 = 120 BPM |
| 5 | DIV | POT | Seven divisions below; raw byte ranges are listed in order |
| 6 | SYNC | BTN | 0 = free `SPD`, 1 = tempo-synced `DIV`; default off |
| 7 | INV | BTN | 1 reverses the LFO from `m` to `1-m`; default off |
| 8 | ENV | BTN | Enables picking-envelope modulation; default off |
| 9 | EVR | POT | Bipolar envelope rate change, −8 to +8 Hz; raw 128 is neutral |
| 10 | EVD | POT | Envelope-driven additional modulation depth, 0–1 |
| 11 | NONE | UNUSED | Preserved |

`DIV` quantizes the byte into 7 equal bins (`floor(raw*7/256)`):

| Raw range | Note division | Duration in quarter-note beats |
|---:|---|---:|
| 0–36 | Quarter | 1 |
| 37–73 | Dotted eighth | 3/4 |
| 74–109 | Quarter triplet | 2/3 |
| 110–146 | Eighth | 1/2 |
| 147–182 | Eighth triplet | 1/3 |
| 183–219 | 16th | 1/4 |
| 220–255 | 32nd | 1/8 |

The synchronized LFO rate is `(BPM/60)/duration`. In ENV mode, a smoothed absolute-input envelope adds `envelope × EVR` to that rate (or the free rate), and adds `envelope × EVD × (1 − base depth)` to modulation depth. EVR below center slows the LFO on stronger picking; above center speeds it up. The resulting rate is clamped to 0.1–40 Hz. Envelope attack/release smoothing is fixed in DSP (about 8 ms attack / 83 ms release coefficient time constant), while EVR and EVD set the response amounts.

The modulation uses a normalized 0–1 LFO; inversion produces the complementary pulse. The sine path is normalized to the same range as triangle, avoiding the earlier asymmetry. Real-C tests exercise all seven division rates at 120 BPM, inversion, both envelope-rate directions and depth response, plus legacy non-1 button bytes, at optimized and unoptimized builds. Real-time guitar feel still needs audition on the board.
