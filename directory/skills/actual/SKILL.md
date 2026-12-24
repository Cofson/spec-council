---
name: actual
description: Show what building a locked spec really cost in Claude Code tokens and dollars, next to its estimate, and optionally add it to the user's calibration history. Use after implementing a spec, or when the user asks how the real cost compared with the estimate.
---

# Actual cost of a build

> Needs the `spec-council` command line tool (Python 3.11+). If `spec-council --help` fails, stop and point the user to the install section of https://github.com/cofson/spec-council#install. Do not install it yourself.

1. Find the spec (argument, or the only file under `specs/`; ask if there are several). It must be locked.
2. Run:

   ```bash
   spec-council actual <spec>
   ```

   It needs noetivus (`--noetivus <path>`, `NOETIVUS_PATH`, or a `noetivus` command). If it is missing, tell the user that and stop; do not estimate the actual cost yourself.
   The build window ends at the last commit on the spec branch, so commit the build first. If the user built without committing, add `--until now`.
3. Show the user the total, split into preparation (spec and reading the code, before the lock) and build, the line saying where the window ends, the estimate range, and the ratio actual / P50, the budget section if there is one (raises, warnings, stops, what was left), plus any warning about sessions that also ran on other work.
4. Ask whether to add this build to their calibration history. Only if they agree:

   ```bash
   spec-council actual <spec> --calibrate
   ```

   Report the message it prints (how many builds are recorded, and whether estimates now use their own figures).
