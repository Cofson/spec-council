---
name: new
description: Start a new spec for a feature or change, with requirement IDs and acceptance criteria. Use when the user wants to write a spec before code.
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/scripts/spec-council" *)
---

# Start a spec

1. Ask for the title if the user did not give one, plus what the feature should do. Keep it to one question.
2. Create the file from the template:

   ```bash
   "${CLAUDE_PLUGIN_ROOT}/scripts/spec-council" new "<title>"
   ```

   This writes `specs/<slug>.md`. Use `--out <path>` if the user named a path.
3. Fill the template with the user's intent, in their words where possible:
   - **Goal**: the problem and who has it, two or three sentences.
   - **Non-goals**: what this deliberately does not do. Ask if unclear; agents use this to spot scope creep.
   - **Requirements**: one bullet per requirement, `- REQ-001: ...`, each with at least one indented acceptance criterion someone can check.
   - **Open questions**: anything undecided. Do not invent answers.
4. Run the linter and fix every error:

   ```bash
   "${CLAUDE_PLUGIN_ROOT}/scripts/spec-council" lint specs/<slug>.md
   ```

5. Tell the user the next step: review it with `/spec-council:review`, or lock it with `/spec-council:lock` if they are happy.
