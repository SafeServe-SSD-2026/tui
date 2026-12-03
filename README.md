# SafeServe TUI

Python terminal client for SafeServe. The repository currently contains a
reusable menu engine and the remaining application skeleton. Interactive
restaurant workflows and HTTP requests are not implemented yet.

Domain validation belongs to the backend. The client will collect user input,
send API requests, and display responses.

## Installation

Use Python 3.14 and Poetry. From the repository root:

```bash
poetry install
```

Dependencies are declared in `pyproject.toml` and pinned in `poetry.lock`.
The current tests do not require a running backend.

## Tests

```bash
poetry run pytest
```

Pytest collects tests from `tests/` and reports coverage for `safeserve_tui`.

The bootstrap test checks that importing modules does not read input, write
to the terminal, or make HTTP requests. Menu tests cover validation,
rendering, action selection, immutability, and builder reuse.

The course requires coverage strictly greater than 90%. Coverage reported
for empty modules does not demonstrate completion of the application.

Shared fixtures in `tests/conftest.py`:

- `scripted_input`: supplies answers to `input()` and records calls.
  Exhausting the answers fails the test instead of waiting for interactive input.
- `sample_dish`: provides fresh local sample data for each test.
  It does not represent an agreed API contract.
- Use pytest's built-in `capsys` fixture to check output.

Develop new behavior using Red → Green → Refactor. Verify observable results
and error cases. After implementation, add adversarial tests to challenge
the behavior, retain tests that expose defects, and fix those defects before
rerunning the full suite.

Isolate terminal and network I/O in tests.

## Reusable menus

`menu.py` provides `MenuHeader`, `MenuEntry`, `Menu`, and `MenuBuilder`.

Headers and labels must be nonblank strings. Each entry has a callable action,
which is invoked without arguments. Menu configuration is immutable, and
supplied entry lists are copied to tuples. Actions may update application
state when selected.

```python
from safeserve_tui.menu import MenuBuilder, MenuHeader


def show_help():
    print("Choose a numbered option.")


menu = (
    MenuBuilder(MenuHeader("Main menu"))
    .with_entry("Help", show_help)
    .build()
)

print(menu.render(), end="")
menu.select(0)
```

Choices start at zero. `render()` returns text without writing to the terminal.
`select()` accepts an integer index and invokes only the selected action.

Invalid types raise `TypeError`. Blank values, empty menus, and out-of-range
choices raise `ValueError`. Boolean indices are rejected. Action exceptions
propagate to the caller for application-level handling.

The builder is reusable: `build()` does not clear its entries. Later additions
do not change menus that have already been built.

Input parsing, application navigation, and backend calls remain outside
this module.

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
  test_menu.py
```

The menu engine is implemented. The remaining application modules and their
corresponding test files are placeholders.

An interactive application is not available yet. Current tests require no
server, database, or credentials.

## Continuous integration

GitHub Actions runs `.github/workflows/ci.yml` for pull requests, pushes to
`main`, and manual dispatch.

The job sets up Python 3.14 and Poetry 2.5.2, validates the lockfile, installs
dependencies, and runs `poetry run pytest`. Installation or test failures
fail the job.

Coverage is reported through the pytest configuration. A minimum coverage
threshold is not enforced yet during initial development.

## Token authentication

`ApiClient.login(username, password)` posts credentials unchanged to
`/api/v1/auth/login/` and keeps the returned `key` only in memory using
`Authorization: Token <key>`. Cookies are discarded before and after requests.
Use `_request(..., requires_auth=True)` for protected requests; without a token
it fails before contacting the backend. `authenticated` describes local state.
A 401 clears that state; a 403 preserves it. `logout()` posts to
`/api/v1/auth/logout/` when authenticated and always clears local state, while
remote failures still raise an error. Without a token, logout is local only.

## Resource reads

After login, `ApiClient.list_dishes()` and `ApiClient.list_tables()` send
protected GET requests to `/api/v1/restaurant/dishes/` and
`/api/v1/restaurant/tables/`. The current backend returns unpaginated lists
of objects. Empty lists are accepted; incompatible structures raise `ApiError`.
The client returns all received objects unchanged, including unavailable dishes,
and leaves restaurant domain validation to the backend.
