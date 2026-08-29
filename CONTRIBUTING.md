# Contributing

## Development setup

Use Python 3.11 or newer and the frozen environment:

```bash
uv sync --frozen --extra dev
```

Run the complete local gate before opening a pull request:

```bash
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy
.venv/bin/bandit --configfile pyproject.toml --recursive src
.venv/bin/pytest
.venv/bin/python -m build --no-isolation
```

New behavior must start with a failing test. Keep benchmark development and held-out data separate,
record exact model and dependency versions, and never tune against held-out results.

## Pull requests and releases

Changes reach `main` through reviewed pull requests with all required CI checks passing. Releases
use protected, signed annotated tags. Package version `0.4.0a1` maps to tag
`v0.4.0-alpha.1`; ordinary commits must not publish releases.

By contributing, you agree that your contribution is licensed under Apache License 2.0.
