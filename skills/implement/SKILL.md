---
name: implement
description: Implement a locked spec requirement by requirement, referencing requirement IDs in code comments and commits. Use when the user asks to build what a spec describes.
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/scripts/spec-council" *) Bash(git status *) Bash(git diff *) Bash(git add *) Bash(git commit *)
---

# Implement against a spec

1. Read the spec. If its status is not `locked`, tell the user and ask whether to lock it first (`/spec-council:lock`) or proceed on the draft.
2. Make a short plan that maps each requirement ID to the files you will change. Show it before writing code if the change is large.
3. Implement only what the requirements ask. Anything listed under Non-goals stays out, even if it seems useful; mention such ideas to the user instead.
4. Reference requirement IDs where it helps a reviewer:
   - commit messages: `REQ-002: return 429 with Retry-After`
   - a short comment at the main place a requirement is implemented
   - test names or docstrings for the acceptance criteria
5. Write tests for the acceptance criteria where the project has tests.
6. When done, run `/spec-council:check` once. Fix what it reports as missing or partial in **one** round, then stop and show the user the result. Do not loop check → fix → check on your own; a "missing" that survives one fix usually needs the user's judgement (the spec may be wrong, or the reviewers may lack context).
7. Make one commit per logical step, not a commit per small cleanup. Ask before committing if the user has not said to commit.
