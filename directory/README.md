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

## Data and privacy

The plugin itself collects nothing and sends nothing anywhere: it has no server, no telemetry and no account.
The skills run the `spec-council` CLI on your machine, which reads your spec files and your git diff and writes
results under `runs/` in your project.

Where your spec or diff goes depends on the reviewer you configure:

- By default (no `.spec-council.toml`), reviewers run through your local Claude Code CLI, under your own Claude account.
- If you set an API provider in `.spec-council.toml` (`anthropic`, `openai` or `gemini`), the CLI sends the spec,
  and for `check` the diff, to that provider's API with your own key. That provider's terms and retention apply.

Cost reports (`estimate`, `actual`) read Claude Code's local transcripts on your machine and stay local.

Support and bug reports: https://github.com/cofson/spec-council/issues
