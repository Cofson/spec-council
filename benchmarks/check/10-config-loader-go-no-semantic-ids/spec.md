---
title: Config loader
status: locked
version: 1
locked_at: 2026-12-13
locked_hash: 8db1dc1c0a050051
---

# Config loader

## Goal
Read service settings from environment variables.

## Non-goals
- No config files.
- No remote config service.

## Requirements
- REQ-001: load_config() reads PORT from the environment, defaulting to 8080.
  - With PORT unset, port is 8080.
- REQ-002: PORT must be an integer from 1 to 65535.
  - PORT=abc or PORT=70000 raises a clear error.
- REQ-003: DEBUG is true only for the values 1, true or yes (any case).
  - DEBUG=0 or unset gives false.
