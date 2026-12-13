---
title: Paginated orders API
status: locked
version: 1
locked_at: 2026-12-13
locked_hash: 364cd15b43f8f5c0
---

# Paginated orders API

## Goal
List a customer's orders page by page.

## Non-goals
- No sorting options.
- No filtering by status.

## Requirements
- REQ-001: GET /orders accepts limit and offset query parameters.
  - Defaults: limit=20, offset=0.
- REQ-002: limit is capped at 100.
  - limit=500 returns at most 100 orders.
- REQ-003: The response includes total, the number of orders the customer has.
  - total is the same on every page.
