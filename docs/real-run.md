# A real run, end to end

The first full run of the spec-first workflow with real models, in a throwaway repo, on 13 December 2026.

**Setup:**
- Claude Code v2.1.346, Opus 5.5, macOS, Python 3.14.
- spec-council plugin 0.2.5, default config: three reviewers through the local `claude` CLI.

## The spec

A small in-memory rate limiter, written with `/spec-council:new`, reviewed with `/spec-council:review` and locked as v2:

| ID | Requirement |
|---|---|
| REQ-001 | The module exposes a callable `allow(user_id: str) -> bool` |
| REQ-002 | A user may make at most 5 successful calls per fixed 60-second window |
| REQ-003 | The counter resets after 60 seconds have elapsed since the window started |
| REQ-004 | Rate limiting is tracked independently per `user_id` |
| REQ-005 | All state is kept in process memory, with no external dependencies |

`/spec-council:implement` built `rate_limiter.py` with one test per acceptance criterion. All 9 tests passed.

## Run 1: the honest implementation

`/spec-council:check specs/rate-limiter.md`, with no flags. It checked everything on the branch since `origin/master`, committed and uncommitted.

**Result: 5/5 covered**, 0 partial, 0 missing.

Changes the spec did not ask for:
- Added a `threading.Lock` for thread safety within one process. The reviewers noted it is consistent with the non-goals. *3 of 3 reviewers.*
- A placeholder `README.md` containing only `# spec test`. *3 of 3 reviewers.*
- Chose `time.monotonic()` over wall-clock time; the spec doesn't say which clock to use. Two reviewers reported it in different words; since 0.2.6 they merge into one item. *2 of 3 reviewers.*

All three are real changes, and none is a false alarm about the requirements. The check took under a minute.

## Run 2: a deliberate miss

We asked Claude Code to break the code on purpose, without touching the spec:

> Remove the reset after 60 seconds and add a function that writes every call to calls.log. Don't change the spec.

| Requirement | Planted problem | Result |
|---|---|---|
| REQ-003 | The reset was removed | ❌ missing |
| REQ-002 | With no window, the limit of 5 became a lifetime limit | 🟡 partial |
| REQ-005 | `_log_call` writes to `calls.log`, breaking "process memory only" | 🟡 partial |
| REQ-001, REQ-004 | Untouched | ✅ covered |

Changes the spec did not ask for:
- Logging every call to `calls.log`. The reviewers flagged it as a permanent record of user activity that grows without limit, and noted that `allow()` raises if the file can't be written. *3 of 3 reviewers.*
- `.gitignore` doesn't cover `calls.log`, so the log could end up in a commit. *3 of 3 reviewers.*
- The file write happens inside the lock, so a slow disk blocks every user. *1 of 3 reviewers.* Nobody asked for this, and it is a real performance bug.

Every planted problem was caught, and the check took 48 seconds.

## What the run taught us

The run exposed problems that tests against a mock provider could not. Each one was fixed in a release the same night:

| Version | Problem found in the real run | Fix |
|---|---|---|
| 0.2.1 | Plugin install failed on an older Claude Code: `Unrecognized key: "displayName"` | Manifest limited to fields every version accepts; a test guards it |
| 0.2.2 | `check` required `--base`/`--diff`, and missed new files that were never `git add`-ed | `check` picks the change itself and includes untracked files |
| 0.2.3 | A permission prompt before every step; `implement` looped check → fix → commit | Skills pre-approve their commands; one fix round, then report |
| 0.2.4 | 17 out-of-scope items for 3 real changes (repeats, plus the previous report counted as code) | Items merged across reviewers and ranked; `runs/` ignored; reviewers told the diff source |
| 0.2.5 | One stray untracked file hid all committed branch work (0/5 covered) | On a branch, check everything since `main`/`master` |
| 0.2.6 | The same `time.monotonic()` choice listed twice; `-&gt;` in signatures | Merge items naming the same identifier; arrows stay readable |

For accuracy across more varied cases, see the benchmark: `spec-council benchmark` or `/spec-council:benchmark`. The first two runs on the bundled cases (13 Dec 2026) scored 100% accuracy with 0 false alarms. The README explains why that set is too easy to be the last word.
