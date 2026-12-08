# Eval: extract_v1 on 2026-12-08

- Prompt: `extract_v1` (digest `5ffbe0a387c9`)
- Fast tier: `claude-haiku-5-5`, effort `medium`
- Strong tier: `claude-opus-5-5`, effort `high`
- Escalation threshold: more than 20% of events tagged
- Boards: 1 real, 50 synthetic; repeats: 1
- Responses: live calls, recorded
- Paid in this run: $0.7196 (replayed calls are free)

## Summary

Events are compared after the item rules (what would land in the calendar). Cost per board is at standard prices from the recorded `usage`, so modes compare fairly even when calls were replayed or batched.

| Mode | Boards read | F1 | Precision | Recall | Date accuracy | All dates anchored | Title similarity | Time accuracy | Tag precision / recall | Escalated | Cost per board | Latency per board |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Fast only | 51/51 | 0.935 | 0.922 | 0.949 | 99.7% | 49/51 | 99.6 | 78.8% | 0.29 / 1.00 | - | $0.0025 | 0.7 s |
| Strong only | 11/11 | 0.933 | 0.897 | 0.972 | 100.0% | 11/11 | 99.0 | 75.0% | 0.21 / 1.00 | - | $0.0895 | 0.0 s |
| Two-tier | 51/51 | 0.937 | 0.924 | 0.949 | 100.0% | 50/51 | 99.6 | 80.0% | 0.23 / 1.00 | 31.4% | $0.0271 | 5.2 s |

## Escalations

- `sample_board_2026-11`: 21% of events tagged [?] or [!] (threshold 20%)
- `board_000`: 50% of events tagged [?] or [!] (threshold 20%)
- `board_002`: 25% of events tagged [?] or [!] (threshold 20%)
- `board_007`: 25% of events tagged [?] or [!] (threshold 20%)
- `board_010`: 40% of events tagged [?] or [!] (threshold 20%)
- `board_011`: 25% of events tagged [?] or [!] (threshold 20%)
- `board_012`: 23% of events tagged [?] or [!] (threshold 20%)
- `board_014`: 30% of events tagged [?] or [!] (threshold 20%)
- `board_020`: 75% of events tagged [?] or [!] (threshold 20%)
- `board_026`: 33% of events tagged [?] or [!] (threshold 20%)
- `board_030`: 27% of events tagged [?] or [!] (threshold 20%)
- `board_039`: 75% of events tagged [?] or [!] (threshold 20%)
- `board_043`: 22% of events tagged [?] or [!] (threshold 20%)
- `board_045`: 40% of events tagged [?] or [!] (threshold 20%)
- `board_046`: 25% of events tagged [?] or [!] (threshold 20%)
- `board_047`: 25% of events tagged [?] or [!] (threshold 20%)

## Per board

| Board | Mode | Events (truth) | TP | FP | FN | Wrong date | All dates anchored | Tier used | Cost |
|---|---|---|---|---|---|---|---|---|---|
| sample_board_2026-11 | Fast only | 25 | 24 | 4 | 1 | 1 | yes | fast | $0.0079 |
| board_000 | Fast only | 6 | 6 | 2 | 0 | 0 | yes | fast | $0.0019 |
| board_001 | Fast only | 5 | 4 | 1 | 1 | 0 | yes | fast | $0.0019 |
| board_002 | Fast only | 3 | 3 | 1 | 0 | 0 | yes | fast | $0.0014 |
| board_003 | Fast only | 6 | 6 | 0 | 0 | 0 | yes | fast | $0.0021 |
| board_004 | Fast only | 7 | 7 | 0 | 0 | 0 | yes | fast | $0.0026 |
| board_005 | Fast only | 6 | 6 | 0 | 0 | 0 | yes | fast | $0.0024 |
| board_006 | Fast only | 8 | 8 | 0 | 0 | 0 | yes | fast | $0.0015 |
| board_007 | Fast only | 4 | 3 | 1 | 1 | 0 | yes | fast | $0.0017 |
| board_008 | Fast only | 11 | 10 | 1 | 1 | 0 | no | fast | $0.0061 |
| board_009 | Fast only | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0017 |
| board_010 | Fast only | 4 | 4 | 1 | 0 | 0 | yes | fast | $0.0025 |
| board_011 | Fast only | 11 | 11 | 1 | 0 | 0 | yes | fast | $0.0031 |
| board_012 | Fast only | 13 | 12 | 1 | 1 | 0 | yes | fast | $0.0034 |
| board_013 | Fast only | 5 | 4 | 0 | 1 | 0 | yes | fast | $0.0018 |
| board_014 | Fast only | 9 | 9 | 1 | 0 | 0 | yes | fast | $0.0028 |
| board_015 | Fast only | 7 | 6 | 2 | 1 | 0 | yes | fast | $0.0019 |
| board_016 | Fast only | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0014 |
| board_017 | Fast only | 8 | 7 | 0 | 1 | 0 | yes | fast | $0.0029 |
| board_018 | Fast only | 7 | 7 | 1 | 0 | 0 | yes | fast | $0.0022 |
| board_019 | Fast only | 9 | 9 | 1 | 0 | 0 | yes | fast | $0.0030 |
| board_020 | Fast only | 4 | 3 | 1 | 1 | 0 | yes | fast | $0.0013 |
| board_021 | Fast only | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0015 |
| board_022 | Fast only | 8 | 8 | 0 | 0 | 0 | yes | fast | $0.0016 |
| board_023 | Fast only | 5 | 4 | 1 | 1 | 0 | yes | fast | $0.0015 |
| board_024 | Fast only | 7 | 7 | 0 | 0 | 0 | yes | fast | $0.0013 |
| board_025 | Fast only | 9 | 9 | 1 | 0 | 0 | yes | fast | $0.0020 |
| board_026 | Fast only | 4 | 3 | 0 | 1 | 0 | yes | fast | $0.0014 |
| board_027 | Fast only | 5 | 4 | 0 | 1 | 0 | yes | fast | $0.0021 |
| board_028 | Fast only | 9 | 7 | 1 | 2 | 0 | yes | fast | $0.0029 |
| board_029 | Fast only | 16 | 15 | 0 | 1 | 0 | yes | fast | $0.0037 |
| board_030 | Fast only | 11 | 11 | 0 | 0 | 0 | yes | fast | $0.0034 |
| board_031 | Fast only | 5 | 5 | 0 | 0 | 0 | yes | fast | $0.0017 |
| board_032 | Fast only | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0012 |
| board_033 | Fast only | 4 | 4 | 1 | 0 | 0 | yes | fast | $0.0022 |
| board_034 | Fast only | 16 | 15 | 0 | 1 | 0 | yes | fast | $0.0049 |
| board_035 | Fast only | 15 | 15 | 1 | 0 | 0 | yes | fast | $0.0041 |
| board_036 | Fast only | 8 | 8 | 1 | 0 | 0 | yes | fast | $0.0020 |
| board_037 | Fast only | 15 | 14 | 0 | 1 | 0 | yes | fast | $0.0036 |
| board_038 | Fast only | 7 | 5 | 0 | 2 | 0 | yes | fast | $0.0023 |
| board_039 | Fast only | 3 | 3 | 1 | 0 | 0 | no | fast | $0.0042 |
| board_040 | Fast only | 16 | 16 | 0 | 0 | 0 | yes | fast | $0.0039 |
| board_041 | Fast only | 2 | 2 | 0 | 0 | 0 | yes | fast | $0.0014 |
| board_042 | Fast only | 6 | 6 | 0 | 0 | 0 | yes | fast | $0.0031 |
| board_043 | Fast only | 9 | 9 | 0 | 0 | 0 | yes | fast | $0.0024 |
| board_044 | Fast only | 5 | 5 | 1 | 0 | 0 | yes | fast | $0.0028 |
| board_045 | Fast only | 4 | 4 | 1 | 0 | 0 | yes | fast | $0.0020 |
| board_046 | Fast only | 3 | 3 | 1 | 0 | 0 | yes | fast | $0.0014 |
| board_047 | Fast only | 4 | 4 | 0 | 0 | 0 | yes | fast | $0.0020 |
| board_048 | Fast only | 4 | 4 | 1 | 0 | 0 | yes | fast | $0.0024 |
| board_049 | Fast only | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0013 |
| sample_board_2026-11 | Strong only | 25 | 25 | 4 | 0 | 0 | yes | strong | $0.2385 |
| board_000 | Strong only | 6 | 6 | 1 | 0 | 0 | yes | strong | $0.0533 |
| board_005 | Strong only | 6 | 6 | 0 | 0 | 0 | yes | strong | $0.0768 |
| board_010 | Strong only | 4 | 4 | 1 | 0 | 0 | yes | strong | $0.0665 |
| board_015 | Strong only | 7 | 6 | 2 | 1 | 0 | yes | strong | $0.0604 |
| board_020 | Strong only | 4 | 3 | 1 | 1 | 0 | yes | strong | $0.0400 |
| board_025 | Strong only | 9 | 9 | 1 | 0 | 0 | yes | strong | $0.0686 |
| board_030 | Strong only | 11 | 10 | 0 | 1 | 0 | yes | strong | $0.0879 |
| board_035 | Strong only | 15 | 15 | 1 | 0 | 0 | yes | strong | $0.1221 |
| board_040 | Strong only | 16 | 16 | 0 | 0 | 0 | yes | strong | $0.1180 |
| board_045 | Strong only | 4 | 4 | 1 | 0 | 0 | yes | strong | $0.0521 |
| sample_board_2026-11 | Two-tier | 25 | 25 | 4 | 0 | 0 | yes | strong | $0.2464 |
| board_000 | Two-tier | 6 | 6 | 1 | 0 | 0 | yes | strong | $0.0552 |
| board_001 | Two-tier | 5 | 4 | 1 | 1 | 0 | yes | fast | $0.0019 |
| board_002 | Two-tier | 3 | 3 | 1 | 0 | 0 | yes | strong | $0.0662 |
| board_003 | Two-tier | 6 | 6 | 0 | 0 | 0 | yes | fast | $0.0021 |
| board_004 | Two-tier | 7 | 7 | 0 | 0 | 0 | yes | fast | $0.0026 |
| board_005 | Two-tier | 6 | 6 | 0 | 0 | 0 | yes | fast | $0.0024 |
| board_006 | Two-tier | 8 | 8 | 0 | 0 | 0 | yes | fast | $0.0015 |
| board_007 | Two-tier | 4 | 3 | 1 | 1 | 0 | yes | strong | $0.0481 |
| board_008 | Two-tier | 11 | 10 | 1 | 1 | 0 | no | fast | $0.0061 |
| board_009 | Two-tier | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0017 |
| board_010 | Two-tier | 4 | 4 | 1 | 0 | 0 | yes | strong | $0.0690 |
| board_011 | Two-tier | 11 | 11 | 1 | 0 | 0 | yes | strong | $0.0994 |
| board_012 | Two-tier | 13 | 12 | 1 | 1 | 0 | yes | strong | $0.1056 |
| board_013 | Two-tier | 5 | 4 | 0 | 1 | 0 | yes | fast | $0.0018 |
| board_014 | Two-tier | 9 | 9 | 1 | 0 | 0 | yes | strong | $0.0903 |
| board_015 | Two-tier | 7 | 6 | 2 | 1 | 0 | yes | fast | $0.0019 |
| board_016 | Two-tier | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0014 |
| board_017 | Two-tier | 8 | 7 | 0 | 1 | 0 | yes | fast | $0.0029 |
| board_018 | Two-tier | 7 | 7 | 1 | 0 | 0 | yes | fast | $0.0022 |
| board_019 | Two-tier | 9 | 9 | 1 | 0 | 0 | yes | fast | $0.0030 |
| board_020 | Two-tier | 4 | 3 | 1 | 1 | 0 | yes | strong | $0.0412 |
| board_021 | Two-tier | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0015 |
| board_022 | Two-tier | 8 | 8 | 0 | 0 | 0 | yes | fast | $0.0016 |
| board_023 | Two-tier | 5 | 4 | 1 | 1 | 0 | yes | fast | $0.0015 |
| board_024 | Two-tier | 7 | 7 | 0 | 0 | 0 | yes | fast | $0.0013 |
| board_025 | Two-tier | 9 | 9 | 1 | 0 | 0 | yes | fast | $0.0020 |
| board_026 | Two-tier | 4 | 3 | 1 | 1 | 0 | yes | strong | $0.0486 |
| board_027 | Two-tier | 5 | 4 | 0 | 1 | 0 | yes | fast | $0.0021 |
| board_028 | Two-tier | 9 | 7 | 1 | 2 | 0 | yes | fast | $0.0029 |
| board_029 | Two-tier | 16 | 15 | 0 | 1 | 0 | yes | fast | $0.0037 |
| board_030 | Two-tier | 11 | 10 | 0 | 1 | 0 | yes | strong | $0.0913 |
| board_031 | Two-tier | 5 | 5 | 0 | 0 | 0 | yes | fast | $0.0017 |
| board_032 | Two-tier | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0012 |
| board_033 | Two-tier | 4 | 4 | 1 | 0 | 0 | yes | fast | $0.0022 |
| board_034 | Two-tier | 16 | 15 | 0 | 1 | 0 | yes | fast | $0.0049 |
| board_035 | Two-tier | 15 | 15 | 1 | 0 | 0 | yes | fast | $0.0041 |
| board_036 | Two-tier | 8 | 8 | 1 | 0 | 0 | yes | fast | $0.0020 |
| board_037 | Two-tier | 15 | 14 | 0 | 1 | 0 | yes | fast | $0.0036 |
| board_038 | Two-tier | 7 | 5 | 0 | 2 | 0 | yes | fast | $0.0023 |
| board_039 | Two-tier | 3 | 3 | 0 | 0 | 0 | yes | strong | $0.1092 |
| board_040 | Two-tier | 16 | 16 | 0 | 0 | 0 | yes | fast | $0.0039 |
| board_041 | Two-tier | 2 | 2 | 0 | 0 | 0 | yes | fast | $0.0014 |
| board_042 | Two-tier | 6 | 6 | 0 | 0 | 0 | yes | fast | $0.0031 |
| board_043 | Two-tier | 9 | 9 | 0 | 0 | 0 | yes | strong | $0.0692 |
| board_044 | Two-tier | 5 | 5 | 1 | 0 | 0 | yes | fast | $0.0028 |
| board_045 | Two-tier | 4 | 4 | 1 | 0 | 0 | yes | strong | $0.0541 |
| board_046 | Two-tier | 3 | 3 | 1 | 0 | 0 | yes | strong | $0.0392 |
| board_047 | Two-tier | 4 | 4 | 0 | 0 | 0 | yes | strong | $0.0615 |
| board_048 | Two-tier | 4 | 4 | 1 | 0 | 0 | yes | fast | $0.0024 |
| board_049 | Two-tier | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0013 |


## Findings (first live run)

Recorded by the `eval-live` workflow ([run 47969753254](https://github.com/mosmith3asu/llm-real2sim-calendar/actions/runs/47969753254)), first reads batched. Total paid: $0.72.

- **The fast tier is already strong.** Haiku 5.5 alone: F1 0.935, 99.7% of found events on the right date, all dates anchored on 49 of 51 boards, $0.0025 per board.
- **Opus alone is not more accurate on these boards.** On its 11 boards it reaches F1 0.933 (higher recall, lower precision) at about 36x the cost.
- **Escalations came only from the tagged-items trigger.** No board failed the date check after the one retry. 16 of 51 boards (31%) went to Opus because more than 20% of their events were tagged `[?]`/`[!]`. Two-tier F1 is 0.937, about the same as Haiku alone, at about 11x its cost per board.
- **The sample photo meets the Phase 3 date bar in two-tier mode.** All 70 dates were anchored, and 25 of 25 events landed on the right date after escalation. Haiku alone put one event on the wrong date.
- **Both models over-tag.** Tag precision is 0.21-0.29 with recall 1.00: every item that deserved `[?]`/`[!]` got one, but most tagged items were clear in the truth. That over-tagging is what drives the escalations.
- **Time accuracy is 75-80%.** This needs a per-item look at the recordings: time text read wrong, or AM/PM rule cases.

### Cost consequence for the live loop

The sample board escalates on every read (21% tagged, just over the 20% threshold), so one live read of the real board costs about **$0.25**. The $10 monthly budget then covers about 40 reads a month. Fast-only reads cost $0.008 each, so the same budget covers about 1,250.
