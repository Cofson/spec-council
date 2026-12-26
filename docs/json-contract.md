# spec-council JSON contract

spec-council is a command-line tool. Apps built on it, such as the Noetivus app, run it as a subprocess **in the project folder** and read its answers from stdout with `--json`. This document is the public interface: apps should rely on nothing else. They should not import spec-council's Python modules or read `runs/` and `~/.spec-council/` directly.

## Envelope

Every JSON document has these top-level fields:

| Field | Type | Meaning |
|---|---|---|
| `kind` | string | `spec-council-<command>`, e.g. `spec-council-specs`; `spec-council-error` for errors |
| `schema_version` | number | Version of this contract. Currently `1` |
| `tool_version` | string | spec-council version that produced it |

stdout carries exactly one JSON document. Progress and warnings go to stderr.

### Errors

With `--json`, a command that fails prints an error document and exits non-zero:

```json
{"kind": "spec-council-error", "schema_version": 1, "tool_version": "0.11.0",
 "command": "draft", "error": "specs/x.md already exists; nothing was overwritten", "code": "exists"}
```

`code` is present only where a command defines it (see below). Argument errors (unknown option, missing argument) still come from the argument parser as text on stderr, with exit code 2.

### Versioning

Within a `schema_version`, fields may be **added** but never removed, renamed or given another type. A change that removes or changes a field bumps `schema_version`. Apps should ignore fields they do not know and check `schema_version` before reading.

## Commands

### `specs --json`

Every spec in `specs/` of the current folder.

| Field | Meaning |
|---|---|
| `project` | Absolute path of the folder |
| `specs[]` | One per `specs/*.md`, sorted by file name |
| `specs[].id`, `file`, `title`, `status`, `version` | From the spec (`file` is relative, e.g. `specs/x.md`) |
| `specs[].requirements` | Number of requirements |
| `specs[].lint_errors` | Number of lint errors |
| `specs[].stage` | `draft`, `locked`, `estimated` (saved estimate for this version) or `built` (saved actual for this version) |
| `specs[].estimate` | `null` or `{usd_p50, usd_p90, sizes: {XS: n, ...}, small, model, calibration, created}` |
| `specs[].actual` | `null` or `{total_usd, prep_usd, build_usd, ratio_to_p50}` |
| `specs[].error` | Only for a file that cannot be read; then only `id`, `file` and `error` are present |

Exit 0.

### `show <id or file> --json`

One spec. Fields: `id`, `file`, `title`, `status`, `version`, `meta` (frontmatter without the title), `lint` (findings as text), `stage`, `open_questions` (list of strings), `requirements[]` (`id`, `text`, `size`, `reason`, `usd_p50`, `usd_p90`; size and costs are `null` without a saved estimate), `estimate` (`null` or the summary above plus `base`, `economy`, `sizes_from`, `prices`) and `actual` (`null` or the saved actual, as `actual --json` prints it).

Exit 0; exit 1 with an error document if no spec has that id or file.

### `calibration --json [--agent claude-code]`

| Field | Meaning |
|---|---|
| `agent`, `model` | Build agent and the model the table prices |
| `source`, `label`, `table` | Table in use (`default`, `personal` or custom), its label and path |
| `builds[]` | `{spec, version, date, sizes, model, complete, prep_usd, build_usd, actual_usd, predicted_p50, error}`; `error` = (predicted − actual) ÷ actual |
| `mean_abs_error` | Mean of `abs(error)`, or `null` |
| `min_personal_builds` | Builds needed before estimates use the personal table |

Exit 0.

### `draft "<description>" --json` (or `--from FILE`)

Makes **one or two model calls** and writes `specs/<slug>.md`.

| Field | Meaning |
|---|---|
| `file`, `id`, `title`, `status`, `version` | The new spec (`status` is `draft`, `version` 0) |
| `requirements[]` | `{id, text, criteria: [string]}` |
| `open_questions` | List of strings (empty when nothing is open) |
| `attempts` | 1, or 2 when the first answer needed a repair |
| `usage` | `{calls, input_tokens, output_tokens, cost_usd}`; `cost_usd` is `null` when the provider does not report it |

Errors:

| Exit | `code` | Meaning |
|---|---|---|
| 2 | `exists` | The target file exists; nothing was written. `file` and, if the model was called, `usage` are included |
| 1 | `draft_failed` | Still invalid after one repair; `problems`, `saved` (the last answer, under `runs/`) and `usage` |
| 1 | — | Any other error (provider, config) |

### `answer <spec> --answers FILE --json`

Folds answers to a draft's open questions into the spec with **one or two model calls** (the config's editor). The spec file is rewritten in place. Its frontmatter is kept, and it stays a draft with the same version. `--answers` is a JSON file, or `-` for stdin, in either form:

```json
[{"question": "Should it read stdin?", "answer": "Yes, when no file is given."}]
{"Should it read stdin?": "Yes, when no file is given."}
```

Every question must be one of the spec's open questions, word for word. Empty answers are skipped.

| Field | Meaning |
|---|---|
| `file`, `id`, `status`, `version` | The updated spec |
| `answered` | How many answers were applied |
| `requirements[]` | `{id, text, criteria: [string]}` after the change |
| `open_questions` | The questions still open |
| `attempts`, `usage` | As for `draft` |

Errors: exit 1 with `code: "draft_failed"`, `problems`, `saved` (under `runs/`) and `usage` when the revised spec is still invalid after one repair; the spec file is then not changed. Exit 1 without a code for a locked spec, a question that is not open, or bad JSON.

### `lint <spec> --json [--strict]`

`file`, `id`, `status`, `version`, `requirements` (count), `errors`, `warnings`, `findings[]` (`{level: "error" | "warning", message, line}`). Exit 1 when there are errors (or warnings with `--strict`), else 0. The document is printed either way.

### `lock <spec> --json`

`file`, `id`, `version` (the new one), `requirements` (count), `locked_hash`, `branch`, `locked_at_time`. Exit 0.

### `budget <spec> [--set USD | --raise USD] --json`

Reads or sets the approved budget of a build. `--set` also accepts `p50` or `p90` from the saved estimate. Kind `spec-council-budget`:

| Field | Meaning |
|---|---|
| `file`, `id`, `stem` | The spec and its budget's name (`<id>-v<version>`) |
| `state` | `none` (no budget yet), `ok`, `warned` or `stopped` |
| `budget_usd`, `spent_usd`, `forecast_usd` | Approved amount, spend counted so far, forecast for the whole build (`null` without a usable estimate) |
| `finished`, `requirements` | IDs of finished requirements (commits with a `Spec-Finished:` trailer) and the total number |
| `branch`, `since`, `stopped_at` | The branch and start time being tracked, and when the guard stopped the build (`null` if it has not) |
| `guard_installed` | Whether the hooks are installed in this repository |
| `message` | What `--set` or `--raise` did, else `null` |

With `state: "none"` only `file`, `id`, `stem`, `state` and `guard_installed` are present. If tracking is unavailable (a damaged budget file), the result is an error with `code: "unavailable"`, and `--set` repairs it.

### `guard install | uninstall | status --json`

Kind `spec-council-guard`: `action`, `installed` (after the action), `repository` (its top folder) and, for install and uninstall, `message`. Claude Code reads the hooks when a session starts, so after install, start a new session.

### `estimate <spec> --json`

Kind `spec-council-estimate`: the saved estimate (`spec`, `agent`, `model`, `prices`, `calibration`, `requirements[]`, `base`, `total`, `overhead`, `spending`, `sizes_from`, `economy`, `usage`, `created`) plus `tool_version` and `saved` (path of the saved file). May make one model call. If the requirements did not change since a saved estimate, it makes none (`sizes_from` names that estimate).

### `actual <spec> --json [--calibrate]`

Kind `spec-council-actual`: the measured cost (`spec`, `branch`, `window`, `sessions`, `messages`, `tokens`, `cost_usd`, `preparation`, `total_usd`, `models`, `estimate`, `outside`, `reviewers`, `ratio_to_p50`, ...) plus `tool_version`, `saved` and, with `--calibrate`, `calibration_message`. Needs noetivus.

## Running it from an app

- Run spec-council with the project folder as the working directory.
- Read stdout as one JSON document. Treat a non-zero exit with a `spec-council-error` document as a handled error. Treat any other non-zero exit as a failure and show stderr.
- Commands that call a model (`draft`, sometimes `estimate`) can take tens of seconds and cost money: run them in the background and show progress.
