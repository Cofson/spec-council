---
id: budgeted-build
title: Budgeted build - plain English to spec, token estimate, build, actual cost
status: locked
version: 1
locked_at: 2026-12-14
locked_at_time: 2026-12-14T21:21:01+01:00
branch: spec/budgeted-build
locked_hash: 4fdf866fd4e6570e
---

# Budgeted build: plain English → spec → token estimate → build → actual cost

## Goal
Developers and small teams who build with coding agents start work without knowing what it will cost in tokens, and only find out afterwards (or never). This MVP lets a user describe an app or feature in plain English, get a spec, see a **token and cost estimate per requirement before any code is written**, see what their own past spending says about where they waste money, build it with Claude Code, and then see **estimated vs actual** cost. Each finished build makes the next estimate more accurate.

Product statement: *before an AI builds your app, you know what it will build and what it will cost you in tokens, estimated from how you actually spend.*

The MVP lives in `spec-council` and uses `noetivus` as the source of actual spend data. Claude Code is the only build agent in the MVP; the design must not block adding others (Codex, Gemini CLI, Copilot, Grok) later.

## Current state vs target (gap analysis, 2026-12-14)

Based on `cofson/spec-council` at `f061840` (v0.5.0) and `cofson/noetivus` at `de6d27c` (1.0.0-beta.48).

| Step | spec-council today | noetivus today | Gap this spec closes |
|---|---|---|---|
| 1. Plain English → spec | `new` writes an empty template; the `/spec-council:new` skill relies on Claude Code to fill it. No CLI or MCP generation. | — | `draft` command, MCP tool, skill update (REQ-001…REQ-003) |
| Spec hardening | `lint`, multi-round adversarial `review` with editor, `lock` with version + requirements hash. | — | `lock` must also record a timestamp and the git branch (REQ-009) |
| Architecture | `implement` skill makes a REQ → files plan, but does not store it. | — | Not in MVP (see Non-goals) |
| 2a. Build cost estimate | Reports the cost of its **own** review/check calls (`usage`), not of building. | — | `estimate` command with ranges and a calibration table (REQ-004…REQ-007) |
| 2b. Diagnosis of past spend | — | Local transcript report: cost by model/cache/tool/session, recommendations with upper-bound savings, before/after `--compare`, team `--merge`. | Pull the user's top findings into the estimate (REQ-008) |
| 3. Build with chosen agent | `implement` skill for Claude Code; MCP server exposes spec tools to Cursor/Codex, but no implement flow there. | — | Branch convention + one end-to-end `build` skill for Claude Code (REQ-012, REQ-013) |
| Compliance after build | `check` (council vote per requirement, scope creep) with a basic and hard benchmark. | — | None. Reused as-is. |
| Actual cost of the build | — | Costs per session, but no filter by repository or branch, and `--since` takes a date only. | Filters in noetivus (separate spec `noetivus/specs/session-filters.md`) + `actual` command here (REQ-010) |
| Estimate vs actual learning loop | — | `--compare` measures before/after a habit change, not estimate accuracy. | `actual --calibrate` and personal calibration (REQ-011) |
| Other build agents | Review providers already support Anthropic, OpenAI, Gemini, Claude CLI. | Experimental `observe-session` script reads Codex sessions. | Later. REQ-014 keeps the door open. |

Summary: steps 1, hardening and compliance mostly exist. The new product value is **2a (estimate)**, **actual cost** and the **loop between them**; that is where most of this spec's work is.

## Non-goals
- Building apps without Claude Code in the MVP (Codex, Gemini CLI, Copilot, Grok come later).
- A stored architecture/design document or several architecture variants with prices. Planned for v2; see Open questions.
- Estimating the running cost of the finished app (hosting, API calls it makes). Only the cost of building it.
- Live budget warnings during a Claude Code session (hooks, statusline). Planned in noetivus v2.
- Per-requirement actual cost. The MVP reports actual cost per spec; estimates stay per requirement.
- A web UI or hosted service. CLI, Claude Code plugin skills and MCP only.
- Sending transcripts, prompts or code anywhere. All spend data stays on the user's machine.
- Negotiated prices or invoice reconciliation. List prices only, as noetivus already does.

## Requirements

### Step 1: plain English → spec
- REQ-001: `spec-council draft "<description>"` (or `--from FILE`) turns a plain-English description into a spec in the existing format, using the configured editor provider.
  - The written spec passes `spec-council lint` with zero errors.
  - Every requirement has a stable `REQ-NNN` ID and at least one acceptance criterion.
  - The spec has a Goal, a Non-goals section with at least one item, and an Open questions section.
  - Anything the description leaves ambiguous is written under Open questions, not decided by the model.
  - Output goes to `specs/<slug>.md` with `status: draft`, `version: 0`; an existing file is not overwritten unless `--force` is passed.
  - The run prints its own cost in the same format as `check` and `review`.
- REQ-002: The `/spec-council:new` skill uses `draft` when the user gives a description, then shows the user the open questions before anything else.
  - Given a one-paragraph description, the skill produces a linted spec and lists its open questions without asking more than one question first.
- REQ-003: The MCP server exposes `spec_draft` with the same behaviour and the same path restrictions as the existing tools.
  - `spec_draft` refuses paths outside the project root and unknown arguments, like the other tools.

### Step 2a: token estimate before building
- REQ-004: `spec-council estimate <spec>` prints, for every requirement, a size class (XS, S, M, L, XL) with a one-line reason, a token range and a dollar range for building it with Claude Code.
  - Every requirement in the spec appears exactly once in the output.
  - Each row shows a P50 and a P90 figure for tokens and for dollars; a single point estimate is never shown alone.
  - A total row shows the sum of the P50 values and the sum of the P90 values.
  - The model and price date used for dollars are shown (prices from noetivus' built-in table if available, otherwise a bundled copy with its date).
  - The run prints its own cost.
- REQ-005: Size classes are assigned by one model call; token and dollar figures are computed deterministically from the classes through a calibration table.
  - Running `estimate` twice with the same classes produces identical numbers.
  - The calibration table is a JSON file (`.spec-council/calibration.json`, falling back to a bundled default) that a user can read and edit.
  - When the default table is used, every estimate is labelled "uncalibrated: based on default figures, not your history".
- REQ-006: The estimate also shows the expected overhead of spec-council itself (review and check runs) for this spec.
  - The overhead row uses the average of past `usage` records in `runs/` if there are any, otherwise a bundled default, and says which.
- REQ-007: Every estimate is saved to `runs/estimates/<id>-v<version>.json`, including the spec's requirements hash.
  - `estimate --json` prints the same content to stdout.
  - An estimate of a draft spec is marked "draft: the spec can still change"; an estimate of a locked spec records the lock hash.

### Step 2b: diagnosis of past spending
- REQ-008: If noetivus is available, `estimate` adds a "Your spending" section with the user's top three noetivus recommendations for the last 30 days, and what each could save on this build as an upper bound.
  - The noetivus location is found from `--noetivus PATH`, the `NOETIVUS_PATH` environment variable or `noetivus` on PATH, in that order.
  - Savings are labelled "upper bound", as noetivus labels them.
  - If noetivus is missing or fails, the estimate still completes and says in one line that the section was skipped and why.

### Step 3: build, then measure
- REQ-009: `spec-council lock` additionally records `locked_at_time` (ISO 8601 with time zone) and `branch` (the current git branch) in the frontmatter.
  - Neither field is part of the requirements hash, so existing locks stay valid.
  - Locking outside a git repository records `branch: none` and still succeeds.
- REQ-010: `spec-council actual <spec>` reports the actual Claude Code cost of building a locked spec: sessions in this repository on the spec's branch, from `locked_at_time` until now (or `--until`).
  - It calls noetivus with the repository and branch filters from `noetivus/specs/session-filters.md` and reads its JSON output.
  - Output: number of sessions, tokens by type, dollar cost at list price, and the saved estimate's P50/P90 next to it, with the ratio actual / P50.
  - It warns when a matching session also ran before the lock time or on another branch, since its cost may belong partly to other work.
  - It refuses to run on a spec that is not locked, with a one-line explanation.
- REQ-011: `spec-council actual <spec> --calibrate` adds the result to the calibration history and recomputes the personal calibration.
  - The history stores only size classes, token totals and dollar totals; no prompts, code or file names.
  - Once five or more specs are in the history, `estimate` uses the personal table and labels it "calibrated on N of your builds"; below five it keeps the default and says how many more are needed.
  - Calibrating the same spec version twice replaces the earlier entry instead of counting it twice.
- REQ-012: The `/spec-council:implement` skill works on a dedicated branch named `spec/<id>` (creating it if needed), so actual cost can be attributed to the spec.
  - If the user is on another branch with uncommitted work, the skill asks before switching.
- REQ-013: A `/spec-council:build` skill runs the whole flow for Claude Code: draft → show open questions → (optional) review → estimate → user approves the estimate → lock → implement → check → actual.
  - The skill stops and waits for the user after showing the estimate; nothing is implemented without that approval.
  - At the end it shows the check summary and the estimate-vs-actual line, and offers `--calibrate`.
  - It never pushes, opens pull requests or adds AI attribution to commits.

### Keeping later agents possible
- REQ-014: Estimates and actuals carry an `agent` field (`claude-code` in the MVP), and the calibration table is keyed by agent.
  - An estimate for an agent with no table says so instead of reusing Claude Code's figures silently.

## Open questions
- Default size-class figures: **decided for the MVP.** `calibration-default.json` holds hand-set priors (P90 = 2.5 × P50), labelled "uncalibrated" in every estimate. Replace them with figures derived from real noetivus data (the three testers, `docs/real-run.md`) once available; `actual --calibrate` replaces them per user after five builds.
- Repository size in the estimate: **not done.** Size classes are judged from the requirement text only. Still open whether and how to add a repository-size factor without reading the code.
- Five builds as the threshold for personal calibration: **kept** (`MIN_PERSONAL_BUILDS`). Revisit with real data.
- Worktrees: **yes.** `actual` passes the repository root and every `git worktree list` path to noetivus as `--cwd`.
- Order in REQ-013: the build skill locks the spec (on `spec/<id>`) **before** the estimate, not after approval. An estimate is saved per spec version, and locking bumps the version, so estimating a draft and locking afterwards would leave `actual` without a matching estimate. Approval still comes before any code. Consider rewording REQ-013 in the next version of this spec.
- Product naming: does this ship as spec-council, or under the Noetivus name with spec-council and noetivus as its parts? **Open.**
- v2: architecture variants (2–3 designs, each with its own estimate) or live budget warnings first? **Open.**
