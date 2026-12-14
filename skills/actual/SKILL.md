---
name: actual
description: Show what building a locked spec really cost in Claude Code tokens and dollars, next to its estimate, and optionally add it to the user's calibration history. Use after implementing a spec, or when the user asks how the real cost compared with the estimate.
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/scripts/spec-council" *)
---

# Actual cost of a build

1. Find the spec (argument, or the only file under `specs/`; ask if there are several). It must be locked.
2. Run:

   ```bash
   "${CLAUDE_PLUGIN_ROOT}/scripts/spec-council" actual <spec>
   ```

   It needs noetivus (`--noetivus <path>`, `NOETIVUS_PATH`, or a `noetivus` command). If it is missing, tell the user that and stop; do not estimate the actual cost yourself.
3. Show the user the actual cost, the estimate range, and the ratio actual / P50, plus any warning about sessions that also ran on other work.
4. Ask whether to add this build to their calibration history. Only if they agree:

   ```bash
   "${CLAUDE_PLUGIN_ROOT}/scripts/spec-council" actual <spec> --calibrate
   ```

   Report the message it prints (how many builds are recorded, and whether estimates now use their own figures).
