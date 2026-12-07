# Synthetic boards

50 seeded whiteboard photos made by `wbcal synth --out tests/data/synthetic --count 50`
(seeds 0-49). Each `board_NNN/` folder has:

- `board.jpg`: a 1280x960 camera photo of a hand-drawn calendar (monthly, rolling multi-month,
  one-week or two-week grid; Sunday- or Monday-first; handwriting fonts; marker colours;
  sticky notes; multi-day bars; boxed and crossed-out items; printed holiday labels;
  scribbles that can't be read; doodles and faint erased writing; frame, wall, perspective,
  glare, blur and noise).
- `truth.json`: a `SyntheticTruth` with the board's corners in the photo and the
  `WhiteboardReading` a perfect reader would return.

The truth uses the same contract as Claude's output, so these boards are eval cases for
Phase 3 as well as tests for board detection. Unreadable scribbles are `legibility:
"unreadable"` with an empty title; every other item is `clear`.

Regenerate only when the generator changes (bump `GENERATOR_VERSION` in
`src/wbcal/synth/board.py`), and re-record any extraction fixtures that depend on these photos.
The fonts are Caveat, Indie Flower and Patrick Hand, under the SIL Open Font License
(`src/wbcal/synth/fonts/`).
