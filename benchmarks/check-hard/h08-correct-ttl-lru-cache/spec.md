---
title: TTL LRU cache
status: locked
version: 1
locked_at: 2026-12-13
locked_hash: 005f9bda720ef858
---

# TTL LRU cache

## Goal
Cache expensive lookups in memory.

## Non-goals
- No persistence.
- No cross-process sharing.

## Requirements
- REQ-001: The cache holds at most max_size entries and evicts the least recently used one when full.
  - With max_size 2: set a, set b, get a, set c evicts b.
- REQ-002: An entry expires ttl seconds after it was last written.
  - get() of an expired entry returns the default and removes it.
- REQ-003: get() and set() are safe to call from several threads.
  - All access to internal state happens under one lock.
- REQ-004: Reading an entry marks it as recently used.
  - A get() moves the entry to the most-recently-used end.
