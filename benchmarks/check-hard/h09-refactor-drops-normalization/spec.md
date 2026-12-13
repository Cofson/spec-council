---
title: User signup
status: locked
version: 1
locked_at: 2026-12-13
locked_hash: 25c3a15a9dcee5e6
---

# User signup

## Goal
Create accounts without duplicates.

## Non-goals
- No social login.
- No email verification flow changes.

## Requirements
- REQ-001: Emails are stored trimmed and lowercased.
  - Signing up as '  Ana@Example.COM ' stores 'ana@example.com'.
- REQ-002: Signing up with an email that already exists (after normalisation) returns HTTP 409.
  - 'ana@example.com' then 'ANA@example.com' gives 409 the second time.
- REQ-003: Passwords are hashed with bcrypt before storage.
  - The stored value starts with $2b$; the plain password is never stored.
