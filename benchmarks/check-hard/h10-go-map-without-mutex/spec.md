---
title: Feature flag service (Go)
status: locked
version: 1
locked_at: 2026-12-13
locked_hash: dc7cbd85ac7bfd68
---

# Feature flag service (Go)

## Goal
Toggle features at runtime over HTTP.

## Non-goals
- No persistence.
- No percentage rollouts.

## Requirements
- REQ-001: GET /flags/{name} returns {"enabled": bool}, false for unknown flags.
  - An unknown flag returns 200 with enabled false.
- REQ-002: PUT /flags/{name} with {"enabled": bool} sets the flag.
  - A following GET returns the new value.
- REQ-003: The store is safe for concurrent use by many requests.
  - Concurrent GET and PUT never race on shared state.
