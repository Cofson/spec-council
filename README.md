# spec-council

Spec-first workflow for coding agents. Describe what to build in plain English (or write the spec yourself), let several LLM reviewers attack it, lock the approved version, **see what it will cost in tokens before any code is written**, implement against it, check whether the code change actually does what the spec asks and nothing else, then see what the build really cost.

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

How accurate is `check`? `spec-council benchmark` (or `/spec-council:benchmark` in Claude Code) runs bundled cases with known answers through your reviewers and reports:

| Metric | Meaning |
|---|---|
| Accuracy | Requirement statuses that match the expected answer |
| Gap recall | Planted gaps not reported as covered |
| False alarms | Implemented requirements reported as missing or partial |
| Scope recall | Planted out-of-scope changes that were reported |
| Scope noise | Forbidden topics wrongly flagged as out-of-scope |

The basic set (`benchmarks/check/`, the default) covers Python, JavaScript and Go, and includes traps:
- comments that cite every requirement ID while the code does nothing;
- a complete implementation with no IDs at all;
- weak randomness behind a "secure token";
- changes that touch a non-goal.

A reviewer that only greps for IDs (the offline mock) scores 23% accuracy.

**First results** (13 Dec 2026; default config: three reviewers through Claude Code, Opus 5.5; two runs):

| Metric | Run 1 | Run 2 |
|---|---|---|
| Accuracy | 100% (30/30) | 100% (30/30) |
| Gap recall | 100% (10/10) | 100% (10/10) |
| False alarms | 0% (0/18) | 0% (0/18) |
| Scope recall | 100% (3/3) | 100% (3/3) |
| Scope noise | 0 | 0 |
| Time | 184 s | 175 s |

Only one answer differed between the runs: case 02, REQ-001 came back covered in run 1 and partial in run 2. Both are accepted.

Read these numbers with care:
- **The set is too easy to separate good from great.** The cases are small (10–30 lines), the gaps are clear-cut, and the same author wrote the cases and their expected answers. A perfect score here means `check` handles the basics without false alarms. It does not mean `check` is always right.
- 5 of the 30 requirements accept either of two statuses.

### Hard set

`spec-council benchmark --set hard` (or `--set all` for both) runs 10 harder cases. Most diffs span several files, include tests that pass despite the bug, and plant one or two subtle problems:

| Case | Planted problem |
|---|---|
| h01 | Window boundary uses `>` where the spec says "60 seconds or more"; the test only checks 61 s |
| h02 | Limiter supports per-user keys, but the middleware passes the client IP |
| h03 | Validator exists and is used on create, never called on update |
| h04 | Expiry logic is right, but `TTL = 30` is minutes compared with seconds |
| h05 | `limit=0` is accepted, and `total` counts every customer's orders |
| h06 | Idempotency fingerprint is stored but never compared; also adds metrics (a non-goal) |
| h07 | Audit entry omits the old role; login is modified (a non-goal) |
| h08 | **No bug:** a larger, correct TTL-LRU cache, to check that working code isn't flagged |
| h09 | A refactor deletes email normalisation; only the removed lines show it |
| h10 | Go flag store: map written from HTTP handlers without a mutex |

Every planted problem is explained in the case's `expected.json` (`why`), so anyone can audit the expected answers, and the report repeats the explanation next to every miss. For every miss, false alarm and noisy item, the report also quotes the reviewers' votes, notes and evidence. A false alarm can then be judged on its merits: sometimes the reviewers found a real weakness and the expected answer was too strict. **Results** (13 Dec 2026; three reviewers through Claude Code, Opus 5.5; three runs, identical every time):

| Metric | Original answer key | After review |
|---|---|---|
| Accuracy | 94% (30/32) | 100% (32/32) |
| Gap recall | 100% (11/11) | 100% (11/11) |
| False alarms | 10% (2/19) | 0% (0/17) |
| Scope recall | 100% (2/2) | 100% (2/2) |
| Scope noise | 1 | 1 |
| Time per run | ~4–5 min | |

**Every planted bug was caught, in all three runs.** That includes the boundary off-by-one, the IP-instead-of-user key, the uncalled validator, the minutes/seconds TTL, the refactor that deleted normalisation (visible only in removed lines) and the Go data race.

**The two "false alarms" were the reviewers being right.** Both flagged a REQ-001 the answer key marked as covered:
- **h02:** keying by IP lets one user exceed 1000 requests/hour from several IPs, and makes users behind one NAT share a quota.
- **h06:** two *concurrent* requests with the same idempotency key both miss the cache and **both charge the card**. Nobody planted this defect; the reviewers found it.

The answer key now accepts "partial" for both, and `review_notes` in each case's `expected.json` records why. The "after review" column applies the corrected key to the same recorded answers; nothing was re-run to get it.

**The one noisy item stays counted.** In h05, the default `order_by(created_at desc)` was flagged as touching the "No sorting" non-goal, which meant no user-selectable sorting.

These are still 10 cases written by one author, so read the numbers as strong direction rather than a precise rate. A planted bug that the reviewers missed would be the most useful thing to add next.

```bash
spec-council benchmark --out runs/benchmark.md --json runs/benchmark.json
```

Ten cases show direction, not a precise rate, and model answers vary between runs. Add your own cases as folders with `spec.md`, `change.diff` and `expected.json`, and point `--cases` at them.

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
pip install git+https://github.com/cofson/spec-council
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

The report also shows spec-council's own overhead (a review and a check, averaged from your past runs), and, if [noetivus](https://github.com/cofson/noetivus) is installed, a **Your spending** section: your top three noetivus recommendations from the last 30 days, scaled to this build as upper bounds. Every estimate is saved to `runs/estimates/<id>-v<version>.json` with the spec's requirements hash; `--json` prints it.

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

## Dashboard

```bash
spec-council serve            # http://127.0.0.1:8765/
```

With the plugin only (no pip install), run the plugin's launcher in a terminal in the project folder: `~/.claude/plugins/cache/cofson/spec-council/<version>/scripts/spec-council serve`.

A local web page over the files spec-council already writes, plus one way to create a spec:

- **New spec**: describe what to build, in any language, and get `specs/<slug>.md` with numbered requirements, acceptance criteria, non-goals and open questions. It is the same drafting as `spec-council draft`, with the config's editor model and usually a few cents. The tab shows the requirements, the open questions, the cost and the next commands (answer the open questions, estimate, review, lock).
- **Specs**: every `specs/*.md` with its stage (draft, locked, estimated, built), size classes, P50/P90, actual cost and actual ÷ P50. Click a spec for its open questions, its requirements with sizes and costs, the session base, and the actual cost split into preparation and build, with outside-repository and reviewer spend.
- **Calibration**: every build in `~/.spec-council/calibration-history.json` against what the table in use now predicts for its size classes, the error per build, the mean absolute error, and a chart.
- **Spending**: runs noetivus when you open it (last 7, 30 or 90 days): cost by token type and by model, and noetivus's recommendations.

It listens on `127.0.0.1` only (`--host` to change, with a warning). The page is one HTML file with no outside requests. Options: `--port`, `--project`, `--noetivus`, `--config` (which config drafts; default: `.spec-council.toml` in the project, else the built-in Claude Code CLI), `--no-drafts`.

**What it writes.** Everything is read-only except `POST /api/draft`, which writes one new file to `specs/` (or `runs/draft-failed-*.md` when the draft still has problems after one repair) and never overwrites an existing file. Drafting:

- is on only when the server listens on a loopback address, and `--no-drafts` turns it off;
- needs the token the page carries in the `X-Spec-Council-Token` header (a new one on every start), a JSON body of at most 64 KB, and, if the browser sends an `Origin` header, the dashboard's own origin. A page on another site cannot start a draft;
- runs one draft at a time in the background.

Every other write method or path returns 405.

The page reads JSON endpoints that other tools can use too:

| Endpoint | Returns |
|---|---|
| `/api/specs` | `{project, specs: [{id, file, title, status, version, requirements, lint_errors, stage, estimate, actual}]}`; a spec that cannot be read has `error` instead |
| `/api/specs/<id>` | The spec with `requirements` (size, P50, P90), `estimate` (base, economy, calibration) and the saved `actual`; 404 if unknown |
| `/api/calibration` | `{source, label, model, builds: [{spec, sizes, prep_usd, build_usd, actual_usd, predicted_p50, error}], mean_abs_error}` |
| `/api/spending?days=N` | N = 7, 30 or 90: `{total_usd, buckets, models, recommendations}`, or `{error}` when noetivus is missing or fails |
| `/api/config` | `{project, drafts, drafts_off, editor: {provider, model, config}}` |
| `POST /api/draft` | Body `{description, title?}` with the token header. Starts a draft: 202, or 409 while one runs, 403 without the token, from another origin or with drafting off, 400 or 413 for a bad body |
| `GET /api/draft` | `{state: idle \| running \| done \| failed \| disabled}`: running has `elapsed_s`; done has `file, id, title, requirements, open_questions, usage, attempts`; failed has `error, problems` and maybe `saved` |

## Use from Cursor, Codex and other MCP clients

`spec-council mcp` runs an MCP server over stdio, with the tools `spec_draft`, `spec_new`, `spec_lint`, `spec_lock`, `spec_check` and `spec_review`.

**Install it once:** `pip install git+https://github.com/cofson/spec-council`, Python 3.11+.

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

## License

Apache License 2.0, see [LICENSE](LICENSE). Earlier releases were published under the MIT License and remain available under those terms.
