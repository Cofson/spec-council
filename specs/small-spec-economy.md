---
id: small-spec-economy
title: Small-spec economy - free re-estimates, skip review and a one-model check for small specs
status: locked
version: 1
started_at_time: 2026-12-15T17:45:00+01:00
locked_at: 2026-12-15
locked_at_time: 2026-12-15T17:44:58+01:00
branch: feat/small-spec-economy
locked_hash: 3504b2f676b3b593
---

# Small-spec economy: free re-estimates, skip review and a one-model check for small specs

## Goal
In the five measured builds, spec-council's own calls often cost more than the build: the wc-like script took $0.14 to build and about $0.60 in draft, review, estimate and check; one review alone cost $1.09. The three-reviewer council is worth it for specs with real risk, but for a small spec (a few dollars of work or less) it is most of the bill.

This change makes small specs cheap to run through spec-council: an estimate on the locked spec reuses the size classes of the draft's estimate (no second model call), small specs are flagged with concrete advice, the build skill skips the review for them by default, and `check --mode auto` runs a single cheaper reviewer for small specs and the full council for the rest.

## Non-goals
- Changing the council for specs that are not small.
- Removing the review or check; the user can always ask for the full council.
- Changing the build agent's model.

## Requirements
- REQ-001: An estimate reuses size classes when the requirements have not changed.
  - If a saved estimate of the same spec has the same requirements hash (for example the draft before locking) and the same agent, `estimate` reuses its size classes and reasons without a model call.
  - The report says which saved estimate the classes came from, and the cost of the estimate is $0.00.
  - `--resize` forces a new model call.
- REQ-002: Small specs are flagged.
  - A spec is small when its estimated P50 total is below the threshold: $1.00 by default, `[economy] small_below` in the config.
  - The estimate report and JSON say whether the spec is small and give the advice: skip the review, and run the check with `--mode auto` (one reviewer), with the expected saving based on the overhead figures.
- REQ-003: `check --mode auto` picks the reviewers from the estimate.
  - With a saved estimate for the spec's current version that marks it small, auto runs the single-model check; otherwise, and without a saved estimate, it runs the council.
  - The report's first line on stderr and the Markdown report say which mode ran and why.
- REQ-004: The single-model check is cheaper by default.
  - The built-in default config has a `[check]` section using Claude Code's Sonnet model (`provider = "claude-cli"`, `model = "sonnet"`), used only in single mode.
  - A project config with its own `[check]` or without one behaves as before.
- REQ-005: The build skill uses this flow.
  - After the open questions, it estimates the draft and tells the user whether the spec is small.
  - For a small spec it skips the review unless the user asks for it; otherwise it offers the review as before.
  - After locking it estimates again (sizes are reused, so it is free), asks for approval, and runs the check with `--mode auto`.
  - The check skill uses `--mode auto` unless the user asks for a mode.

## Open questions
- None.
