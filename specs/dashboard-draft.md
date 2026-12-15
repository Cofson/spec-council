---
id: dashboard-draft
title: Draft specs from the dashboard - a New spec tab that turns a description into a spec
status: locked
version: 1
started_at_time: 2026-12-15T23:14:00+01:00
locked_at: 2026-12-15
locked_at_time: 2026-12-15T23:18:33+01:00
branch: feat/dashboard-draft
locked_hash: d0770266406ae885
---

# Draft specs from the dashboard: a New spec tab that turns a description into a spec

## Goal
The dashboard (`spec-council serve`) shows specs but cannot create one; drafting still means a terminal command or a Claude Code session. A New spec tab lets the user describe what to build in plain language and get a spec file in `specs/`, with its requirements and open questions on screen, using the same drafting as `spec-council draft`.

This is the first part of phase 2 of the web UI and the first thing the dashboard writes, so writing has to be safe: only from the page itself, only on this machine, and never over an existing file.

## Non-goals
- Answering open questions, reviewing, locking, estimating or building from the page (later phases).
- Editing a spec in the browser.
- Drafting with a model or prompt different from `spec-council draft`.

## Requirements
- REQ-001: The dashboard has a New spec tab.
  - A form with the description (required, up to 20,000 characters) and an optional title.
  - It says which model drafts (the config's editor and where the config came from) and that it costs one model call, two if the first draft needs a repair.
  - When drafting is turned off, the tab says why and how to turn it on, and the form is disabled.
- REQ-002: `POST /api/draft` drafts in the background.
  - It starts one draft at a time with the same code as `spec-council draft` and the project's config, and returns at once; a second request while one runs gets 409.
  - `GET /api/draft` reports the current or last job: running (with elapsed seconds), done (file, title, requirement count, open questions, cost) or failed (the problems, and where the last answer was saved).
  - The spec is written to `specs/<slug>.md` and an existing file is never overwritten: the job fails and asks for another title. A draft that still has problems after the repair is saved under `runs/draft-failed-*.md`, as the CLI does, and nothing is written to `specs/`.
- REQ-003: Only the dashboard page on this machine can draft.
  - Drafting is on only when the server listens on a loopback address; `--no-drafts` turns it off, and with any other host it is always off.
  - A draft request needs the per-server token that the page carries, a JSON body of at most 64 KB, and, when the browser sends an Origin header, the server's own origin; otherwise 403 or 400. The token changes on every start.
  - `POST /api/draft` is the only write; every other write method and path still returns 405.
- REQ-004: The result leads to the next step.
  - When the draft is done, the tab shows the requirements, the open questions and the cost, with a link to the spec's detail page and the commands for the next steps (answer the open questions, estimate, review, lock).
  - The spec detail page lists the spec's open questions.
- REQ-005: Documentation.
  - README: the New spec tab, the endpoints `GET /api/config`, `POST /api/draft` and `GET /api/draft`, the token and origin checks, and `--no-drafts`; the dashboard is no longer described as read-only without qualification.

## Open questions
- None.
