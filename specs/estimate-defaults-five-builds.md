---
id: estimate-defaults-five-builds
title: Estimate defaults from five builds, and flag history entries without preparation
status: locked
version: 1
started_at_time: 2026-12-15T17:16:00+01:00
locked_at: 2026-12-15
locked_at_time: 2026-12-15T17:17:26+01:00
branch: feat/estimate-defaults-five-builds
locked_hash: 81b8e13b058f7963
---

# Estimate defaults from five builds; flag history entries without preparation

## Goal
Five real builds are now measured (macOS, Claude Code, Opus 5.5). The 0.7.0 defaults stay within ±24% on them, but a leave-one-out comparison of four models shows where the remaining error comes from: XS and S requirements cost almost nothing on top of the session, while M requirements add about $0.10 each. "Base + increment per M requirement" had the smallest leave-one-out error (20%), against 41% for size-weighted increments and 56% for a fixed price. This change sets the defaults accordingly.

Three of the five history entries were measured before 0.7.0 and have no preparation cost, while preparation was 21% and 69% of the two that have it. A personal table fitted on that mix runs low. This change records which entries are complete and fits the personal table on complete entries once there are enough of them.

## Non-goals
- A repository-size factor (one larger-repository build is not enough data; cache writes there were 1.8× the estimate).
- Separate estimates for preparation and build.
- Changing P90 = 2.5 × P50 (required by `estimate-model-v2` REQ-002; revisit with more data).

## Requirements
- REQ-001: The bundled defaults are base + increments derived from the five builds.
  - Base P50 is about $0.46 on claude-opus-5-5; increments P50 are about XS $0.005, S $0.01, M $0.10, with L and XL extrapolated from M.
  - Token mix per entry follows the average mix of the five builds.
  - For each of the five builds, the default P50 is within 25% of its measured cost.
  - The table note names the five builds, the model, how the figures were chosen, and that L, XL and larger repositories are not represented.
- REQ-002: History entries say whether preparation was measured.
  - New entries store `complete: true` when preparation was measured and `false` otherwise.
  - Entries without the field are complete only if they have a numeric `prep_usd`.
- REQ-003: The personal table prefers complete entries.
  - With at least five complete entries, only complete entries are used.
  - Otherwise all entries are used, and the table records how many lack preparation.
  - The estimate label then says so, for example "calibrated on 5 of your builds (3 without preparation, may run low)", and so does the calibration message.

## Open questions
- None.
