---
id: budget-guard
title: Budget guard - approved budget, live tracking, re-forecast and stop during a Claude Code build
status: locked
version: 2
started_at_time: 2026-12-15T17:26:00+01:00
locked_at: 2026-12-15
locked_at_time: 2026-12-15T20:29:52+01:00
branch: spec/budget-guard
locked_hash: 9f2ea7cbd21837d0
---

# Budget guard: approved budget, live tracking, re-forecast and stop during a build

## Goal
An estimate before the build is useful, but no estimate made in advance can be exact: the same spec built twice will not cost the same, and five measured builds put the honest error at about ±20%. What a user can be given instead is control: the build stays within a budget they approved, they see the spend while it happens, the forecast improves as requirements are finished, and the agent stops cleanly near the limit instead of running past it.

This adds a budget to a locked spec, Claude Code hooks that track spend against it during the build, a re-forecast after each finished requirement, warnings to the user and the agent, and a clean stop with a handoff note at the limit. The guarantee is "at most the budget plus one model turn" (one per agent still running, when the build uses subagents), and the guard aims below the limit by a margin of one recent turn. It covers the build up to the stop; turns the user starts with a new prompt after the stop are reported separately.

The guard protects against mistakes and simple bypasses. It is not a sandbox: an agent with Bash access can reach the guard's files indirectly.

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
  - `--raise <usd>` increases the budget by that amount. A further `--set` replaces it. Both are recorded; a `--set` below the spend so far fails with a one-line reason.
  - Amounts must be finite numbers greater than zero. The spec `id` must match `[a-z0-9-]+`, because it is used in file names.
  - After a change, the 50% and 80% warnings are re-armed for levels above the current spend. A stop is cleared only if the new stop point (REQ-005) is above the current spend; otherwise the command prints the smallest raise that would clear it.
  - The `/spec-council:build` skill asks the user for the budget at the estimate approval step (default: P90) and sets it before implementing.
  - If the guard is not installed, `--set` prints a warning, and `/spec-council:build` offers to install it before implementing.
- REQ-002: Spend is tracked live from the current session.
  - `spec-council guard install` adds `PostToolBatch`, `PreToolUse`, `Stop` and `SubagentStop` hooks and a status line command to the project's `.claude/settings.local.json`; `spec-council guard uninstall` removes only what it added. Repeating either changes nothing further.
  - If a status line is already in effect (project or user settings), the guard's command runs it and appends the budget text; uninstall restores the previous local value.
  - The `PostToolBatch`, `Stop` and `SubagentStop` hooks update the spend. The hook reads the session transcript from the hook input (`transcript_path`) incrementally, from the last position it read, and counts only messages on the spec branch in the repository after the lock, priced like `actual`.
  - Subagents started by a build session count towards the budget: their transcripts (separate files) are read the same way, and messages are deduplicated by message ID, keeping the record with the highest cost.
  - Spend from other sessions on the same build (same repository, branch and window) is added from small state files, one per session, next to the budget file. Updates take a file lock and replace the file atomically, so parallel hooks lose no spend and give each warning and the stop once.
  - The hook finishes in under 300 ms for a 10 MB transcript after the first read, and does nothing when no budget is set for the checked-out spec branch.
- REQ-003: The user and the agent see the budget state.
  - The status line shows spent / budget and the forecast, for example `budget $0.31 / $1.10 · forecast $0.74`.
  - At 50% and at 80% of the budget (fixed levels, not configurable), the hook adds a short note for the agent (`additionalContext`): the spend, the budget, and at 80% an instruction to finish and commit the current requirement before starting another.
  - At 80% the hook also shows the user one message (`systemMessage`) with the spend, the budget and the forecast.
  - Each warning is given once per level per build, unless a budget change re-arms it, and is written to the budget file.
- REQ-004: The forecast is updated after each finished requirement.
  - A requirement counts as finished when a commit on the spec branch after the lock has the trailer `Spec-Finished:` with its ID (several IDs separated by commas). `/spec-council:implement` adds it to the commit that completes a requirement; merely naming an ID does not count.
  - Forecast = spend so far + the estimate of the unfinished requirements, scaled by the ratio of actual to estimated cost of the finished ones (no scaling until one is finished, or while their estimates add up to zero). Estimates are the P50 figures.
  - The estimate's one-off session base is part of the comparison, because the spend includes that shared cost: until a requirement is finished it is added to the estimate still to come, and afterwards it is added to the estimated cost of the finished requirements in the ratio.
  - The actual cost of the finished requirements is all build spend up to the latest finishing commit. Spend since then is subtracted from the scaled estimate of the first unfinished requirement, with a floor of zero, so work in progress is not counted twice.
  - Without a saved estimate there is no forecast: it is shown as `n/a` and no over-budget note is given. Tracking, warnings and the stop still work.
  - When the forecast exceeds the budget, the agent gets a note naming the unfinished requirements and their estimated cost, and the user sees it in the status line. The note is given at most once per finished requirement or budget change.
- REQ-005: The build stops cleanly before the budget is exceeded.
  - The stop point is the budget minus a margin equal to the average cost of the last three model turns of the build, across its agents (or of the available turns, if fewer).
  - When spend passes the stop point, the `PostToolBatch` hook itself writes `runs/handoff/<id>-v<version>.md`, without a model call, and then stops the loop with a message to the user naming the handoff file and the command to raise the budget.
  - The handoff lists finished requirements (with their commits), unfinished requirements (with their estimated cost), uncommitted files, the spend and budget, and the command to continue. The hook does not commit or change the user's code. File names and commit subjects are stripped of control characters and quoted.
  - After a stop, further tool calls in sessions on that build, including their subagents, are blocked by a `PreToolUse` hook until the user raises the budget, except `git status`, `git diff`, `git add` and `git commit`. A blocked call also ends that agent's loop, so other running agents stop at their next hook event and cannot retry.
  - The exception applies only to a single simple command: no chaining, pipes, substitution, redirection, newlines, or options before the subcommand. `git diff --output` and `--ext-diff` are blocked. Anything that does not parse is blocked.
  - Final spend is at most the budget plus one model turn per agent running at the moment of the stop; the budget file records the overshoot or the remaining amount, and spend after the stop separately.
- REQ-006: `actual` reports the budget.
  - The report shows the approved budget, raises, warnings, whether and when the build was stopped, and final spend against the budget.
  - Calibration history entries record whether the build was stopped and whether all requirements were finished. A stopped build that did not finish is not used for the personal table; one that was raised and then finished is. Entries without these fields are used as before.
- REQ-007: Tracking failures are visible and do not count as zero spend.
  - A corrupt or unreadable budget file, a missing budget file while session state exists, or an unreadable or malformed transcript means "tracking unavailable", not "no budget". An incomplete last line, or a transcript that does not exist yet, is not a failure.
  - While tracking is unavailable, the status line says so, the user gets one `systemMessage` with the reason, and tool calls are blocked as after a stop until it is fixed, the user runs `--set` again (which rebuilds the state from the readable transcript lines), or the guard is uninstalled.
  - A corrupt session state file is rebuilt from the transcripts. Messages from a model with no known price are priced at the highest known rate, and the user is told once.
  - If the handoff cannot be written, the build still stops and the message gives the reason. If the `PreToolUse` hook fails internally, it blocks the call.
- REQ-008: Only the user changes the budget or disables the guard.
  - The first `--set` by the agent for a spec version needs the user's confirmation through the `PreToolUse` hook, showing the literal amount; the agent cannot use `p50` or `p90`.
  - Once a budget is set, the `PreToolUse` hook denies the agent `budget --set` and `--raise`, `guard uninstall`, and edits, writes or Bash commands that name the budget or state files or the project's `.claude/settings.local.json`. The denial tells the agent to ask the user, who runs the command in their own terminal.

## Acceptance criteria
Checked by tests on fixture transcripts and repositories.
- Spend from a main transcript and its subagents, with repeated messages, equals the figure from `actual` (REQ-002).
- Parallel hooks lose no spend, and give each warning and the stop once (REQ-002, REQ-003).
- Install, repeated install and uninstall leave unrelated settings unchanged and restore an existing status line (REQ-002).
- The 300 ms limit is met for a 10 MB transcript with up to 1 MB newly appended; the machine is recorded (REQ-002).
- The forecast matches hand-calculated values with no, one and several finished requirements, with work in progress, and without an estimate (REQ-004).
- Passing the stop point writes the handoff and ends the loop of every running agent at its next hook event (REQ-005).
- After a stop, the four git commands work; `git status; ls`, `git add . && npm test`, `git commit -m "$(ls)"`, `git diff --output=x` and `git -C dir status` are blocked (REQ-005).
- A raise that is too small leaves the build stopped; a sufficient one lets it continue and re-arms the right warnings (REQ-001).
- Zero, negative, NaN and infinite amounts, and a `--set` below the spend, are rejected (REQ-001).
- A stopped and later finished build is used for calibration; an unfinished one is not (REQ-006).
- Each failure in REQ-007 gives the specified result and never counts as zero spend.
- Agent attempts to change the budget, uninstall the guard or edit its files are denied; the first `--set` asks for confirmation (REQ-008).

## Known limitations
- A session that leaves the spec branch, and subagents in worktrees on other branches, are not tracked or stopped while there.
- Deleting both the budget and the state files, or replacing the budget file through git, is not detected.
- There is no command to close a build. The guard applies on the spec branch until it is uninstalled.
- Model calls that Claude Code does not write to the transcripts are not counted.

## Decisions
- The 50% and 80% levels are fixed.
- Budget and stop cover subagents.
- The 80% warning is also shown as a `systemMessage`.
- The hook writes the handoff, because the agent has no turn left once the loop is stopped.
- `--raise` takes an increment, not a new total.
- The forecast includes the session base of the estimate. Without it, a build exactly on estimate would be forecast far too high after its first requirement.
- When tracking is unavailable, tool calls are blocked rather than letting the build run untracked.
