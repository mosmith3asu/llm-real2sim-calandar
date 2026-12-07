# Real board photos

Real photos with hand-labelled truth are the most valuable test data in this repo: they are the
first eval cases and the main regression tests for extraction.

## Reference board

`sample_board_2026-11.jpg` (EXIF-free) with draft truth in `sample_board_2026-11.truth.yaml`.
The design in `docs/extraction.md` is based on it:

- A rolling Sunday-first grid running from 1 November 2026 to 9 January 2027, with the month
  names written vertically down the right side and a dashed line where the month changes.
- 27 events written in several marker colours, on orange and pink sticky notes, and as printed
  holiday labels in small sub-boxes.
- Multi-day items drawn as bars that cross cell and row boundaries.
- Times written as `7:00PM`, `1:30` and `5:25AM-8:45AM`.
- Boxed or outlined items, doodles, a partly erased item and an ambiguous mark inside a title.

Things a correct reading must get right on this board: the year roll-over (the January cells
are 2027), multi-day bars, ignoring doodles, and tagging the partly erased and ambiguous items
as `[?]` rather than guessing.

## Adding a photo

1. Remove EXIF data (location!) before committing: `uv run wbcal scrub photo.jpg`.
2. Only commit photos whose event text you are happy to publish; this repository is public.
3. Add `<name>.jpg` and `<name>.truth.yaml` (same format as the eval set) and run
   `uv run wbcal eval --dataset tests/data/real`.
