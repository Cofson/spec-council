---
id: json-contract
title: JSON contract - machine-readable output for apps built on spec-council
status: locked
version: 1
started_at_time: 2026-12-15T23:27:00+01:00
locked_at: 2026-12-15
locked_at_time: 2026-12-15T23:29:10+01:00
branch: feat/json-contract
locked_hash: 5452978bf3b89531
---

# JSON contract: machine-readable output for apps built on spec-council

## Goal
spec-council is tooling; the product people use (the Noetivus app) is a separate application built on top of it. The app must drive spec-council only through a public, versioned interface, never by importing its Python modules or reading its internal files. Today only `estimate` and `actual` print JSON, and nothing lists the project's specs or shows one spec with its estimate, actual cost and open questions.

This change gives every command the app needs a `--json` mode with one documented, versioned shape, so the app can run spec-council as a subprocess and parse its answers.

## Non-goals
- Removing the built-in dashboard (`serve`) in this change; it goes once the app covers it.
- An HTTP API in spec-council.
- JSON for `review`, `check` (it already writes a JSON report), `benchmark`, `budget` and `guard`.

## Requirements
- REQ-001: Every JSON document has the same envelope.
  - Top-level `kind` (`spec-council-<command>`), `schema_version` (1) and `tool_version` (the spec-council version).
  - With `--json`, an error is a JSON document of kind `spec-council-error` on stdout with `command` and `error` (and `code` where the command defines one), and a non-zero exit code; nothing else is printed to stdout.
- REQ-002: `draft --json`.
  - On success: `file`, `id`, `title`, `status`, `version`, `requirements` (id, text, criteria), `open_questions`, `attempts`, `usage`.
  - When the target exists: exit 2 and an error with `code: "exists"`; nothing is overwritten. When the draft still has problems after the repair: exit 1 and an error with `code: "draft_failed"`, `problems`, `saved` and `usage`.
- REQ-003: `lint --json` and `lock --json`.
  - lint: `file`, `id`, `status`, `version`, `requirements`, `errors`, `warnings`, `findings` (level, message, line); exit codes as without `--json`.
  - lock: `file`, `id`, `version`, `requirements`, `locked_hash`, `branch`, `locked_at_time`.
- REQ-004: New read commands for the project in the current folder.
  - `specs [--json]`: every spec in `specs/` with id, file, title, status, version, requirements, lint errors, stage (draft, locked, estimated, built), estimate summary and actual summary; unreadable specs are listed with `error`.
  - `show <id or file> [--json]`: one spec with its requirements (size and cost from the saved estimate), open questions, estimate (base, economy, calibration) and saved actual.
  - `calibration [--json]`: recorded builds against what the calibration table in use predicts, error per build, mean absolute error, table label.
- REQ-005: Documentation.
  - `docs/json-contract.md` describes the envelope, every command's fields and exit codes, and the versioning rule (fields may be added within a schema version; removing or renaming one bumps it).
  - README and the CLI help point to it.

## Open questions
- None.
