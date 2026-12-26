# Benchmark of `check`

The full method, cases and results. The short version is in the [README](../README.md#benchmark).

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
