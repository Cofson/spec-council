# spec-council (Claude directory edition)

This folder is the version of spec-council listed in the Claude plugin directory. It holds only the skills.
The skills call the `spec-council` command line tool, which you install separately.

## Before you use it

Install the spec-council CLI (Python 3.11 or newer) by following the install section of the main README:
https://github.com/cofson/spec-council#install

Check it works with `spec-council --help`.

## Skills

- `build`: the whole budgeted build, from plain English to spec, estimate, approval, lock, implementation, check, and estimate versus actual cost.
- `new`: start a spec with requirement IDs and acceptance criteria.
- `review`: multi-agent adversarial review of a spec, with a proposed revision.
- `lock`: lock an approved spec so implementation and checks run against a fixed version.
- `estimate`: tokens and cost to build a spec, per requirement (P50 and P90).
- `implement`: implement a locked spec requirement by requirement on its own branch.
- `check`: which requirements the current change covers, partly covers or misses.
- `actual`: what the build really cost, next to its estimate.

## How it differs from the full plugin

The full plugin (`/plugin marketplace add cofson/spec-council`) bundles the CLI and pre-approves its commands,
so it needs no separate install. This edition bundles no code and pre-approves nothing: Claude Code asks you
before it runs each `spec-council` or `git` command. The `benchmark` skill is only in the full plugin, because
it runs test cases that ship with it.

License: Apache-2.0.
