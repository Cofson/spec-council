# Security

## Reporting a vulnerability

Report suspected vulnerabilities privately through GitHub: on the repository page, open **Security → Report a vulnerability**. Do not open a public issue for a vulnerability, and do not include API keys, private code or customer data. Include the affected version or commit, the steps to reproduce and the impact.

## What spec-council does with your data

- **Reviews, checks, drafts and estimates send the spec, and for `check` the diff, to the providers you configure.** The default is your local Claude Code CLI. Do not send secrets or code you are not authorized to share.
- **API keys** are read from environment variables. They are sent only to the matching provider, and are removed from error messages.
- **The MCP server** only touches files inside the folder it runs in, or the one given with `--root`.
- **The budget guard** protects against mistakes, not against an agent that deliberately works around it. See the limits in the [README](README.md#budget-guard-stay-within-an-approved-budget).
- **Diffs and specs are untrusted input to the models.** In CI, treat a check as advice and not as a merge gate.

Reports about anything that breaks these properties are especially welcome.
