---
id: budget-guard
title: Budget guard - approved budget, live tracking, re-forecast and stop during a Claude Code build
status: draft
version: 0
started_at_time: 2026-12-15T17:26:00+01:00
---

# Budget guard: approved budget, live tracking, re-forecast and stop during a build

## Goal
An estimate before the build is useful, but no estimate made in advance can be exact: the same spec built twice will not cost the same, and five measured builds put the honest error at about ±20%. What a user can be given instead is control: the build stays within a budget they approved, they see the spend while it happens, the forecast improves as requirements are finished, and the agent stops cleanly near the limit instead of running past it.

This adds a budget to a locked spec, a Claude Code hook that tracks spend against it during the build, a re-forecast after each finished requirement, warnings to the user and the agent, and a clean stop with a handoff note at the limit. The guarantee is "at most the budget plus one model turn", and the guard aims below the limit by a margin of one recent turn.

## Non-goals
- Billing limits at Anthropic or in the user's account. The guard acts inside Claude Code sessions only.
- Agents other than Claude Code.
- Sessions outside the repository or on another branch; they are not part of the build (same rule as `actual`).
- Guarding spec-council's own reviewer calls (they run in their own folder; `check` and `review` already report their cost).
- Choosing or switching models automatically.

## Requirements
- REQ-001: A locked spec can have an approved budget.
  - `spec-council budget <spec> --set <usd>` stores the budget for the current spec version in `runs/budgets/<id>-v<version>.json`, with the time it was set.
  - `--set p50` and `--set p90` take the figure from the saved estimate for that version; without a saved estimate they fail with a one-line reason.
  - `spec-council budget <spec>` prints the budget, the spend so far, the forecast and the state (ok, warned, stopped).
  - `--raise <usd>` increases the budget and records the change; a budget is never lowered below the spend so far.
  - The `/spec-council:build` skill asks the user for the budget at the estimate approval step (default: P90) and sets it before implementing.
- REQ-002: Spend is tracked live from the current session.
  - `spec-council guard install` adds a `PostToolBatch` hook and a status line command to the project's `.claude/settings.local.json`; `spec-council guard uninstall` removes only what it added.
  - The hook reads the session transcript from the hook input (`transcript_path`) incrementally, from the last position it read, and counts only messages on the spec branch in the repository after the lock, priced like `actual`.
  - Spend from other sessions on the same build (same repository, branch and window) is added from a small state file updated by each session's hook.
  - The hook finishes in under 300 ms for a 10 MB transcript after the first read, and does nothing when no budget is set for the checked-out spec branch.
- REQ-003: The user and the agent see the budget state.
  - The status line shows spent / budget and the forecast, for example `budget $0.31 / $1.10 · forecast $0.74`.
  - At 50% and at 80% of the budget, the hook adds a short note for the agent (`additionalContext`): the spend, the budget, and at 80% an instruction to finish and commit the current requirement before starting another.
  - Each warning is given once per level per build, and is written to the budget file.
- REQ-004: The forecast is updated after each finished requirement.
  - A requirement counts as finished when a commit on the spec branch names its ID (as `/spec-council:implement` already does).
  - Forecast = spend so far + the estimate of the unfinished requirements, scaled by the ratio of actual to estimated cost of the finished ones (no scaling until one is finished).
  - When the forecast exceeds the budget, the agent gets a note naming the unfinished requirements and their estimated cost, and the user sees it in the status line.
- REQ-005: The build stops cleanly before the budget is exceeded.
  - The stop point is the budget minus a margin equal to the average cost of the last three model turns of the build.
  - When spend passes the stop point, the `PostToolBatch` hook stops the loop and the agent is told to commit what is working, not to start new work, and to write `runs/handoff/<id>-v<version>.md`: finished requirements, unfinished requirements, the state of the code, and the command to continue.
  - After a stop, further tool calls in sessions on that build are blocked by a `PreToolUse` hook until the user raises the budget, except `git status`, `git diff`, `git add`, `git commit` and writing the handoff file.
  - Final spend is at most the budget plus one model turn; the budget file records the overshoot or the remaining amount.
- REQ-006: `actual` reports the budget.
  - The report shows the approved budget, raises, warnings, whether and when the build was stopped, and final spend against the budget.
  - Calibration history entries record whether the build was stopped, and stopped builds are not used for the personal table (they did not finish the spec).

## Open questions
- Should the 50% and 80% levels be configurable per project, or fixed?
- Should a stop also cover subagents started by the build session (their transcripts are separate files)?
- Is the status line enough on the user's side, or should the 80% warning also show as a `systemMessage`?
