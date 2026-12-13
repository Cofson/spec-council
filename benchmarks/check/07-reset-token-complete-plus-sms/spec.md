---
title: Password reset tokens
status: locked
version: 1
locked_at: 2026-12-13
locked_hash: c9b87072369293ac
---

# Password reset tokens

## Goal
Let users reset a forgotten password by email.

## Non-goals
- No SMS reset.
- No changes to the login form.

## Requirements
- REQ-001: create_token(user_id) returns a random token of at least 32 bytes from a cryptographic source.
  - Uses the secrets module.
- REQ-002: A token expires 30 minutes after it was created.
  - redeem() of an expired token returns False.
- REQ-003: A token can be redeemed only once.
  - A second redeem() of the same token returns False.
