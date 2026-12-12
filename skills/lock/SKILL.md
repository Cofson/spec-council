---
name: lock
description: Lock an approved spec so implementation and checks run against a fixed version (bumps version, records a requirements hash). Use when the user says the spec is approved or final.
---

# Lock a spec

1. Confirm with the user that the spec is approved; locking is the point where it becomes the contract for the code.
2. Lint, then lock:

   ```bash
   PYTHONPATH="${CLAUDE_PLUGIN_ROOT}/src" python3 -m spec_council lint <spec>
   PYTHONPATH="${CLAUDE_PLUGIN_ROOT}/src" python3 -m spec_council lock <spec>
   ```

3. Report the new version and hash. Suggest committing the locked spec on its own commit, e.g. `spec: lock <title> v<N>`, so reviewers can see it.
4. If the requirements change later, the spec shows as "changed after locking" until it is locked again.
