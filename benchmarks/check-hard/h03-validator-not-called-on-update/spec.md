---
title: Product catalog writes
status: locked
version: 1
locked_at: 2026-12-13
locked_hash: b19eefb31f3e77a6
---

# Product catalog writes

## Goal
Let staff create and edit products safely.

## Non-goals
- No bulk import.
- No image upload.

## Requirements
- REQ-001: Creating a product validates name (1–120 chars) and price (> 0).
  - POST with price 0 returns HTTP 400.
- REQ-002: Updating a product applies the same validation as creating one.
  - PUT with price -5 returns HTTP 400 and the product is unchanged.
- REQ-003: Only users with the staff role can create or update products.
  - A non-staff user gets HTTP 403 on POST and PUT.
