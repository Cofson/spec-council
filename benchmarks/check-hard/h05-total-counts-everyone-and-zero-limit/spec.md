---
title: Orders listing
status: locked
version: 1
locked_at: 2026-12-13
locked_hash: 47c875fd677fb15c
---

# Orders listing

## Goal
Customers page through their own orders.

## Non-goals
- No sorting.
- No CSV export.

## Requirements
- REQ-001: limit defaults to 20 and is capped at 100.
  - limit=500 returns 100 orders at most.
- REQ-002: limit below 1 or a negative offset is rejected with HTTP 400.
  - limit=0 returns 400; offset=-1 returns 400.
- REQ-003: The response total is the number of orders belonging to this customer.
  - A customer with 3 orders sees total 3, whatever other customers have.
- REQ-004: Customers only ever see their own orders.
  - Orders of another customer never appear in the list.
