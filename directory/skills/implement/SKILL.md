---
name: implement
description: Implement a locked spec requirement by requirement, on its own spec/<id> branch, referencing requirement IDs in code comments and commits. Use when the user asks to build what a spec describes.
---

# Implement against a spec

> Needs the `spec-council` command line tool (Python 3.11+). If `spec-council --help` fails, stop and point the user to the install section of https://github.com/cofson/spec-council#install. Do not install it yourself.

0. Check that Claude Code was started in the repository root: `git rev-parse --show-prefix` must print an empty line. If it fails or prints a path, tell the user that the build's cost will not be measured from this session (`/spec-council:actual` counts sessions started inside the repository) and ask whether to continue anyway or restart Claude Code from the project root.
1. Read the spec. If its status is not `locked`, tell the user and ask whether to lock it first (`/spec-council:lock`) or proceed on the draft.
2. Work on the spec's own branch, `spec/<id>` (`<id>` is the `id:` in the spec's frontmatter). The build's actual cost is measured on that branch, so this matters:
   - Check the current branch with `git rev-parse --abbrev-ref HEAD`.
   - Already on `spec/<id>`: continue.
   - Otherwise, if `git status --porcelain` shows uncommitted work, **ask the user before switching** and do nothing else until they answer.
   - Then `git switch spec/<id>` if it exists, else `git switch -c spec/<id>`.
3. Make a short plan that maps each requirement ID to the files you will change. Show it before writing code if the change is large.
4. Implement only what the requirements ask. Anything listed under Non-goals stays out, even if it seems useful; mention such ideas to the user instead.
5. Reference requirement IDs where it helps a reviewer:
   - commit messages: `REQ-002: return 429 with Retry-After`
   - the commit that **completes** a requirement also has the trailer `Spec-Finished: REQ-002` as its last paragraph (several IDs: separated by commas), for example `git commit -m "REQ-002: return 429" -m "Spec-Finished: REQ-002"`. The budget forecast counts finished requirements by this trailer, so add it only when the requirement is done
   - a short comment at the main place a requirement is implemented
   - test names or docstrings for the acceptance criteria
6. Write tests for the acceptance criteria where the project has tests.
7. When done, run `/spec-council:check` once. Fix what it reports as missing or partial in **one** round, then stop and show the user the result. Do not loop check → fix → check on your own; a "missing" that survives one fix usually needs the user's judgement (the spec may be wrong, or the reviewers may lack context).
8. Make one commit per logical step, not a commit per small cleanup. Ask before committing if the user has not said to commit. Never push and never add AI attribution lines (such as `Co-Authored-By`) to commits.
9. If the budget guard adds a note, follow it: at 80%, finish and commit the current requirement before starting another. If it stops the build, do not look for a way around it; only the user can raise the budget, in their own terminal. After a stop, only plain `git status`, `git diff`, `git add` and `git commit -m` work, one command per call.
10. Suggest `/spec-council:actual` to see what the build cost against its estimate.
