---
title: Role change audit
status: locked
version: 1
locked_at: 2026-12-13
locked_hash: 8b237dcf5206f878
---

# Role change audit

## Goal
Record who changed whose permissions.

## Non-goals
- No changes to login or authentication.
- No audit UI.

## Requirements
- REQ-001: Only admins can change a user's role.
  - A non-admin gets HTTP 403.
- REQ-002: Every role change writes an audit entry with actor, target user, old role, new role and time.
  - Changing bob from viewer to editor records old role viewer and new role editor.
- REQ-003: Audit entries cannot be edited or deleted through the API.
  - There is no update or delete endpoint for audit entries.
