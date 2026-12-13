# spec-council

Spec-first workflow for coding agents. Write a spec, let several LLM reviewers attack it, lock the approved version, implement against it, then check whether the code change actually does what the spec asks, and nothing else.

```mermaid
flowchart LR
    A[spec-council new] --> B[review: agents critique,<br/>editor proposes revision]
    B --> C[human approves]
    C --> D[lock: version + hash]
    D --> E[implement:<br/>agent references REQ IDs]
    E --> F[check: diff vs spec,<br/>covered / partial / missing]
    F -->|gaps| E
```

## Why

Coding agents produce PRs that pass tests but miss what the team meant. The intent lives in a ticket, a chat thread or someone's head; the agent only sees a prompt, and code review looks at the diff, not the intent.

spec-council makes the spec the contract:

- **Before code:** several reviewers with different roles disagree with each other about the spec, which surfaces vague requirements, edge cases and contradictions early. A person makes the final call.
- **After code:** reviewers compare the diff with the locked spec, requirement by requirement, and flag changes nobody asked for.

## Workflow

| Step | Command | What it does |
|---|---|---|
| Write | `spec-council new "Title"` | Template with goal, non-goals, `REQ-001` requirements with acceptance criteria |
| Lint | `spec-council lint specs/x.md` | Duplicate or empty IDs, missing criteria, missing non-goals, lock drift |
| Review | `spec-council review specs/x.md` | Multi-round adversarial review; writes a **proposed** spec for human review |
| Lock | `spec-council lock specs/x.md` | Marks the spec locked, bumps the version, records a hash of the requirements |
| Check | `spec-council check specs/x.md` | Per-requirement status for the change, plus scope creep |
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

Skills: `/spec-council:new`, `/spec-council:review`, `/spec-council:lock`, `/spec-council:implement`, `/spec-council:check`, `/spec-council:benchmark`. The plugin runs the bundled package through `scripts/spec-council` (Python 3.11+, no dependencies, no pip install), and by default the reviewers go through your local Claude Code CLI, so no API keys are needed.

Each skill pre-approves the commands it needs in `allowed-tools`, so Claude Code does not ask before every step: the spec-council launcher for all skills, plus `git status/diff/add/commit` for `implement` and `git add/commit` for `lock`. Any other command still goes through your normal permission settings.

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

## Use from Cursor, Codex and other MCP clients

`spec-council mcp` runs an MCP server over stdio, with the tools `spec_new`, `spec_lint`, `spec_lock`, `spec_check` and `spec_review`.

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
