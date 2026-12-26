# Contributing

Thanks for helping. spec-council is licensed under the [Apache License 2.0](LICENSE); contributions are accepted under the same license.

## Getting started

Python 3.11 or newer. The package has no runtime dependencies.

```bash
pip install -e ".[dev]"
pytest
```

The tests run offline with a mock provider and need no API keys. Larger changes start as a spec in `specs/`, written and locked with spec-council itself.

Open a pull request with a focused change: the problem, the change, tests, and any limitation it leaves. Never commit API keys, private code or reports made from it. Discuss larger features in an issue first.

## Most useful contributions

1. **Benchmark cases that reviewers miss.** Add a folder with `spec.md`, `change.diff` and `expected.json`; see [docs/benchmark.md](docs/benchmark.md). A planted bug that `check` does not catch is the most valuable one.
2. **Calibration from real builds.** Compare `estimate` with `actual` and report the size classes and totals, without code or prompts. L, XL and larger repositories are not represented yet.
3. **Clearer wording** wherever the README or a command left you guessing.
