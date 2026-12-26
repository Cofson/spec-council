# spec-council

Spec-first workflow for coding agents. Describe what to build in plain English (or write the spec yourself), let several LLM reviewers attack it, lock the approved version, **see what it will cost in tokens before any code is written**, implement against it, check whether the code change actually does what the spec asks and nothing else, then see what the build really cost.

> **The question it answers:** Did we build what we meant, and what will it cost?
>
> Part of a [set of open-source tools](https://github.com/Cofson) for checking the work before you trust it.

**Status:** early (0.x). Estimates are calibrated for Claude Code only; reviews and checks also run from other MCP clients.

```mermaid
flowchart LR
    A[draft: plain English<br/>or new: template] --> B[review: agents critique,<br/>editor proposes revision]
    B --> C[human approves]
    C --> D[lock: version + hash]
    D --> G[estimate: tokens + cost<br/>per requirement, P50/P90]
    G -->|human approves budget| E[implement:<br/>agent references REQ IDs]
    E --> F[check: diff vs spec,<br/>covered / partial / missing]
    F -->|gaps| E
    F --> H[actual: real cost<br/>vs estimate]
    H -->|calibrate| G
```

## Why

Coding agents produce PRs that pass tests but miss what the team meant. The intent lives in a ticket, a chat thread or someone's head; the agent only sees a prompt, and code review looks at the diff, not the intent.

spec-council makes the spec the contract:

- **Before code:** several reviewers with different roles disagree with each other about the spec, which surfaces vague requirements, edge cases and contradictions early. A person makes the final call.
- **After code:** reviewers compare the diff with the locked spec, requirement by requirement, and flag changes nobody asked for.

## Workflow

| Step | Command | What it does |
|---|---|---|
| Draft | `spec-council draft "what to build"` | Spec from a plain-English description; undecided points go to Open questions |
| Write | `spec-council new "Title"` | Template with goal, non-goals, `REQ-001` requirements with acceptance criteria |
| Lint | `spec-council lint specs/x.md` | Duplicate or empty IDs, missing criteria, missing non-goals, lock drift |
| Review | `spec-council review specs/x.md` | Multi-round adversarial review; writes a **proposed** spec for human review |
| Lock | `spec-council lock specs/x.md` | Marks the spec locked, bumps the version, records a hash of the requirements |
| Estimate | `spec-council estimate specs/x.md` | Tokens and cost to build it with Claude Code, per requirement, as P50/P90 ranges |
| Check | `spec-council check specs/x.md` | Per-requirement status for the change, plus scope creep |
| Budget | `spec-council budget specs/x.md --set 1.50` | Approves a budget; with `spec-council guard install`, the build is tracked live and stopped at it |
| Actual | `spec-council actual specs/x.md` | What the build really cost, next to the estimate; `--calibrate` learns from it |
| Benchmark | `spec-council benchmark` | Accuracy of `check` on cases with known answers |
| MCP | `spec-council mcp` | The same tools for Cursor, Codex and other MCP clients |

## Spec format

Plain Markdown. Requirements are bullets that start with an ID; indented bullets under them are acceptance criteria.

```markdown
---
title: API rate limiter
status: draft
version: 0
---

# Spec: API rate limiter

## Non-goals
- Billing for extra requests.

## Requirements
- REQ-001: Each API key gets 100 requests per minute.
  - The 101st request from one key within a minute is rejected.
- REQ-002: When a key goes over the limit, the API returns an error.
  - The response is HTTP 429 with a Retry-After header.
```

IDs stay stable: the review editor never renumbers them, so commits, comments and reports can refer to them. `lock` hashes only the requirements and criteria, so prose edits do not break a lock, but changing a requirement does.

## Check output

```bash
spec-council check examples/rate-limiter-spec.md --diff examples/rate-limiter.diff --config examples/agents.mock.toml
```

> **2/3 covered** · 0 partial · 1 missing · 0 n/a · 1 change(s) outside the spec
>
> | ID | Requirement | Status | Referenced |
> |---|---|---|---|
> | REQ-001 | Each API key gets 100 requests per minute. | ✅ covered | yes |
> | REQ-002 | When a key goes over the limit, the API returns an error. | ✅ covered | yes |
> | REQ-003 | Limits reset every minute. | ❌ missing | — |
>
> **Changes the spec did not ask for**
> - Touches a non-goal: Billing for extra requests. (`app/ratelimit.py`)

What gets checked, when you pass no source flag: on a branch, **everything done since it left `main`/`master`**, committed or not, including new files that were never `git add`-ed. On `main` itself, the uncommitted work. The spec file and spec-council's own `runs/` reports are always left out. To choose yourself, pass `--worktree` (uncommitted only), `--base REF` (commits since REF) or `--diff FILE` (`-` reads stdin). The first line on stderr says which one ran.

In council mode every reviewer judges each requirement and the statuses are combined by majority vote; a tie goes to the weaker status, so the report errs on the side of "look at this". Out-of-scope items that several reviewers describe in different words are merged, ranked by how many reviewers raised them, and the report shows the top 8 (all of them are in the JSON). "Referenced" means the requirement ID appears in added lines or commit messages. `--json` writes the same result as JSON, and `--fail-on missing` (or `partial`) exits with code 3 for CI.

The report is an assessment, not a verdict: reviewers only see the diff, and a person decides.

## In a real run

In the first end-to-end run with real models ([full write-up](docs/real-run.md)), `check`:
- reported **5/5 covered** for an honest implementation, flagging only real extras (a thread lock, the choice of clock, a stray README);
- after we planted a deliberate miss (removed the 60-second reset, added logging to a file), it caught **all three broken requirements**, ranked the logging first ("3 of 3 reviewers"), and found a real bug nobody had asked about: the file write sat inside the lock.

Each check took under a minute.

## Benchmark

How accurate is `check`? `spec-council benchmark` (or `/spec-council:benchmark` in Claude Code) runs bundled cases with known answers through your reviewers. Results from 13 December 2026, three reviewers through Claude Code on Opus 5.5:

| Set | Runs | Accuracy | Planted gaps caught | False alarms |
|---|---|---|---|---|
| Basic: small cases in Python, JavaScript and Go | 2 | 100% (30/30) | 100% (10/10) | 0% (0/18) |
| Hard: 10 multi-file cases, original answer key | 3 | 94% (30/32) | 100% (11/11) | 10% (2/19) |
| Hard: same answers, corrected key | 3 | 100% (32/32) | 100% (11/11) | 0% (0/17) |

The key was corrected after a look at the two "false alarms": in both, the reviewers had found a real weakness. The hard set also produced one noisy scope finding, which stays counted. The cases and the expected answers come from one author, so read this as direction, not as a precise rate.

Every case, the planted bugs, the metrics and how to add your own cases: [docs/benchmark.md](docs/benchmark.md).

## Install

### As a Claude Code plugin

```
/plugin marketplace add cofson/spec-council
/plugin install spec-council@cofson
```

Skills: `/spec-council:build` (the whole flow below), `/spec-council:new`, `/spec-council:review`, `/spec-council:lock`, `/spec-council:estimate`, `/spec-council:implement`, `/spec-council:check`, `/spec-council:actual`, `/spec-council:benchmark`. The plugin runs the bundled package through `scripts/spec-council` (Python 3.11+, no dependencies, no pip install), and by default the reviewers go through your local Claude Code CLI, so no API keys are needed.

Each skill pre-approves the commands it needs in `allowed-tools`, so Claude Code does not ask before every step: the spec-council launcher for all skills, plus `git status/diff/add/commit/branch/switch/rev-parse` for `implement` and `build`, and `git add/commit` for `lock`. Any other command still goes through your normal permission settings.

### As a CLI

```bash
pip install git+https://github.com/Cofson/spec-council
# or, from a clone: pip install -e .

# Offline demo, no API keys
spec-council review examples/rate-limiter-spec.md --config examples/agents.mock.toml
spec-council check examples/rate-limiter-spec.md --diff examples/rate-limiter.diff --config examples/agents.mock.toml
```

## Cost

Every `check`, `review` and `benchmark` says what it used, e.g. `Cost of this check: 3 model calls · 18,240 input / 1,105 output tokens · $0.21`.

- With the default `claude-cli` reviewers, the dollar figure is the cost Claude Code reports for those calls. On a Pro or Max subscription that is the equivalent API cost, not a charge.
- API providers (Anthropic, OpenAI, Gemini) report tokens only. Prices change too often to hard-code.
- Where it is recorded: `check --json` and the benchmark JSON have a `usage` object, and `review` writes `usage.json` next to the proposed spec.

## Estimate before, actual after

Coding agents spend tokens you only see afterwards, if at all. spec-council puts a price on a spec **before** it is built, then measures what the build really cost, so the next estimate is better.

```bash
spec-council draft "A URL shortener. Users paste a long URL and get a short code. ..."
git switch -c spec/a-url-shortener      # the build is measured on the spec's branch
spec-council lock specs/a-url-shortener.md
spec-council estimate specs/a-url-shortener.md
# ... build it (e.g. /spec-council:implement), then:
spec-council actual specs/a-url-shortener.md --calibrate
```

In Claude Code, `/spec-council:build "<description>"` runs these steps and **stops after the estimate until you approve the cost**.

**Estimate.** One model call puts each requirement in a size class (XS, S, M, L, XL) with a reason. The rest is arithmetic: a calibration table gives a **session base** (setup, reading the code, running tests: paid once per build) and a P50/P90 **increment per requirement**, per token type (cache reads, cache writes, input, output); list prices turn them into dollars. Same sizes, same numbers. You always get a range, never one figure. Example output for four S requirements:

> **Total: $0.50 likely (P50), up to $1.25 (P90)** · 559k–1.4M tokens
>
> | ID | Requirement | Size | Why | Tokens P50–P90 | Cost P50–P90 |
> |---|---|---|---|---|---|
> | Base | Build session (once) | - | setup, reading the relevant code, tests, commits | 515k–1.3M | $0.46–$1.15 |
> | REQ-002 | Users paste a long URL and get a short code. | S | one endpoint and its tests | 11k–28k | $0.01–$0.02 |

The report also shows spec-council's own overhead (a review and a check, averaged from your past runs), and, if [noetivus](https://github.com/Cofson/noetivus) is installed, a **Your spending** section: your top three noetivus recommendations from the last 30 days, scaled to this build as upper bounds. Every estimate is saved to `runs/estimates/<id>-v<version>.json` with the spec's requirements hash; `--json` prints it.

**Calibration, honestly.** The default figures come from five real builds on Claude Code with Opus 5.5 (December 2026): two small CLI apps, a wc-like script, a CSV export in an existing Node.js repository and JS/TS import following in an existing Python repository, $0.44–$1.02 each. A leave-one-out comparison of four models chose the shape: a session base of about $0.46, XS and S requirements adding almost nothing, and about $0.10 per M requirement; the defaults are within 25% of all five builds. Every estimate still says *"uncalibrated: based on default figures, not your history"*, and L, XL and larger repositories are not represented yet. (An earlier version priced every requirement as separate work and came out 12–25× too high.) Your own data replaces the defaults:

- `spec-council actual <spec>` asks noetivus for the Claude Code sessions in this repository (and its worktrees) in two windows: **preparation**, from the start of the spec (`started_at_time`, written by `draft` and `new`) to the lock, on any branch (writing the spec and reading the code); and **build**, on the spec's branch from the lock to the **last commit on that branch** (the agent's summary and later chat are not counted; `--until now` or a date overrides). It prints both, and compares their total with the estimate (total / P50).
- `--calibrate` records the build in `~/.spec-council/calibration-history.json`: only size classes and token and dollar totals, never prompts, code or file names. From five builds on, it writes `~/.spec-council/calibration.json`, scaled per token type by how your builds compared with the defaults, and estimates say *"calibrated on N of your builds"*. Entries measured before 0.7.0 have no preparation cost; once five entries with preparation exist, only those are used, and until then the label adds *"(N without preparation, may run low)"*.
- A team can commit its own `.spec-council/calibration.json`; it takes precedence.

**Where the numbers come from.** Prices: noetivus' built-in list prices when available, otherwise a bundled copy (the date is in every report). Actual cost: noetivus reads Claude Code's local transcripts; nothing leaves your machine. `lock` records the time (`locked_at_time`) and the git branch, which is why you switch to `spec/<id>` before locking. On Pro, Max, Team and Enterprise seats the dollar figures are API-equivalent usage, not a bill.

**Small specs stay cheap.** For small jobs spec-council's own calls can cost more than the build (a wc-like script: $0.14 to build, about $0.60 in draft, review, estimate and check). So: the estimate after locking reuses the size classes of the draft's estimate when the requirements did not change (no model call, `--resize` to force one); a spec whose P50 is under $1.00 (`[economy] small_below`) is marked **small**, with the saving spelled out; `/spec-council:build` then skips the review unless you ask for it; and `check --mode auto` runs one reviewer on Sonnet for small specs and the full council otherwise.

**Start Claude Code inside the repository.** `actual` counts the sessions whose working folder is the repository (or one of its worktrees). A session started elsewhere, for example in your home folder, and pointed at the project with `cd`, is not counted. `/spec-council:build` checks this first and stops if it is not the case. `actual` also shows what was spent since the lock outside the repository, and `--calibrate` refuses when that is more than the build itself (use `--force` if it was unrelated work).

spec-council's own reviewer calls (`claude -p` for draft, review, estimate and check) run in `~/.spec-council/reviewer-runs/`, not in the project, so they do not inflate the build's actual cost; `actual` lists them separately.

**Limits.** Size classes come from a model and can be wrong; check the "Why" column. Only Claude Code is calibrated so far: estimates and actuals carry an `agent` field, and other agents get an error instead of borrowed figures. Actual cost is per spec, not per requirement, and a session that also did other work on the same branch is counted (the report warns when sessions also ran outside the window or branch).

## Budget guard: stay within an approved budget

No estimate made in advance is exact. The budget guard gives you control instead: you approve a budget, see the spend while Claude Code builds, and the build stops cleanly near the limit.

```bash
spec-council guard install                          # once per project; then restart Claude Code
spec-council budget specs/x.md --set p90            # or an amount: --set 1.50
spec-council budget specs/x.md                      # spend, forecast and state
spec-council budget specs/x.md --raise 0.50         # add to the budget, also after a stop
spec-council guard uninstall
```

- **Live tracking.** Hooks in `.claude/settings.local.json` read the session's transcript after every batch of tool calls and count the messages on the spec's branch since the lock, subagents and other sessions included, at the same prices as `actual`. The status line shows `budget $0.31 / $1.10 · forecast $0.74`, after your own status line if you have one.
- **Warnings** at 50% and 80%. At 80% the agent is told to finish and commit the current requirement first.
- **Forecast.** Spend so far plus the P50 estimate of the unfinished requirements, scaled by how the finished part (session base included) compared with its estimate. A requirement is finished when a commit has the trailer `Spec-Finished: REQ-001`. It needs a saved estimate.
- **Stop.** At the budget minus the average of the last three model turns, the guard writes `runs/handoff/<id>-v<version>.md` (finished and unfinished requirements, uncommitted files, how to continue) and ends the loop. After that only plain `git status`, `git diff`, `git add` and `git commit` work until you raise the budget. Spend at the stop is at most the budget plus one model turn per running agent; turns you start afterwards are shown separately.
- **Only you change the budget.** The agent's first `--set` asks you to confirm the amount. Later changes, uninstalling, and edits to the guard's files are denied to the agent: run them in your own terminal.
- **If tracking fails** (a damaged budget file, a lost or malformed transcript), the guard says so and blocks tool calls instead of counting zero. `--set` repairs it.

**Limits.** It guards against mistakes, not against an agent that deliberately works around it. Spend on other branches is not tracked. Claude Code writes transcripts with a short delay and may not write every model call to them; what is missing is not counted. A budget has no "close" command: the guard applies on the spec's branch until you uninstall it. Its files, and `guard uninstall`, stay off limits to the agent on other branches too. The hooks contain the path of this copy of spec-council, so run `guard install` again after updating the plugin.

## For apps: JSON contract

spec-council is tooling: it has no product UI of its own (the built-in dashboard below is moving to the separate Noetivus app). Apps drive it as a subprocess in the project folder and read one JSON document from stdout:

```bash
spec-council specs --json              # every spec with stage, estimate, actual
spec-council show <id> --json          # one spec: sized requirements, open questions, estimate, actual
spec-council calibration --json        # recorded builds against the table in use
spec-council draft "..." --json        # write a spec (one or two model calls)
spec-council lint specs/x.md --json
spec-council lock specs/x.md --json
spec-council estimate specs/x.md --json
spec-council actual specs/x.md --json
```

Every document has `kind`, `schema_version` and `tool_version`. Errors come back as `spec-council-error` with a non-zero exit. Fields can be added within a schema version, but never removed or renamed. The full contract, with every field and exit code, is in [docs/json-contract.md](docs/json-contract.md).

## Dashboard

> Moving: the dashboard is being replaced by the Noetivus app, which builds on the JSON contract above. `serve` stays until the app covers it.

```bash
spec-council serve            # http://127.0.0.1:8765/
```

With the plugin only (no pip install), run the plugin's launcher in a terminal in the project folder: `~/.claude/plugins/cache/cofson/spec-council/<version>/scripts/spec-council serve`.

A local, read-only web page over the files spec-council already writes:

- **Specs**: every `specs/*.md` with its stage (draft, locked, estimated, built), size classes, P50/P90, actual cost and actual ÷ P50. Click a spec for its requirements with sizes and costs, the session base, and the actual cost split into preparation and build, with outside-repository and reviewer spend.
- **Calibration**: every build in `~/.spec-council/calibration-history.json` against what the table in use now predicts for its size classes, the error per build, the mean absolute error, and a chart.
- **Spending**: runs noetivus when you open it (last 7, 30 or 90 days): cost by token type and by model, and noetivus's recommendations.

It listens on `127.0.0.1` only (`--host` to change, with a warning), serves GET requests only, writes no files and calls no model. The page is one HTML file with no outside requests. Options: `--port`, `--project`, `--noetivus`.

The page reads JSON endpoints that other tools can use too:

| Endpoint | Returns |
|---|---|
| `/api/specs` | `{project, specs: [{id, file, title, status, version, requirements, lint_errors, stage, estimate, actual}]}`; a spec that cannot be read has `error` instead |
| `/api/specs/<id>` | The spec with `requirements` (size, P50, P90), `estimate` (base, economy, calibration) and the saved `actual`; 404 if unknown |
| `/api/calibration` | `{source, label, model, builds: [{spec, sizes, prep_usd, build_usd, actual_usd, predicted_p50, error}], mean_abs_error}` |
| `/api/spending?days=N` | N = 7, 30 or 90: `{total_usd, buckets, models, recommendations}`, or `{error}` when noetivus is missing or fails |

## Use from Cursor, Codex and other MCP clients

`spec-council mcp` runs an MCP server over stdio, with the tools `spec_draft`, `spec_new`, `spec_lint`, `spec_lock`, `spec_check` and `spec_review`.

**Install it once:** `pip install git+https://github.com/Cofson/spec-council`, Python 3.11+.

**Cursor** (`.cursor/mcp.json` in the project):

```json
{ "mcpServers": { "spec-council": { "command": "spec-council", "args": ["mcp"] } } }
```

**Codex** (`~/.codex/config.toml`):

```toml
[mcp_servers.spec-council]
command = "spec-council"
args = ["mcp"]
```

**How the server behaves:**
- The tools only touch files inside the folder the server runs in. If your client doesn't start it in the project folder, add `"--root", "/path/to/project"` to `args`.
- With no `.spec-council.toml`, the reviewers go through the `claude` CLI. In other editors, configure an API provider in `.spec-council.toml` instead.
- In Claude Code, use the plugin skills rather than the MCP server.

## Config

`review` and `check` look for `--config`, then `.spec-council.toml` in the current folder, then fall back to a built-in default: three reviewers through the local `claude` CLI (`provider = "claude-cli"`, tools turned off).

```toml
[run]
rounds = 3
stop_on_consensus = true

[[agents]]
name = "Security reviewer"
role = "Find security, privacy and abuse risks. Think like an attacker."
provider = "anthropic"          # anthropic | openai | gemini | claude-cli | mock
model = "claude-sonnet-4-5"

[editor]
provider = "anthropic"
model = "claude-sonnet-4-5"

[check]
mode = "council"                # every agent votes; "single" uses one model
```

Providers use plain HTTP (no SDKs) with `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` or `GEMINI_API_KEY`. Model names change often; use the ones your accounts have. See `examples/spec-council.toml` and `examples/agents.toml`.

## How a review round works

1. Every reviewer reads the current spec and answers `VERDICT: APPROVE` or `VERDICT: REVISE`, followed by concrete issues.
2. If everyone approves, the run stops (unless `stop_on_consensus = false`).
3. Otherwise the editor gets the spec plus all reviews and returns a revised spec.

Each round writes its reviews and revised spec to `runs/<timestamp>/round_XX/`, and the result goes to `proposed_spec.md`, marked "PROPOSED SPEC: not final".

## CI

`examples/github/spec-check.yml` posts a check as a PR comment when the PR description contains a line like `Spec: specs/rate-limiter.md`. It needs an API-key provider in `.spec-council.toml`; the diff is untrusted input to the models, so use the comment as advice rather than a merge gate.

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

## Tests

```bash
pip install -e ".[dev]"
pytest
```

## Credits

Inspired by [adversarial-spec](https://github.com/zscole/adversarial-spec) by zscole, a Claude Code plugin where several LLMs debate a spec until they agree. spec-council is an independent implementation that adds configurable reviewer roles, a separate editor step, per-round output, spec locking and a compliance check of code against the spec.

## The toolset

Five separate tools with one idea behind them: check the work before you trust it. Each shows its evidence, says what it does not know, and leaves the decision to a person.

| Tool | Question it answers | What it does |
|---|---|---|
| **spec-council** (this repository) | Did we build what we meant, and what will it cost? | Turns an idea into a reviewed, locked spec, estimates the build, then checks the code against it |
| [code-council](https://github.com/Cofson/code-council) | What is wrong with this code? | Several AI reviewers with narrow roles, one merged report |
| [noetivus](https://github.com/Cofson/noetivus) | Where do the tokens and money go, and did a change help? | Local Claude Code cost report with before/after comparison |
| [pq-council](https://github.com/Cofson/pq-council) | Who is ready for quantum computers, and what is the evidence? | Post-quantum readiness of crypto networks and financial institutions |
| [launch-risk-radar](https://github.com/Cofson/launch-risk-radar) | What is known, and not known, about this new token? | Self-hosted research scanner for token launches |

spec-council and noetivus also work together: spec-council estimates a build, noetivus measures what it really cost.

## License

Apache License 2.0, see [LICENSE](LICENSE). Earlier releases were published under the MIT License and remain available under those terms.

Built by [Filip Dimitrijević](https://github.com/Cofson).
