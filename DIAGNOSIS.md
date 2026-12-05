# Diagnosis: why v1 scored 52/100 (round 1: rank 6,136 of 6,338)

Local re-grading of v1 on the kit's 13 public examples reproduces the
server's round-1 number exactly: 52/100 dev points, the sum of the 12
practice scores 6.61/12. Per snapshot, v1 passed the brief example and 6
of the 12 practice weeks at the 0.4 bar.

What was NOT wrong:

- The week gate. v1's empty-list policy fired correctly on all three
  no-breakout practice weeks (drift -0.0123..-0.0154 vs the -0.008
  threshold; quiet weeks sit at -0.0051..0.0000, so the threshold sits in
  a real gap). All three scored 1.0.
- The output format, eligibility filter and list sizing were all valid;
  no test was lost to a format fault.

What was wrong — the ranking itself, in three compounding ways:

1. **Spike blindness.** v1 read recent traffic at face value. The
   simulation is full of one-to-three-day spikes that fade at once
   (e.g. a game flat at ~110 visits/day for eleven days, then 4184,
   1678, 1083, ending the month at 18,879 total). Last-day and last-3-day
   levels, and any fit dragged by the final days, read those spikes as
   breakouts. In p01 v1's top 4 held zero of the 2 real breakouts.
2. **Pre-release zeros read as growth.** A log-slope fitted over all 14
   days makes a game that launched flat a few days ago (eleven zeros,
   then a steady ~1,800/day) look like the fastest grower in the
   snapshot (slope 0.6-0.8), when its active-window trend is zero.
3. **A 17-feature logistic fit optimizes probability, not the top of
   the list**, and it was fit on the same 12 snapshots it was graded on.
   Its level-heavy weights systematically promoted big spiky games over
   the smooth growers (sustained slope 0.08-0.27 over a real history,
   fitted level ~350-1,550) that actually break out.

## The v2 design

- Clip each day's visits at 2.5x the game's median positive day before
  measuring anything (spike resistance).
- Fit the log-linear trend over the active window only (from the first
  non-zero day), take the current level from the fitted line, shrink the
  slope by act_days/(act_days+2), clamp the daily growth rate to
  [-8%, +30%], and project 30 days forward with the growth rate decaying
  5% per day.
- Multiply the projected final visits by a staying-power quality factor,
  (1 + 6 x favorites/visits) x (1 + 0.025 x avg session minutes), which
  is the only signal that marks the flat-at-snapshot late risers.
- Keep v1's drift week gate and 4/7/10 list sizing; they were sound.

## Validation (12 practice snapshots, kit checker formula)

| case | kind   | v1 score | v2 score |
|------|--------|----------|----------|
| p01  | quiet  | 0.000    | 0.246    |
| p02  | quiet  | 0.390    | 0.363    |
| p03  | quiet  | 0.586    | 0.637    |
| p04  | normal | 0.373    | 0.265    |
| p05  | quiet  | 0.519    | 0.225    |
| p06  | normal | 0.292    | 0.354    |
| p07  | viral  | 0.376    | 0.531    |
| p08  | viral  | 0.767    | 0.791    |
| p09  | viral  | 0.307    | 0.772    |
| p10  | none   | 1.000    | 1.000    |
| p11  | none   | 1.000    | 1.000    |
| p12  | none   | 1.000    | 1.000    |
| **sum** |     | **6.61** | **7.18** |
| passes at 0.4 | | 6 | 7 |

Leave-one-out over the design knobs (for each held-out snapshot the
knobs were re-picked on the other eleven): v2 totals **6.82/12** with 7
passes — still ahead of v1's 6.61 with 6 passes, so the edge is in the
design, not in knob-fitting. v2's largest gains are on viral weeks
(p09: 0.307 -> 0.772), which the hidden set weights more heavily than
the practice set (6 of 15 breakout weeks, against 3 of 9 here).
