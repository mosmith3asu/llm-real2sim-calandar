# Eval: extract_v2 on 2026-12-08

- Prompt: `extract_v2` (digest `2ab4781d820c`)
- Fast tier: `claude-haiku-5-5`, effort `medium`
- Strong tier: `claude-opus-5-5`, effort `high`
- Escalation threshold: more than 20% of events tagged
- Boards: 1 real, 50 synthetic; repeats: 1
- Responses: live calls, recorded
- Paid in this run: $0.1457 (replayed calls are free)

## Summary

Events are compared after the item rules (what would land in the calendar). Cost per board is at standard prices from the recorded `usage`, so modes compare fairly even when calls were replayed or batched.

| Mode | Boards read | F1 | Precision | Recall | Date accuracy | All dates anchored | Title similarity | Time accuracy | Tag precision / recall | Escalated | Cost per board | Latency per board |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Fast only | 51/51 | 0.966 | 0.986 | 0.946 | 99.7% | 51/51 | 99.4 | 89.4% | 0.71 / 0.63 | - | $0.0024 | 0.0 s |
| Strong only | 11/11 | 0.972 | 0.972 | 0.972 | 100.0% | 11/11 | 99.5 | 95.8% | 0.50 / 0.75 | - | $0.0872 | 0.0 s |
| Two-tier | 51/51 | 0.969 | 0.989 | 0.949 | 100.0% | 51/51 | 99.4 | 90.6% | 0.69 / 0.61 | 7.8% | $0.0069 | 0.7 s |

## Escalations

- `board_014`: 22% of events tagged [?] or [!] (threshold 20%)
- `board_020`: 33% of events tagged [?] or [!] (threshold 20%)
- `board_026`: 33% of events tagged [?] or [!] (threshold 20%)
- `board_045`: 25% of events tagged [?] or [!] (threshold 20%)

## Per board

| Board | Mode | Events (truth) | TP | FP | FN | Wrong date | All dates anchored | Tier used | Cost |
|---|---|---|---|---|---|---|---|---|---|
| sample_board_2026-11 | Fast only | 25 | 25 | 1 | 0 | 0 | yes | fast | $0.0084 |
| board_000 | Fast only | 6 | 6 | 1 | 0 | 0 | yes | fast | $0.0020 |
| board_001 | Fast only | 5 | 4 | 1 | 1 | 0 | yes | fast | $0.0019 |
| board_002 | Fast only | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0012 |
| board_003 | Fast only | 6 | 6 | 0 | 0 | 0 | yes | fast | $0.0017 |
| board_004 | Fast only | 7 | 7 | 0 | 0 | 0 | yes | fast | $0.0018 |
| board_005 | Fast only | 6 | 6 | 0 | 0 | 0 | yes | fast | $0.0024 |
| board_006 | Fast only | 8 | 8 | 0 | 0 | 0 | yes | fast | $0.0015 |
| board_007 | Fast only | 4 | 3 | 0 | 1 | 0 | yes | fast | $0.0016 |
| board_008 | Fast only | 11 | 10 | 0 | 1 | 0 | yes | fast | $0.0024 |
| board_009 | Fast only | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0016 |
| board_010 | Fast only | 4 | 4 | 0 | 0 | 0 | yes | fast | $0.0023 |
| board_011 | Fast only | 11 | 11 | 0 | 0 | 0 | yes | fast | $0.0032 |
| board_012 | Fast only | 13 | 12 | 0 | 1 | 0 | yes | fast | $0.0034 |
| board_013 | Fast only | 5 | 4 | 0 | 1 | 0 | yes | fast | $0.0018 |
| board_014 | Fast only | 9 | 9 | 0 | 0 | 0 | yes | fast | $0.0028 |
| board_015 | Fast only | 7 | 6 | 1 | 1 | 0 | yes | fast | $0.0017 |
| board_016 | Fast only | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0016 |
| board_017 | Fast only | 8 | 7 | 0 | 1 | 0 | yes | fast | $0.0027 |
| board_018 | Fast only | 7 | 7 | 0 | 0 | 0 | yes | fast | $0.0020 |
| board_019 | Fast only | 9 | 9 | 0 | 0 | 0 | yes | fast | $0.0028 |
| board_020 | Fast only | 4 | 3 | 0 | 1 | 0 | yes | fast | $0.0014 |
| board_021 | Fast only | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0014 |
| board_022 | Fast only | 8 | 8 | 0 | 0 | 0 | yes | fast | $0.0018 |
| board_023 | Fast only | 5 | 4 | 0 | 1 | 0 | yes | fast | $0.0016 |
| board_024 | Fast only | 7 | 7 | 0 | 0 | 0 | yes | fast | $0.0013 |
| board_025 | Fast only | 9 | 9 | 0 | 0 | 0 | yes | fast | $0.0021 |
| board_026 | Fast only | 4 | 3 | 0 | 1 | 0 | yes | fast | $0.0013 |
| board_027 | Fast only | 5 | 4 | 0 | 1 | 0 | yes | fast | $0.0022 |
| board_028 | Fast only | 9 | 7 | 0 | 2 | 0 | yes | fast | $0.0030 |
| board_029 | Fast only | 16 | 15 | 0 | 1 | 0 | yes | fast | $0.0040 |
| board_030 | Fast only | 11 | 10 | 0 | 1 | 0 | yes | fast | $0.0034 |
| board_031 | Fast only | 5 | 5 | 0 | 0 | 0 | yes | fast | $0.0018 |
| board_032 | Fast only | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0014 |
| board_033 | Fast only | 4 | 4 | 0 | 0 | 0 | yes | fast | $0.0021 |
| board_034 | Fast only | 16 | 15 | 0 | 1 | 0 | yes | fast | $0.0053 |
| board_035 | Fast only | 15 | 15 | 0 | 0 | 0 | yes | fast | $0.0041 |
| board_036 | Fast only | 8 | 8 | 0 | 0 | 0 | yes | fast | $0.0022 |
| board_037 | Fast only | 15 | 14 | 0 | 1 | 0 | yes | fast | $0.0032 |
| board_038 | Fast only | 7 | 5 | 0 | 2 | 0 | yes | fast | $0.0025 |
| board_039 | Fast only | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0016 |
| board_040 | Fast only | 16 | 16 | 0 | 0 | 0 | yes | fast | $0.0043 |
| board_041 | Fast only | 2 | 2 | 0 | 0 | 0 | yes | fast | $0.0015 |
| board_042 | Fast only | 6 | 6 | 0 | 0 | 0 | yes | fast | $0.0031 |
| board_043 | Fast only | 9 | 9 | 0 | 0 | 0 | yes | fast | $0.0023 |
| board_044 | Fast only | 5 | 5 | 0 | 0 | 0 | yes | fast | $0.0029 |
| board_045 | Fast only | 4 | 3 | 1 | 1 | 1 | yes | fast | $0.0020 |
| board_046 | Fast only | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0012 |
| board_047 | Fast only | 4 | 4 | 0 | 0 | 0 | yes | fast | $0.0020 |
| board_048 | Fast only | 4 | 4 | 0 | 0 | 0 | yes | fast | $0.0023 |
| board_049 | Fast only | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0023 |
| sample_board_2026-11 | Strong only | 25 | 25 | 1 | 0 | 0 | yes | strong | $0.2406 |
| board_000 | Strong only | 6 | 6 | 1 | 0 | 0 | yes | strong | $0.0549 |
| board_005 | Strong only | 6 | 6 | 0 | 0 | 0 | yes | strong | $0.0786 |
| board_010 | Strong only | 4 | 4 | 0 | 0 | 0 | yes | strong | $0.0648 |
| board_015 | Strong only | 7 | 6 | 1 | 1 | 0 | yes | strong | $0.0488 |
| board_020 | Strong only | 4 | 3 | 0 | 1 | 0 | yes | strong | $0.0322 |
| board_025 | Strong only | 9 | 9 | 0 | 0 | 0 | yes | strong | $0.0680 |
| board_030 | Strong only | 11 | 10 | 0 | 1 | 0 | yes | strong | $0.0867 |
| board_035 | Strong only | 15 | 15 | 0 | 0 | 0 | yes | strong | $0.1169 |
| board_040 | Strong only | 16 | 16 | 0 | 0 | 0 | yes | strong | $0.1172 |
| board_045 | Strong only | 4 | 4 | 0 | 0 | 0 | yes | strong | $0.0501 |
| sample_board_2026-11 | Two-tier | 25 | 25 | 1 | 0 | 0 | yes | fast | $0.0084 |
| board_000 | Two-tier | 6 | 6 | 1 | 0 | 0 | yes | fast | $0.0020 |
| board_001 | Two-tier | 5 | 4 | 1 | 1 | 0 | yes | fast | $0.0019 |
| board_002 | Two-tier | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0012 |
| board_003 | Two-tier | 6 | 6 | 0 | 0 | 0 | yes | fast | $0.0017 |
| board_004 | Two-tier | 7 | 7 | 0 | 0 | 0 | yes | fast | $0.0018 |
| board_005 | Two-tier | 6 | 6 | 0 | 0 | 0 | yes | fast | $0.0024 |
| board_006 | Two-tier | 8 | 8 | 0 | 0 | 0 | yes | fast | $0.0015 |
| board_007 | Two-tier | 4 | 3 | 0 | 1 | 0 | yes | fast | $0.0016 |
| board_008 | Two-tier | 11 | 10 | 0 | 1 | 0 | yes | fast | $0.0024 |
| board_009 | Two-tier | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0016 |
| board_010 | Two-tier | 4 | 4 | 0 | 0 | 0 | yes | fast | $0.0023 |
| board_011 | Two-tier | 11 | 11 | 0 | 0 | 0 | yes | fast | $0.0032 |
| board_012 | Two-tier | 13 | 12 | 0 | 1 | 0 | yes | fast | $0.0034 |
| board_013 | Two-tier | 5 | 4 | 0 | 1 | 0 | yes | fast | $0.0018 |
| board_014 | Two-tier | 9 | 9 | 0 | 0 | 0 | yes | strong | $0.1169 |
| board_015 | Two-tier | 7 | 6 | 1 | 1 | 0 | yes | fast | $0.0017 |
| board_016 | Two-tier | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0016 |
| board_017 | Two-tier | 8 | 7 | 0 | 1 | 0 | yes | fast | $0.0027 |
| board_018 | Two-tier | 7 | 7 | 0 | 0 | 0 | yes | fast | $0.0020 |
| board_019 | Two-tier | 9 | 9 | 0 | 0 | 0 | yes | fast | $0.0028 |
| board_020 | Two-tier | 4 | 3 | 0 | 1 | 0 | yes | strong | $0.0336 |
| board_021 | Two-tier | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0014 |
| board_022 | Two-tier | 8 | 8 | 0 | 0 | 0 | yes | fast | $0.0018 |
| board_023 | Two-tier | 5 | 4 | 0 | 1 | 0 | yes | fast | $0.0016 |
| board_024 | Two-tier | 7 | 7 | 0 | 0 | 0 | yes | fast | $0.0013 |
| board_025 | Two-tier | 9 | 9 | 0 | 0 | 0 | yes | fast | $0.0021 |
| board_026 | Two-tier | 4 | 3 | 0 | 1 | 0 | yes | strong | $0.0329 |
| board_027 | Two-tier | 5 | 4 | 0 | 1 | 0 | yes | fast | $0.0022 |
| board_028 | Two-tier | 9 | 7 | 0 | 2 | 0 | yes | fast | $0.0030 |
| board_029 | Two-tier | 16 | 15 | 0 | 1 | 0 | yes | fast | $0.0040 |
| board_030 | Two-tier | 11 | 10 | 0 | 1 | 0 | yes | fast | $0.0034 |
| board_031 | Two-tier | 5 | 5 | 0 | 0 | 0 | yes | fast | $0.0018 |
| board_032 | Two-tier | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0014 |
| board_033 | Two-tier | 4 | 4 | 0 | 0 | 0 | yes | fast | $0.0021 |
| board_034 | Two-tier | 16 | 15 | 0 | 1 | 0 | yes | fast | $0.0053 |
| board_035 | Two-tier | 15 | 15 | 0 | 0 | 0 | yes | fast | $0.0041 |
| board_036 | Two-tier | 8 | 8 | 0 | 0 | 0 | yes | fast | $0.0022 |
| board_037 | Two-tier | 15 | 14 | 0 | 1 | 0 | yes | fast | $0.0032 |
| board_038 | Two-tier | 7 | 5 | 0 | 2 | 0 | yes | fast | $0.0025 |
| board_039 | Two-tier | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0016 |
| board_040 | Two-tier | 16 | 16 | 0 | 0 | 0 | yes | fast | $0.0043 |
| board_041 | Two-tier | 2 | 2 | 0 | 0 | 0 | yes | fast | $0.0015 |
| board_042 | Two-tier | 6 | 6 | 0 | 0 | 0 | yes | fast | $0.0031 |
| board_043 | Two-tier | 9 | 9 | 0 | 0 | 0 | yes | fast | $0.0023 |
| board_044 | Two-tier | 5 | 5 | 0 | 0 | 0 | yes | fast | $0.0029 |
| board_045 | Two-tier | 4 | 4 | 0 | 0 | 0 | yes | strong | $0.0520 |
| board_046 | Two-tier | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0012 |
| board_047 | Two-tier | 4 | 4 | 0 | 0 | 0 | yes | fast | $0.0020 |
| board_048 | Two-tier | 4 | 4 | 0 | 0 | 0 | yes | fast | $0.0023 |
| board_049 | Two-tier | 3 | 3 | 0 | 0 | 0 | yes | fast | $0.0023 |

## Item details: Fast only

### sample_board_2026-11

- over-tagged `[?] Zoolights Preview` on 2026-11-04: model's legibility or confidence; read `Zoolights Preview` (uncertain, confidence 0.70, time text None-None, am/pm written False)
- span of `In San Diego`: ends 2026-12-26, want 2026-12-27; read `In San Diego` (clear, confidence 0.80, time text None-None, am/pm written False)
- time of `unreadable` on 2026-12-25: got 09:25:00-20:45:00, want 05:25:00-08:45:00; read `9:25 AM - 8:45 PM` (unreadable, confidence 0.50, time text '9:25 AM'-'8:45 PM', am/pm written True)
- extra `[?] Rehearsal` on 2026-11-14 (raw `* Rehearsal`, pink marker)

### board_000

- time of `Payday` on 2026-03-29: got all day, want 18:45:00-19:00:00; read `Payday` (clear, confidence 0.90, time text None-None, am/pm written False)
- extra `[!] Unreadable Event` on 2026-03-29 (raw `645-7`, brown marker)

### board_001

- extra `Taxes due` on 2027-06-09 (raw `Taxec due`, red marker)
- missed `unreadable item` on 2027-06-17

### board_004

- time of `Plumber` on 2028-09-14: got 09:00:00-10:00:00, want 01:00:00-02:00:00; read `9am Plumber` (clear, confidence 0.85, time text '9am'-None, am/pm written True)

### board_007

- missed `unreadable item` on 2026-04-03

### board_008

- missed `unreadable item` on 2027-01-12

### board_011

- span of `Beach trip`: ends 2028-08-15, want 2028-08-14; read `Beach trip` (clear, confidence 0.90, time text None-None, am/pm written False)

### board_012

- span of `Camping trip`: ends 2028-01-09, want 2028-01-08; read `Camping trip` (clear, confidence 0.90, time text None-None, am/pm written False)
- missed `unreadable item` on 2027-12-20

### board_013

- missed `unreadable item` on 2027-01-28

### board_015

- extra `Dinner w/ Sam` on 2026-03-26 (raw `Dinner w/ Sam`, orange marker)
- missed `unreadable item` on 2026-03-23

### board_017

- missed `unreadable item` on 2027-09-10

### board_020

- missed `unreadable item` on 2027-06-17

### board_023

- missed `unreadable item` on 2026-02-02

### board_026

- over-tagged `[?] Field trip` on 2028-06-05: model's legibility or confidence; read `10PM Field ... r p` (uncertain, confidence 0.60, time text '10PM'-None, am/pm written True)
- missed `unreadable item` on 2028-06-10

### board_027

- missed `unreadable item` on 2027-03-14

### board_028

- missed `unreadable item` on 2026-12-20
- missed `unreadable item` on 2026-12-22

### board_029

- missed `unreadable item` on 2027-08-27

### board_030

- over-tagged `[?] Team offsite` on 2027-04-01: model's legibility or confidence; read `Team offsite` (uncertain, confidence 0.70, time text None-None, am/pm written False)
- missed `unreadable item` on 2027-04-06

### board_034

- time of `Water plants` on 2026-03-18: got all day, want 08:45:00-09:00:00; read `Water plants` (uncertain, confidence 0.60, time text None-None, am/pm written False)
- time of `Dinner w/ Sam` on 2026-04-17: got all day, want 13:30:00-14:00:00; read `Go-2 Dinner w/ Sam` (uncertain, confidence 0.60, time text None-None, am/pm written False)
- time of `Garage sale` on 2026-04-15: got all day, want 02:45:00-03:45:00; read `Sam garage sale` (uncertain, confidence 0.60, time text None-None, am/pm written False)
- missed `unreadable item` on 2026-04-10

### board_037

- time of `Family photos` on 2028-12-13: got all day, want 13:00:00-14:00:00; read `1-2 Family photos` (clear, confidence 0.95, time text None-None, am/pm written False)
- time of `Mom's bday` on 2028-12-03: got all day, want 12:00:00-13:00:00; read `12-1 Mom's bday` (clear, confidence 0.90, time text None-None, am/pm written False)
- missed `unreadable item` on 2028-11-20

### board_038

- over-tagged `[?] Doctor` on 2026-08-11: model's legibility or confidence; read `945 Doctor` (uncertain, confidence 0.70, time text '945'-None, am/pm written False)
- missed `unreadable item` on 2026-08-28
- missed `unreadable item` on 2026-09-04

### board_040

- over-tagged `[?] Car inspection` on 2027-05-30: model's legibility or confidence; read `2am Car inspection` (uncertain, confidence 0.60, time text '2am'-None, am/pm written True)

### board_045

- time of `Water plants` on 2027-09-28: got all day, want 17:00:00-18:00:00; read `Soo water plants` (uncertain, confidence 0.50, time text None-None, am/pm written False)
- extra `Yoga` on 2027-09-24 (raw `Yoga`, purple marker, boxed)
- missed `Yoga` on 2027-09-25

## Item details: Strong only

### sample_board_2026-11

- over-tagged `[?] order Brennan Present` on 2026-11-20: model's legibility or confidence; read `order Drennan Present` (uncertain, confidence 0.65, time text None-None, am/pm written False)
- over-tagged `[?] Host the gals` on 2026-12-13: model's legibility or confidence; read `Host the gals` (uncertain, confidence 0.55, time text None-None, am/pm written False)
- span of `Josh Wedding & Rehearsal`: ends 2026-11-15, want 2026-11-14; read `Josh Wedding` (clear, confidence 0.80, time text None-None, am/pm written False)
- extra `Rehearsal` on 2026-11-14 (raw `*Rehearsal`, pink marker)

### board_000

- over-tagged `[?] Visit Aunt Liz` on 2026-03-25: model's legibility or confidence; read `Visit Aunt Liz` (clear, confidence 0.60, time text None-None, am/pm written False)
- time of `Payday` on 2026-03-29: got all day, want 18:45:00-19:00:00; read `Payday` (clear, confidence 0.90, time text None-None, am/pm written False)
- extra `[!] Unreadable Event` on 2026-03-29 (raw `645-7`, orange marker)

### board_015

- extra `Dinner w/ Sam` on 2026-03-26 (raw `Dinner w/ Sam`, orange marker)
- missed `unreadable item` on 2026-03-23

### board_020

- missed `unreadable item` on 2027-06-17

### board_030

- missed `unreadable item` on 2027-04-06

## Item details: Two-tier

### sample_board_2026-11

- over-tagged `[?] Zoolights Preview` on 2026-11-04: model's legibility or confidence; read `Zoolights Preview` (uncertain, confidence 0.70, time text None-None, am/pm written False)
- span of `In San Diego`: ends 2026-12-26, want 2026-12-27; read `In San Diego` (clear, confidence 0.80, time text None-None, am/pm written False)
- time of `unreadable` on 2026-12-25: got 09:25:00-20:45:00, want 05:25:00-08:45:00; read `9:25 AM - 8:45 PM` (unreadable, confidence 0.50, time text '9:25 AM'-'8:45 PM', am/pm written True)
- extra `[?] Rehearsal` on 2026-11-14 (raw `* Rehearsal`, pink marker)

### board_000

- time of `Payday` on 2026-03-29: got all day, want 18:45:00-19:00:00; read `Payday` (clear, confidence 0.90, time text None-None, am/pm written False)
- extra `[!] Unreadable Event` on 2026-03-29 (raw `645-7`, brown marker)

### board_001

- extra `Taxes due` on 2027-06-09 (raw `Taxec due`, red marker)
- missed `unreadable item` on 2027-06-17

### board_004

- time of `Plumber` on 2028-09-14: got 09:00:00-10:00:00, want 01:00:00-02:00:00; read `9am Plumber` (clear, confidence 0.85, time text '9am'-None, am/pm written True)

### board_007

- missed `unreadable item` on 2026-04-03

### board_008

- missed `unreadable item` on 2027-01-12

### board_011

- span of `Beach trip`: ends 2028-08-15, want 2028-08-14; read `Beach trip` (clear, confidence 0.90, time text None-None, am/pm written False)

### board_012

- span of `Camping trip`: ends 2028-01-09, want 2028-01-08; read `Camping trip` (clear, confidence 0.90, time text None-None, am/pm written False)
- missed `unreadable item` on 2027-12-20

### board_013

- missed `unreadable item` on 2027-01-28

### board_015

- extra `Dinner w/ Sam` on 2026-03-26 (raw `Dinner w/ Sam`, orange marker)
- missed `unreadable item` on 2026-03-23

### board_017

- missed `unreadable item` on 2027-09-10

### board_020

- missed `unreadable item` on 2027-06-17

### board_023

- missed `unreadable item` on 2026-02-02

### board_026

- over-tagged `[?] Field trip` on 2028-06-05: model's legibility or confidence; read `10PM Field r p` (uncertain, confidence 0.65, time text '10PM'-None, am/pm written True)
- missed `unreadable item` on 2028-06-10

### board_027

- missed `unreadable item` on 2027-03-14

### board_028

- missed `unreadable item` on 2026-12-20
- missed `unreadable item` on 2026-12-22

### board_029

- missed `unreadable item` on 2027-08-27

### board_030

- over-tagged `[?] Team offsite` on 2027-04-01: model's legibility or confidence; read `Team offsite` (uncertain, confidence 0.70, time text None-None, am/pm written False)
- missed `unreadable item` on 2027-04-06

### board_034

- time of `Water plants` on 2026-03-18: got all day, want 08:45:00-09:00:00; read `Water plants` (uncertain, confidence 0.60, time text None-None, am/pm written False)
- time of `Dinner w/ Sam` on 2026-04-17: got all day, want 13:30:00-14:00:00; read `Go-2 Dinner w/ Sam` (uncertain, confidence 0.60, time text None-None, am/pm written False)
- time of `Garage sale` on 2026-04-15: got all day, want 02:45:00-03:45:00; read `Sam garage sale` (uncertain, confidence 0.60, time text None-None, am/pm written False)
- missed `unreadable item` on 2026-04-10

### board_037

- time of `Family photos` on 2028-12-13: got all day, want 13:00:00-14:00:00; read `1-2 Family photos` (clear, confidence 0.95, time text None-None, am/pm written False)
- time of `Mom's bday` on 2028-12-03: got all day, want 12:00:00-13:00:00; read `12-1 Mom's bday` (clear, confidence 0.90, time text None-None, am/pm written False)
- missed `unreadable item` on 2028-11-20

### board_038

- over-tagged `[?] Doctor` on 2026-08-11: model's legibility or confidence; read `945 Doctor` (uncertain, confidence 0.70, time text '945'-None, am/pm written False)
- missed `unreadable item` on 2026-08-28
- missed `unreadable item` on 2026-09-04

### board_040

- over-tagged `[?] Car inspection` on 2027-05-30: model's legibility or confidence; read `2am Car inspection` (uncertain, confidence 0.60, time text '2am'-None, am/pm written True)

## Findings (v1 → v2)

Run [47978855497](https://github.com/mosmith3asu/llm-real2sim-calendar/actions/runs/47978855497), same 51 boards as the v1 run, paid $0.1457.

| | v1 (first run) | v1 rescored after the time fix | v2 |
|---|---|---|---|
| Fast F1 | 0.935 | 0.935 | 0.966 |
| Two-tier F1 | 0.937 | 0.937 | 0.969 |
| Fast time accuracy | 78.8% | 91.8% | 89.4% |
| Fast tag precision / recall | 0.29 / 1.00 | 0.65 / 0.76 | 0.71 / 0.63 |
| Escalated | 31% | 25.5% | 7.8% |
| Two-tier cost per board | $0.0271 | $0.0224 | $0.0069 |
| Sample board (real) | escalates every read, about $0.25 | escalates | 25/25 found, no escalation, about $0.008 |

- **Time parsing fix (code, not prompt).** `rules.parse_time` now reads `530`, `1045`, `230am`, `6oo` and `7:3O`. That alone moved fast time accuracy from 78.8% to 91.8% on the v1 recordings. The small drop to 89.4% under v2 is new model reads, not the parser.
- **Prompt v2 tags less and reads more.** Holiday labels are judged by lettering and placement instead of colour, faint erased traces become non-event marks, and bars are followed to where the line stops. Fast precision went from about 0.95 to 0.986 and the sample board's false "Veteran's Day"/erased items stopped forcing escalation.
- **Escalation threshold stays at 20%.** Only four boards escalate now (22%, 25%, 33%, 33% tagged). Opus fixed one of them: on board_045 it found the item Haiku put on the wrong date (4/4 instead of 3/4). On board_014, 020 and 026 it changed nothing, and board_014 alone cost $0.117. A threshold of 25% (escalate above 25%) would skip board_014 and board_045, saving about $0.003 per board but losing the one board Opus fixed. The data does not support a change, so spec M2 is unchanged.
- **Monthly cost.** With the noon re-read and a few edits a day, about 120 reads a month at $0.0069 is roughly $0.85, well inside the $10 budget.
- **Still open.** 19 of the 20 missed items are the synthetic "scribble" items that should become `[!] Unreadable Event`. v1 missed 18 of them too, so this is not a v2 regression: the model files a dense scribble as a non-event mark. That lowers tag recall (0.63). It needs its own look, ideally with a real photo of a scribbled-out entry, before another prompt change.
