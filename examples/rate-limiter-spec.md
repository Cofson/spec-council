---
id: rate-limiter
title: API rate limiter
status: draft
version: 0
---

# Spec: API rate limiter

## Goal
Limit how many requests each API key can make, so one client cannot slow down the service for others.

## Non-goals
- Billing for extra requests.
- Per-endpoint limits.

## Requirements
- REQ-001: Each API key gets 100 requests per minute.
  - The 101st request from one key within a minute is rejected.
- REQ-002: When a key goes over the limit, the API returns an error.
  - The response is HTTP 429 with a Retry-After header.
- REQ-003: Limits reset every minute.
  - A rejected key can make requests again in the next minute window.
