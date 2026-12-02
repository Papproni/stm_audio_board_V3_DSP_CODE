# Phase90

A mono Phase 90-style phaser: four cascaded first-order all-pass sections are mixed 50/50 with the dry input. The LFO sweeps the section corner frequencies together; their small fixed ratios spread the notches. The only control is `SPD` (raw 0–255), mapped linearly to a 0.10–6.0 Hz sweep rate; the constructor default is raw 128. All twelve parameter slots are initialized, with slots 1–11 marked UNUSED.

This is a low-cost digital approximation, not a component-exact circuit model or a measured pedal capture. The 48 kHz all-pass coefficient uses the low-frequency bilinear approximation `tan(x) ≈ x` (under 0.55% error across the selected sweep); the output has a ±0.99 normalized safety limit for the manager's float-to-int32 path.
