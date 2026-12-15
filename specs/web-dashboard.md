---
id: web-dashboard
title: Web dashboard - a local, read-only view of specs, estimates, actual costs and calibration
status: locked
version: 1
started_at_time: 2026-12-15T17:52:00+01:00
locked_at: 2026-12-15
locked_at_time: 2026-12-15T17:54:08+01:00
branch: feat/web-dashboard
locked_hash: 92785937a0ad48de
---

# Web dashboard: a local, read-only view of specs, estimates, actual costs and calibration

## Goal
Everything spec-council knows about a project is spread over Markdown specs, JSON files in `runs/`, the calibration history in `~/.spec-council/` and noetivus reports, and is only visible one terminal command at a time. `spec-council serve` starts a local web page that shows it in one place: which specs exist and where each one stands, what was estimated and what was actually spent, how good the estimates have been, and where Claude Code money goes.

This is phase 1 of the web UI: it only reads. Writing specs, answering open questions, approving budgets and starting builds from the browser are later phases.

## Non-goals
- Changing any file, calling a model, or starting a build from the page.
- Accounts, authentication or hosting; the page runs on the user's own machine.
- Live budget tracking during a build (comes with budget-guard).
- New runtime dependencies.

## Requirements
- REQ-001: `spec-council serve` starts a local, read-only web server.
  - Listens on `127.0.0.1:8765` by default; `--host`, `--port` and `--project` (default: current folder) change that.
  - With a host other than a loopback address, it prints a warning that anyone on the network can read the project's specs and costs.
  - Only GET requests are served; any other method returns 405. No endpoint writes files, calls a model or runs git commands that change anything.
  - Prints the URL on start and stops cleanly on Ctrl+C.
- REQ-002: The specs list shows where every spec stands.
  - Every `specs/*.md` in the project, with id, title, status, version, number of requirements and lint errors.
  - For each spec, the stage: draft, locked, estimated (a saved estimate for the current version), or built (a saved actual for the current version).
  - The latest saved estimate for the current version (P50, P90, whether it is small) and the latest saved actual (total, preparation, build, ratio to P50), when they exist.
  - A spec that cannot be parsed is listed with its error instead of breaking the page.
- REQ-003: A spec's detail view shows the estimate against the actual cost.
  - Requirements with their size class and P50/P90 cost from the saved estimate, plus the session base row.
  - The actual cost split into preparation and build, with outside-repository and reviewer spend, sessions and the measurement window.
  - The calibration label of the estimate and, if the spec is small, the economy advice.
- REQ-004: The calibration view shows how good the estimates have been.
  - Every recorded build in the calibration history for the agent: spec, date, size classes, actual cost (preparation and build) and the P50 that the calibration table in use now predicts for its size classes.
  - The error of each prediction and the mean absolute error, and the label of the table in use (default or personal, number of builds).
  - A chart of predicted against actual cost per build.
- REQ-005: The spending view shows where Claude Code money went.
  - Loaded only when the user opens it, because it runs noetivus: cost over the last N days (default 30, selectable 7/30/90) split into input, cache writes, cached reads and output, with each bucket's share of cost.
  - noetivus's recommendations with their confidence and upper-bound savings.
  - If noetivus is not found or fails, the view says why; the rest of the page still works.
- REQ-006: The page works offline and stays simple.
  - One HTML file shipped in the package, with no requests to other hosts (no CDN fonts, scripts or images); charts are drawn as inline SVG.
  - Follows the system light or dark theme and is readable on a narrow window.
  - Data comes from JSON endpoints (`/api/specs`, `/api/specs/<id>`, `/api/calibration`, `/api/spending?days=N`) that are documented in the README, so other tools can use them.

## Open questions
- None.
