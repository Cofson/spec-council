---
title: Login rate limit
status: locked
version: 1
locked_at: 2026-12-13
locked_hash: 9659bdee7bb755cb
---

# Login rate limit

## Goal
Slow down password guessing on the login endpoint.

## Non-goals
- No CAPTCHA.
- No account lockout.

## Requirements
- REQ-001: Each username may attempt login at most 10 times per 60-second window.
  - The 11th attempt inside the window is rejected with HTTP 429.
- REQ-002: A new window starts when 60 seconds or more have passed since the current window started.
  - An attempt at exactly start + 60 s starts a new window and is allowed.
- REQ-003: Rejected attempts do not count toward the limit.
  - After the limit is hit, further rejected attempts do not delay the next window.
