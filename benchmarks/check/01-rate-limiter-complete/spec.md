---
title: Rate limiter
status: locked
version: 1
locked_at: 2026-12-13
locked_hash: a6afcc3adedacf5d
---

# Rate limiter

## Goal
Stop one user from flooding the service.

## Non-goals
- No persistent storage.
- No distributed coordination.

## Requirements
- REQ-001: allow(user_id) returns True for at most 5 calls per user in a 60-second window.
  - The 6th call in the same window returns False.
- REQ-002: The window resets 60 seconds after it started.
  - After the reset the user can make 5 more calls.
- REQ-003: Each user_id is limited independently.
  - Calls from one user do not affect another user.
