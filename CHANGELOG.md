# Changelog

All notable changes to spec-council. Versions follow [semantic versioning](https://semver.org/); the plugin, the Python package and the release tags always carry the same version.

## [0.12.1] - 2026-12-27

### Changed
- Example configurations use current models. `gemini-2.0-flash` has been shut down and `gpt-4o` is being retired.
- Anthropic API calls allow 16,000 output tokens instead of 4,096, because current Claude models think before they answer and that counts toward the limit.

### Added
- SECURITY.md and CONTRIBUTING.md, issue and pull request templates.
- README shows the findings of the documented real run.

### Fixed
- The package metadata uses the current license format, so installs no longer give a deprecation warning.

## [0.12.0] - 2026-12-26

What the Noetivus app needs to take a spec from draft to build, and the removal of spec-council's own dashboard. Spec: `specs/app-flow-support.md`.

### Added
- `answer <spec> --answers FILE [--json]`: folds answers to a draft's open questions into the spec with one model call (two with a repair), keeping its frontmatter and version. (REQ-001)
- `budget --json`: the approved budget, spend, forecast, finished requirements, state and whether the guard is installed. (REQ-002)
- `guard install | uninstall --json` and a new `guard status`. (REQ-003)

### Removed
- `serve` and its web page (`server.py`, `web/`): the web UI lives in the Noetivus app. The data functions stay in `inventory.py` behind `specs`, `show` and `calibration`. (REQ-004)
- The stray `build/lib/` copy of the package from 0.6.0; `build/` and `dist/` are now ignored. (REQ-005)

## [0.11.0] - 2026-12-15

JSON contract for apps built on spec-council. Spec: `specs/json-contract.md`.

### Added
- `docs/json-contract.md`: the public, versioned interface for apps (such as the Noetivus app). Every JSON document has `kind`, `schema_version` (1) and `tool_version`; errors with `--json` come back as `spec-council-error` documents. (REQ-001, REQ-005)
- `draft --json`, with the codes `exists` and `draft_failed`. (REQ-002)
- `lint --json` and `lock --json`. (REQ-003)
- New read commands: `specs`, `show <id or file>` and `calibration`, each with `--json`. (REQ-004)

### Changed
- `estimate --json` and `actual --json` also include `tool_version` and `saved`.
- The data behind the dashboard moved to `inventory.py`, so the JSON commands and the dashboard share it. The dashboard is marked as moving to the Noetivus app.

### Fixed
- File names from titles keep accented letters as their base letter (`praćenje` → `pracenje`, `đ` → `dj`) instead of dropping them (`pra-enje`).

## [0.10.0] - 2026-12-15

Budget guard. Spec: `specs/budget-guard.md`.

### Added
- **`spec-council budget <spec>`**: approve a budget for a locked spec (`--set <usd|p50|p90>`), raise it, or show spend, forecast and state. (REQ-001)
- **`spec-council guard install`**: Claude Code hooks and a status line that track the build's spend live, subagents and parallel sessions included. An existing status line is kept, and `guard uninstall` restores it. (REQ-002, REQ-003)
- **Forecast** after each finished requirement, recognised by the commit trailer `Spec-Finished: REQ-001`, which `/spec-council:implement` now adds. The estimate's session base is part of the comparison. (REQ-004)
- **Clean stop** before the budget is exceeded, with a handoff in `runs/handoff/`; afterwards only plain `git status`, `diff`, `add` and `commit` work until the user raises the budget. (REQ-005)
- **Tracking failures block instead of counting as zero**, and only the user can change the budget or remove the guard. (REQ-007, REQ-008)

### Changed
- `actual` reports the budget: raises, warnings, stops and final spend. Calibration entries record `stopped` and `spec_finished`; a build stopped before it finished is not used for the personal table. (REQ-006)
- `/spec-council:build` asks for the budget together with the approval of the estimate.

## [0.9.0] - 2026-12-15

Web dashboard, phase 1 (read-only). Spec: `specs/web-dashboard.md`.

### Added
- **`spec-council serve`**: a local web page on `127.0.0.1:8765` over the project's specs and spec-council's own files. GET only; no file writes or model calls; warns when `--host` is not a loopback address. (REQ-001)
- **Specs view**: every spec with its stage (draft, locked, estimated, built), sizes, P50/P90, actual cost and actual ÷ P50; specs that cannot be read are listed with the error. (REQ-002)
- **Spec detail**: requirements with size and cost, the session base, the economy advice, and the actual cost split into preparation, build, outside-repository and reviewer spend. (REQ-003)
- **Calibration view**: recorded builds against the P50 the table in use now predicts, error per build, mean absolute error, and a chart. (REQ-004)
- **Spending view**: noetivus over the last 7, 30 or 90 days, loaded on request: cost by token type and model, and recommendations; a missing noetivus is reported in the view. (REQ-005)
- One self-contained HTML page (no outside requests, light and dark), over documented JSON endpoints. (REQ-006)

## [0.8.0] - 2026-12-15

Small-spec economy. Spec: `specs/small-spec-economy.md`.

### Added
- **`estimate` reuses size classes** from a saved estimate with the same requirements hash (for example the draft before locking): no model call, $0.00, and the report says where the classes came from. `--resize` forces a new call. (REQ-001)
- **Small specs are flagged**: P50 under $1.00 (`[economy] small_below`) adds advice to skip the review and run the check in auto mode, with the expected saving, in the report and the JSON (`economy`). (REQ-002)
- **`check --mode auto`**: one reviewer when the saved estimate for the spec's version marks it small, the full council otherwise or without an estimate; stderr and the report say which mode ran and why. (REQ-003)
- The built-in default config has a `[check]` section using Claude Code's Sonnet, used only by single mode. (REQ-004)

### Changed
- `/spec-council:build` estimates the draft right after the open questions, skips the review for small specs unless asked, re-estimates for free after locking, and checks with `--mode auto`; `/spec-council:check` uses `--mode auto` by default. (REQ-005)

Why: in the five measured builds, spec-council's own calls often cost more than the build (wc-like script: $0.14 build, ~$0.60 in spec-council calls; one review alone $1.09).

## [0.7.1] - 2026-12-15

Defaults from five builds. Spec: `specs/estimate-defaults-five-builds.md`.

### Changed
- **New default figures from five real builds** (Opus 5.5, $0.44–$1.02). A leave-one-out comparison of four models (fixed price 56%, per-requirement count 87%, size-weighted 41%, base + per-M 20% worst-case error) showed that XS and S requirements add almost nothing to a build session while M requirements add about $0.10. Base is now about $0.46, XS $0.005, S $0.01, M $0.10; L and XL are extrapolated. All five builds are within 25%; under 0.7.0 the worst was 24% and the error grew with many small requirements. (REQ-001)
- **History entries say whether preparation was measured** (`complete`); older entries count as complete only with a numeric `prep_usd`. (REQ-002)
- **The personal table prefers complete entries**: with five or more, only those are used; otherwise all are used and the label says how many lack preparation ("may run low"). (REQ-003)

## [0.7.0] - 2026-12-15

Estimate model v2, from three real builds (macOS, Claude Code, Opus 5.5). Spec: `specs/estimate-model-v2.md`.

### Changed
- **Estimate = session base + increment per requirement.** The old model priced every requirement as a separate piece of work and came out 12–25× too high: CLI todo app $6.56 → $0.54, weather CLI $16.56 → $0.72, CSV export in Launch Risk Radar $10.74 → $0.44. The agent builds all requirements in one session and pays for setup and reading the code once. The calibration table (schema 2) has a `base` per agent; the report shows it as its own row. Schema-1 tables still work, with a base of zero. (REQ-001)
- **New default figures from those three builds**: the new model gives $0.45, $0.71 and $0.59 for them. L and XL are extrapolated; larger repositories are not represented yet, and the table's note says so. (REQ-002)
- **`actual` measures preparation too**: from `started_at_time` (now written by `draft` and `new`) to the lock, in the repository on any branch, then the build as before. The estimate is compared with preparation + build. Without `started_at_time`, preparation is reported as not measured. (REQ-003, REQ-004)
- Calibration records preparation + build, with both parts stored; the personal table scales the base and the increments by the same factors. (REQ-005)
- Default overhead: review $1.10, check $0.35, from real runs. (REQ-006)

## [0.6.2] - 2026-12-15

From the second real run (CLI todo app: estimate $6.56, actual $0.54).

### Fixed
- **The build window now ends at the last commit on the spec branch**, not when `actual` runs. Running `actual --calibrate` after the build measured again "until now" and added the agent's summary and the chat after the build ($0.54 became $0.61 in the history). `--until now` restores the old behaviour; a date or date-time is passed through. The report says where the window ends and why.
- "Your spending" leaves out recommendations worth $0.00 on this build instead of listing "up to $0.00".

## [0.6.1] - 2026-12-15

Fixes from the first real run of `/spec-council:build` (macOS, Claude Code, Opus 5.5).

### Fixed
- **Builds started outside the repository were not counted.** Claude Code was started in the home folder and reached the project with `cd`; its transcripts carry the home folder, so `actual` reported $0.40 for a full build. `/spec-council:build` and `/spec-council:implement` now check first that Claude Code runs in the repository root (`git rev-parse --show-prefix`) and stop or ask if not.
- **spec-council's own reviewer calls were counted as build cost.** The `claude-cli` provider now runs `claude -p` in `~/.spec-council/reviewer-runs/` (tools are off, so they never needed the project folder). Their cost is still reported by each command, and `actual` lists it separately.

### Added
- `actual` reports what was spent since the lock in other folders, with a warning that a build run from outside the repository is not counted.
- `actual --calibrate` refuses when more was spent outside the repository than inside it since the lock; `--force` overrides when that spend was unrelated work.

## [0.6.0] - 2026-12-14

Budgeted build: plain English to spec, token estimate before building, actual cost after. Spec: `specs/budgeted-build.md`.

### Added
- **`spec-council draft "<description>"`** (and `--from FILE`): writes a spec from plain English with one call to the editor model. The result must lint with zero errors, every requirement needs an acceptance criterion, and Goal, Non-goals (at least one) and Open questions must be there; one repair attempt, otherwise nothing is written and the answer is kept under `runs/`. Undecided points go to Open questions. MCP tool `spec_draft`. (REQ-001, REQ-003)
- **`spec-council estimate <spec>`**: size class per requirement (one model call), then P50/P90 tokens and dollars from a calibration table and list prices. Shows the calibration source, spec-council's own review/check overhead, and, with noetivus, the user's top three spending recommendations scaled to this build as upper bounds. Saved to `runs/estimates/<id>-v<version>.json` with the requirements hash; `--json`, `--model`, `--agent`, `--noetivus`. (REQ-004 to REQ-008, REQ-014)
- **`spec-council actual <spec>`**: the real Claude Code cost of building a locked spec, via noetivus (sessions in the repository and its worktrees, on the spec's branch, since the lock), next to the saved estimate. `--calibrate` records the build; from five builds on, estimates use a personal table. (REQ-010, REQ-011)
- Skills: `/spec-council:build` (the whole flow, stopping for approval after the estimate), `/spec-council:estimate`, `/spec-council:actual`. (REQ-013)
- Offline mock answers for draft and sizing, so the whole flow runs without a model.

### Changed
- `lock` also records `locked_at_time` (with time zone) and `branch`. Neither is part of the requirements hash, so existing locks stay valid. (REQ-009)
- `/spec-council:new` drafts from a description when the user gives one, and shows the open questions first. (REQ-002)
- `/spec-council:implement` works on the spec's own `spec/<id>` branch and asks before switching away from uncommitted work. (REQ-012)

## [0.5.0] - 2026-12-13

### Added
- **Cost reporting.** Every `check`, `review` and `benchmark` reports what it used: model calls, input and output tokens, and the dollar cost when the provider reports it.
  - The `claude-cli` provider now asks Claude Code for JSON output, which includes the cost Claude Code computes. On a subscription that figure is the equivalent API cost, not a charge.
  - The Anthropic, OpenAI and Gemini providers report tokens only.
  - Where it shows up: `check` reports end with "Cost of this check", and the JSON has a `usage` object; `review` prints the cost and writes `usage.json` next to the proposed spec; the benchmark header shows the total.
- **MCP server** (`spec-council mcp`). It exposes `spec_new`, `spec_lint`, `spec_lock`, `spec_check` and `spec_review` to any MCP client, such as Cursor, Codex or Claude Desktop.
  - Standard library only, over stdio.
  - Every path must stay inside the project folder.
  - Unknown arguments are refused.
  - Nothing but protocol messages goes to stdout.
- This changelog.

### Changed
- The `claude-cli` provider raises a clear error when Claude Code returns an error result, such as a rate limit, instead of passing the error text on as a review.

## [0.4.2] - 2026-12-13

### Changed
- **Hard-set answer key corrected after review.** h02 and h06 REQ-001 now accept "partial".
  - In both cases the reviewers' stated reasons showed real defects the key had missed: per-IP keying lets one user exceed their quota, and two concurrent payments with the same idempotency key charge twice.
  - The reasons are recorded in `review_notes` in each case's `expected.json`.
  - The h05 "sort" item stays counted as scope noise.
- The benchmark report shows every reviewer's note, each shortened on its own. Before, only the first reviewer's reasoning was visible.

### Documentation
- README: hard-set results from three identical runs. 94% accuracy against the original key, 100% after review; all 11 planted bugs caught every time.

## [0.4.1] - 2026-12-13

### Added
- The benchmark report quotes the reviewers' votes, notes and evidence for every missed gap, false alarm and noisy out-of-scope item. The JSON results carry them too.

## [0.4.0] - 2026-12-13

### Added
- **Hard benchmark set** (`benchmark --set hard`): 10 cases with subtle, mostly multi-file bugs, and tests that pass despite the bug. Every planted gap is explained in `expected.json` (`why`).
- `benchmark --set basic|hard|all`.

## [0.3.0] - 2026-12-13

### Added
- `spec-council benchmark` and `/spec-council:benchmark`: accuracy of `check` on 10 bundled cases with known answers. It reports accuracy, gap recall, false alarms, scope recall and scope noise.
- `docs/real-run.md`: the first end-to-end run with real models.

### Documentation
- README: first benchmark results (100% on the basic set, twice), and why that set is too easy to be the last word.

## [0.2.6] - 2026-12-13

### Fixed
- Out-of-scope items in the same file that name the same identifier (e.g. `time.monotonic`) are merged, even when worded differently.
- Reports no longer escape `>`, so `->` and `a > b` stay readable. HTML is still blocked.

## [0.2.5] - 2026-12-13

### Fixed
- `check` ignored code committed on the branch whenever any untracked file existed. On a branch it now checks everything since `main`/`master`, committed or not. Repos whose default branch is `master` are supported.

## [0.2.4] - 2026-12-13

### Fixed
- Far fewer duplicate "changes the spec did not ask for": items are merged across reviewers and ranked, and the report shows the top 8 with "N of M reviewers".
- `check` no longer counts its own `runs/` reports as part of the change.
- Reviewers are told where the diff comes from, so they no longer call uncommitted files "committed".

## [0.2.3] - 2026-12-13

### Fixed
- Plugin skills pre-approve the commands they need (`allowed-tools`), so Claude Code no longer asks before every step.
- `/spec-council:implement` does one fix round after the check, then reports, instead of looping.

### Added
- `scripts/spec-council` launcher. It gives a clear message on Python older than 3.11.

## [0.2.2] - 2026-12-13

### Fixed
- `check` picks the change itself when no `--base`/`--diff` is given.
- New files that were never `git add`-ed are included in the check.

### Added
- `check --worktree`.

## [0.2.1] - 2026-12-13

### Fixed
- Plugin install failed on older Claude Code versions (`Unrecognized key: "displayName"`).

## [0.2.0] - 2026-12-12

### Added
- **Spec-first workflow:** `new`, `lint`, `lock`, `check`, plus the ID-aware `review`.
- Spec format with stable requirement IDs (`REQ-001`) and acceptance criteria.
- `check`: per-requirement covered / partial / missing by majority vote, scope-creep detection, Markdown and JSON reports, `--fail-on` for CI.
- `claude-cli` provider and a built-in default config, so no API keys are needed inside Claude Code.
- Claude Code plugin and marketplace, with `new`, `review`, `lock`, `implement` and `check` skills.
- Example GitHub workflow that posts the check as a PR comment.

### Security
- Gemini key moved to a header; provider errors redact keys.
- Report text neutralised (HTML, links, images, @-mentions).
- Option-like git refs refused.
- CI spec path restricted to the repo.

## 0.1.0 - 2026-11-26

### Added
- Multi-agent spec review: configurable reviewer roles, an editor that revises after each round, a proposed spec for human review, Anthropic/OpenAI/Gemini providers and an offline mock.

[0.5.0]: https://github.com/cofson/spec-council/releases/tag/v0.5.0
[0.4.2]: https://github.com/cofson/spec-council/releases/tag/v0.4.2
[0.4.1]: https://github.com/cofson/spec-council/releases/tag/v0.4.1
[0.4.0]: https://github.com/cofson/spec-council/releases/tag/v0.4.0
[0.3.0]: https://github.com/cofson/spec-council/releases/tag/v0.3.0
[0.2.6]: https://github.com/cofson/spec-council/releases/tag/v0.2.6
[0.2.5]: https://github.com/cofson/spec-council/releases/tag/v0.2.5
[0.2.4]: https://github.com/cofson/spec-council/releases/tag/v0.2.4
[0.2.3]: https://github.com/cofson/spec-council/releases/tag/v0.2.3
[0.2.2]: https://github.com/cofson/spec-council/releases/tag/v0.2.2
[0.2.1]: https://github.com/cofson/spec-council/releases/tag/v0.2.1
[0.2.0]: https://github.com/cofson/spec-council/releases/tag/v0.2.0
