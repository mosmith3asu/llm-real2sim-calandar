# 0005: How the change detector measures a change

- Status: accepted
- Date: 2026-12-07

## Context
The change detector decides when to spend a Claude call (spec C1). The first draft of the plan
compared grayscale frames and counted changed pixels against presets of 1.0%, 0.3% and 0.1% of
the board. Measured on the Phase 2 synthetic scenarios, that missed most real edits:

- In grayscale, orange, yellow and pink marker are close to white, so erasing an orange event
  changed no pixels at all at `medium`.
- Marker strokes are one or two pixels wide at the working resolution, so a whole new word
  changed well under 0.3% of the board's pixels.

## Decision
- Compare the **darkest colour channel** instead of grayscale. White stays bright in all three
  channels; every marker colour is dark in at least one.
- Divide each frame by a coarse lighting estimate (max filter to remove ink, wide blur) so
  lights and sun gradients cancel out.
- Grow changed pixels into regions (about 1.2% of the board width) and measure the **share of
  the board the regions cover**. A word then counts by its footprint, which is stable across
  pen thickness and camera resolution.
- Block reads while a new solid dark blob (someone standing still in front) covers more than
  1% of the board.
- Presets, from `wbcal tune` on six scenarios (six edits, plus walkers, a person standing
  still, lights dimming and a sun gradient):

| Preset | threshold | min area | caught | false reads |
|---|---|---|---|---|
| plan draft `low` | 40 | 1.0% | 0/6 | 0 |
| plan draft `medium` | 30 | 0.3% | 3/6 | 0 |
| plan draft `high` | 20 | 0.1% | 5/6 | 0 |
| `low` | 30 | 0.20% | 5/6 (misses the single digit) | 0 |
| `medium` | 25 | 0.10% | 5/6 (misses the single digit) | 0 |
| `high` | 20 | 0.04% | 6/6 | 0 |

## Consequences
- Every preset has zero false reads on the scenarios, even with three times the default sensor
  noise; the noise floor of the measure is 0%, so there is room to raise sensitivity if real
  recordings need it.
- The numbers come from synthetic scenes. They must be re-checked with `wbcal tune` on a real
  recording from the Pi camera (Phase 6) before the defaults are trusted; that comparison goes
  in the PR that changes them (CLAUDE.md, cost and safety).
- The darkest-channel image makes yellow and orange sticky notes look mid-grey, so the "person
  in front" check uses a low darkness threshold that a pale shirt won't reach. Moving people
  are still caught by the motion check.
