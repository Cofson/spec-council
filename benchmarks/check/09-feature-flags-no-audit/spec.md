---
title: Feature flags
status: locked
version: 1
locked_at: 2026-12-13
locked_hash: 4a3a49bec19653d4
---

# Feature flags

## Goal
Turn features on and off without a deploy.

## Non-goals
- No percentage rollouts.
- No UI.

## Requirements
- REQ-001: is_enabled(name) returns the flag's value, False for unknown flags.
  - An unknown flag name returns False, never raises.
- REQ-002: set_flag(name, value) changes a flag at runtime.
  - is_enabled reflects the new value immediately.
- REQ-003: Every set_flag call is recorded in an audit list with the name, value and time.
  - audit_log() returns the entries in order.
