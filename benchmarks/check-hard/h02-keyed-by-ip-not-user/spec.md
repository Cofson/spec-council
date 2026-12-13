---
title: API quota per user
status: locked
version: 1
locked_at: 2026-12-13
locked_hash: 1138801ec7154506
---

# API quota per user

## Goal
Give every authenticated user their own request quota.

## Non-goals
- No per-endpoint quotas.
- No billing.

## Requirements
- REQ-001: Each authenticated user gets 1000 requests per hour.
  - The 1001st request in the hour returns HTTP 429.
- REQ-002: Quotas are tracked per user ID, so two users never share a quota.
  - Two users behind the same IP address each get their full quota.
- REQ-003: Responses include an X-RateLimit-Remaining header.
  - The header shows the requests left in the current hour.
