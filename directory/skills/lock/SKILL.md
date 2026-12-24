---
name: lock
description: Lock an approved spec so implementation and checks run against a fixed version (bumps version, records a requirements hash). Use when the user says the spec is approved or final.
---

# Lock a spec

> Needs the `spec-council` command line tool (Python 3.11+). If `spec-council --help` fails, stop and point the user to the install section of https://github.com/cofson/spec-council#install. Do not install it yourself.

1. Confirm with the user that the spec is approved; locking is the point where it becomes the contract for the code.
2. Lint, then lock:

   ```bash
   spec-council lint <spec>
   spec-council lock <spec>
   ```

3. Report the new version and hash. Suggest committing the locked spec on its own commit, e.g. `spec: lock <title> v<N>`, so reviewers can see it.
4. If the requirements change later, the spec shows as "changed after locking" until it is locked again.
