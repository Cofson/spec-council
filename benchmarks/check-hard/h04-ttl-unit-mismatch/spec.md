---
title: Magic login links
status: locked
version: 1
locked_at: 2026-12-13
locked_hash: 4e29955b09d986c9
---

# Magic login links

## Goal
Let users sign in with a one-time link sent by email.

## Non-goals
- No password changes.
- No SMS links.

## Requirements
- REQ-001: A link token is 32+ bytes from a cryptographic random source.
  - Uses secrets.token_urlsafe or equivalent.
- REQ-002: A link expires 30 minutes after it is issued.
  - A link used 29 minutes after issue works; one used 31 minutes after issue fails.
- REQ-003: A link works only once.
  - Using the same link twice fails the second time.
