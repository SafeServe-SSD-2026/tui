# SafeServe TUI

Python terminal client for SafeServe with token login, an authenticated menu,
backend resource reads, and order opening. Domain validation belongs to
the backend. Dish, table and order screens remain read-only; a separate
action opens an order.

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
  Exhausting the answers fails the test instead of waiting for interactive
  input.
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

The shell connects terminal input, authentication, and the menu builder.
Current automated tests require no server, database, or credentials.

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

After login, `ApiClient.list_dishes()`, `ApiClient.list_tables()` and
`ApiClient.list_orders()` send protected GET requests to
`/api/v1/restaurant/dishes/`, `/api/v1/restaurant/tables/` and
`/api/v1/restaurant/orders/`, respectively. The current backend returns
unpaginated lists of objects. Empty lists are accepted; incompatible structures
raise `ApiError`.
The client returns all received objects unchanged, including unavailable
dishes, and leaves restaurant domain validation to the backend.

Choose `4) Orders` to reload orders and return to the workspace menu.
Each order shows Order ID, Table ID, Seats and Total. Its nested rows show
Item ID, Order ID, Dish ID, Dish name and Quantity. Table and dish values are
IDs; the screen does not fetch other resources to enrich them. Both lists
keep their received order. Total remains the received integer, including zero,
without currency, conversion or recalculation.

An empty order list shows `No orders available.` An order with no rows shows
`No items in this order.` Required fields and exact protocol types are checked
before displaying any records; incompatible nested data rejects the entire
response with a safe error. Boolean values cannot stand in for integers.
Extra fields are preserved by the client and omitted from the screen.
The screen does not duplicate numeric limits or business relationships.
There is no cache, order editing, filtering or pagination.

Order tests exercise the real client and menu with simulated network and
terminal I/O, including authentication failures, malformed nested responses,
terminal controls, retry and interruption cleanup. They do not prove a live
authenticated backend flow.


## Open an order

Choose `5) Open order` after login. Enter `Table ID` (the backend ID, not
its displayed table number), then `Seats`. Leaving either field empty cancels
and returns to the menu without sending a request. Non-integer input repeats
only that field. Integer parsing does not check ranges, table existence or
whether a table already has an order; those rules belong to the backend.

`ApiClient.create_order(table, seats)` sends one authenticated POST to
`/api/v1/restaurant/orders/` with JSON `{"table": table, "seats": seats}`.
It does not fetch tables or orders before sending. The backend permits
`managers` and `waiters` to open orders. A missing local token prevents any
network request.

Confirmation requires HTTP 201 and an object with integer `table` and `seats`
fields; booleans are rejected. The creation response has no order ID, items
or total. The confirmation shows only Table ID and Seats, then returns to the
menu. Select `4) Orders` to consult orders; no ID is inferred from a list.

A 401 returns to sign in, while a 403 preserves authentication. Rejections
remain distinct from service failures. Timeouts, connection failures,
unexpected success/redirect statuses and incompatible responses leave the
outcome unconfirmed: the backend may already have created the order.
Consult `4) Orders` before trying again. An interrupted POST reports the same
uncertainty and exits with session cleanup. The client never retries the POST
automatically. EOF or Ctrl+C during input exits with the usual cleanup.

Creation tests use the real API client, request preparation, menu and shell
with simulated network and terminal I/O. They cover cancellation, syntax
correction, server rejections, authentication, unconfirmed outcomes,
adversarial response types, secret-safe output and session cleanup. They do
not create real accounts or restaurant data or prove a live backend flow.

## Live demo: backend and TUI in two terminals

Start the backend in one terminal (keep it running):

```bash
cd /home/league/Desktop/SecureSoftwareDesign/project/django-backend
poetry install
poetry run python manage.py runserver 127.0.0.1:8000
```

For a fresh backend installation or pending migrations, run
`poetry run python manage.py migrate` in that backend directory before starting
the server. Reuse the existing database and accounts; do not reload demo
fixtures.

Start the TUI in a second terminal:

```bash
cd /home/league/Desktop/SecureSoftwareDesign/project/tui
poetry install
poetry run python -m safeserve_tui --server http://127.0.0.1:8000
```

Sign in using an existing active account. If the local demo account was created
with the values documented in `auth_demo.py`, use username `auth-demo` and
password `Maple!83-Cloud#61` (public local demo credentials only).
An active account must belong to `managers` or `waiters` to read restaurant
data; otherwise reads show `Access denied.` Existing lists may be empty.
No account or restaurant data is created by this walkthrough.

Demo: choose `2) Dishes`, `3) Tables`, then `2) Dishes` again. Each selection
reloads backend data and returns to the menu. Verify HTTP 200 in terminal 1:
`GET /api/v1/restaurant/dishes/` and `GET /api/v1/restaurant/tables/`.

After login, choose `0) Logout`: the username prompt should return. Log in
again, then choose `1) Exit`: the process should end after attempting remote
logout.
Try an invalid menu choice to see the menu again. EOF or Ctrl+C also exits.
Passwords stay hidden. A failed login allows another attempt; a failed remote
logout reports an error while local authentication remains cleared.
`--server` is mandatory. The application uses real HTTP and backend data;
only automated tests simulate network I/O. There is no application demo data.
Dishes show id, name, category, price and available, including unavailable
dishes; tables show id and number. Both keep server order. Prices remain
received integers without currency or conversion. Empty lists are explicit.
Incompatible fields are rejected and nonprintable characters are escaped.
A 401 returns to login; a 403 keeps authentication. To show recovery, stop
the backend with Ctrl+C, select `2`, restart the backend, then select `2`.


## Terminal presentation

Sign-in and workspace panels separate session actions, resource reads
and order opening.
Dish, table and order screens show a record count and aligned fields in cards,
with explicit empty states and a refresh hint. Content wraps to the terminal
width without truncating values. The interface uses plain ASCII frames,
preserves scrollback, and needs no color support or extra dependencies.
Choices 0 through 4 retain their actions; choice 5 opens an order.
