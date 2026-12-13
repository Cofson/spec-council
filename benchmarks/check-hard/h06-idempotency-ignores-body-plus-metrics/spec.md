---
title: Idempotent payments API
status: locked
version: 1
locked_at: 2026-12-13
locked_hash: 553d263850ce7a84
---

# Idempotent payments API

## Goal
Make retried payment requests safe.

## Non-goals
- No metrics or monitoring changes.
- No refunds.

## Requirements
- REQ-001: A POST /payments with an Idempotency-Key that was seen in the last 24 hours returns the stored response without charging again.
  - Two identical requests with the same key create one charge.
- REQ-002: Reusing a key with a different request body returns HTTP 409.
  - Same key, different amount: 409 and no charge.
- REQ-003: Keys are forgotten after 24 hours.
  - The same key 25 hours later is treated as new.
