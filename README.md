# SafeServe TUI

Python terminal client for SafeServe. The repository currently contains an
application skeleton and one bootstrap test. Interactive flows, HTTP requests,
and domain behavior are not implemented yet. Domain validation belongs to the
backend; the client will handle terminal input and API responses.

## Installation

Use Python 3.14 and Poetry. From this repository's root:

```bash
poetry install
```

Dependencies are declared in `pyproject.toml` and pinned in `poetry.lock`.
The current tests do not require a running backend.

## Tests

```bash
poetry run pytest
```

Pytest collects from `tests/` and reports coverage for `safeserve_tui`.
The current bootstrap test checks that importing the skeleton does not read
input, write to the terminal, or make HTTP requests. Coverage of empty modules
does not show that the TUI is complete or meet the course's >90% target for
implemented behavior.

## Current structure

```text
safeserve_tui/
  __main__.py
  app.py
  api.py
  domain.py
  menu.py
tests/
  conftest.py
  test_bootstrap.py
```

The application modules are placeholders. The other test files in `tests/`
are placeholders too. New client behavior should be tested against observable
results, with terminal and network I/O isolated in tests.

## Continuous integration

GitHub Actions runs `.github/workflows/ci.yml` for pull requests, pushes to
`main`, and manual dispatch. It validates the lockfile, installs dependencies,
and runs `poetry run pytest`.
