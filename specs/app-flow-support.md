---
id: app-flow-support
title: App flow support - answer, budget and guard for the Noetivus app; remove the built-in dashboard
status: locked
version: 1
started_at_time: 2026-12-26T22:36:00+01:00
locked_at: 2026-12-26
locked_at_time: 2026-12-26T22:39:00+01:00
branch: feat/app-flow-support
locked_hash: 85c92f92074cafa2
---

# App flow support: answer, budget and guard for the Noetivus app; remove the built-in dashboard

## Goal
The Noetivus app takes a spec from draft to build in the browser: answer the open questions, lock, estimate, approve a budget, start the build in Claude Code with the budget guard, then measure the cost. spec-council already has JSON for drafting, locking, estimating and measuring. It lacks a way to fold answers into a draft, and JSON for budgets and the guard. With the app in place, spec-council's own dashboard is no longer needed.

## Non-goals
- Starting a build from spec-council; the app drives Claude Code itself.
- Letting the agent change a budget (the guard's rules stay as they are).
- A web UI in spec-council.

## Requirements
- REQ-001: `answer <spec> --answers FILE [--json]` folds answers into a draft.
  - Answers are JSON, as a list of `{question, answer}` or an object of question to answer, from a file or stdin (`-`); every question must be one of the spec's open questions, word for word, and empty answers are skipped.
  - One model call with the config's editor, plus one repair if the result is not a valid spec; the spec keeps its frontmatter and version, answered questions leave Open questions and unanswered ones stay.
  - A locked spec is refused. If the result is still invalid after the repair, the spec file is not changed and the last answer is saved under `runs/`.
  - With `--json`: file, id, status, version, answered, requirements, open questions, attempts and usage; errors use the `draft_failed` code like `draft`.
- REQ-002: `budget --json`.
  - Reading and `--set`/`--raise` print state (`none`, `ok`, `warned`, `stopped`), budget, spend, forecast, finished requirements, branch, start, stop time, whether the guard is installed, and the set/raise message.
  - Unavailable tracking is an error document with `code: "unavailable"`.
- REQ-003: `guard install | uninstall | status --json`.
  - Each prints action, whether the guard is installed afterwards and the repository; install and uninstall also print their message. `status` is new and changes nothing.
- REQ-004: The built-in dashboard is removed.
  - `serve`, `server.py` and the web page are gone; `specs`, `show` and `calibration` keep working from `inventory.py`; the README points to the Noetivus app.
- REQ-005: Repository hygiene.
  - The stray `build/lib/` copy of the package is removed and `build/` and `dist/` are ignored.
  - The JSON contract documents `answer`, `budget` and `guard`; version 0.12.0 everywhere, the directory edition included.

## Open questions
- None.
