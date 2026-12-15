---
id: estimate-model-v2
title: Estimate model v2 - session base plus per-requirement increments, and preparation cost in actual
status: locked
version: 1
locked_at: 2026-12-15
locked_at_time: 2026-12-15T05:00:33+01:00
branch: feat/estimate-model-v2
locked_hash: e5f7d97b92448d1a
---

# Estimate model v2: session base + per-requirement increments; preparation in actual

## Goal
The first three real builds (macOS, Claude Code, Opus 5.5) came in at 4–8% of the P50 estimate: CLI todo app ($6.56 → $0.54, 5 requirements), weather CLI ($16.56 → $0.72, 8 requirements), CSV export in Launch Risk Radar ($10.74 → $0.44, 9 requirements). Two causes. First, the estimate priced every requirement as if it were a separate piece of work, with its own cost of reading code and building context, while the agent builds all requirements in one session and pays that cost once. Second, `actual` started at the lock, so reading the code while the spec was written was not counted, which made the build in an existing repository look cheaper than a new project.

This change makes the estimate a session base plus a small increment per requirement, sets the default figures from those three builds, and makes `actual` report preparation (from the start of the spec to the lock) and build separately, comparing their sum with the estimate.

Supersedes, in `specs/budgeted-build.md`: the arithmetic of REQ-004/REQ-005 (per-requirement sums only) and the start of the measurement window in REQ-010.

## Non-goals
- Changing how size classes are assigned (still one model call).
- Estimating agents other than Claude Code.
- Splitting actual cost per requirement.
- Measuring preparation for specs written without `new` or `draft` (no start time to measure from).

## Requirements
- REQ-001: The estimate is a session base plus one increment per requirement.
  - The calibration table has, per agent, a `base` with P50 and P90 tokens by type, and `sizes` with P50 and P90 increments by type.
  - The total P50 is the base P50 plus the sum of the requirement P50 increments; the same for P90.
  - The report shows the base as its own row before the requirements, and the JSON has a `base` entry.
  - A table without `base` (schema 1) is still read, with a base of zero.
- REQ-002: The bundled default figures come from the three real builds and say so.
  - With the default table, the three builds' sizes give a P50 within a factor of two of their measured cost.
  - The table's note names the builds it was derived from, the model, and that larger repositories are not yet represented.
  - P90 is at least 2.5 × P50 for the base and every size.
- REQ-003: `draft` and `new` record when work on the spec started.
  - The frontmatter gets `started_at_time` (ISO 8601 with time zone); `lock` keeps it.
  - It is not part of the requirements hash.
- REQ-004: `actual` reports preparation and build separately and compares their sum with the estimate.
  - Preparation: Claude Code sessions in the repository (and its worktrees), on any branch, from `started_at_time` to `locked_at_time`.
  - Build: unchanged (spec branch, from the lock to the last commit on it, or `--until`).
  - The ratio to the estimate uses preparation + build.
  - Without `started_at_time`, preparation is reported as not measured, with the reason, and the ratio uses the build alone.
- REQ-005: Calibration uses preparation + build.
  - A history entry stores the total tokens and dollars, and preparation and build dollars separately.
  - The personal table scales the base and the increments by the same per-token-type factors.
- REQ-006: Default overhead figures for review and check come from the real runs.
  - Review: $1.10 (one run); check: $0.35 (average of four runs).

## Open questions
- Larger repositories: the base is likely higher where the agent reads more code. Revisit when builds in larger repositories are in the history.
- Whether the base should depend on repository size, measured cheaply (for example tracked lines), is still open.
