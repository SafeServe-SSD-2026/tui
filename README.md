# SafeServe TUI

Python terminal client for SafeServe with token login, an authenticated
menu, backend resource reads, dish creation, partial updates and deletion,
table creation, number updates and deletion, order opening, dish
addition, item quantity changes and explicit order deletion.
Domain validation
belongs to the backend. Resource screens remain read-only; separate actions
change dishes, tables, orders and their rows.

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

## Workspace presentation

The authenticated workspace uses a pure, data-only renderer. It keeps the
existing zero-based menu and dispatch contract, but groups choices into
Browse, Operate, Administration, and Session sections. Manager workspaces
expose choices 0-14; waiter workspaces expose 0-7. Empty roles and roles that
could not be acquired expose only Logout and Exit, with different messages.

The renderer targets an 80x24 minimum terminal and reports when the current
grid is smaller. It uses plain text, keeps keyboard input unchanged, and does
not read credentials, call the API, or mutate session state. Terminal resizing
is applied on the next rendered screen in the current prompt-based mode.
The app sends Unicode in logical order; BiDi shaping remains a terminal
emulator responsibility.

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

## Roles and session menus

After each successful login, the shell calls `ApiClient.acquire_roles()`
once, before displaying any operational action. Login still stores only the
token. The new method sends an authenticated GET without a payload to
`/api/v1/auth/user/`; only HTTP 200 confirms acquisition.

The profile must be an object with `roles`, a list containing only `waiters`
and `managers`, without duplicates. Other profile fields are ignored and
never retained or displayed. Roles are stored only in memory as a
`frozenset`; `None` means unavailable, while an empty set is a valid result.
Role order does not affect navigation.

| Acquired roles | Available choices |
| --- | --- |
| `managers`, including both groups | Existing complete menu, 0–14 |
| Only `waiters` | Existing choices 0–7 |
| Empty list | `No operational role`; only 0 Logout and 1 Exit |
| Acquisition failed or incompatible | `Roles unavailable`; only 0 Logout and 1 Exit if still authenticated |

Hidden choices are absent from dispatch as well as the panel. Menus are
rebuilt from the current session snapshot; a previous user's menu cannot
carry over. A new acquisition first discards previous roles, even on failure.
New login, logout, HTTP 401 and final cleanup clear roles with the token.
A 401 returns to sign in. A profile 403 keeps authentication with no
operational menu; an operation 403 keeps both authentication and roles.
Failures never imply a waiter or manager fallback. Sign out and sign in
again to acquire a new snapshot; there is no polling or automatic retry.

This menu is a navigation snapshot. Restaurant methods continue to send
requests without duplicating server authorization; the backend checks every
request, including group changes made after login.

Requires a backend implementing the current-user roles contract, verified
locally at commit `a4b782d3003851546a4ca78a97458e5144f632e1`.
An older backend without `roles` leaves only session actions available.
This local compatibility check does not establish a merge into remote main
or deployment. Tests simulate the agreed contract, network and terminal;
they do not prove live HTTP behavior or remote CI health.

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
keep their received order. Total is displayed in EUR with two decimals
(e.g. `1250` cents becomes `12,50 €`), including zero and negative values.
The backend alone calculates totals; the client only formats received cents.

An empty order list shows `No orders available.` An order with no rows shows
`No items in this order.` Required fields and exact protocol types are checked
before displaying any records; incompatible nested data rejects the entire
response with a safe error. Each row's `order` must match its parent order's
`id`, including the last row in the response. Boolean values cannot stand in
for integers.
Extra fields are preserved by the client and omitted from the screen.
The screen does not duplicate numeric limits or business relationships.
There is no cache, filtering or pagination.
Use the separate quantity action to update or remove a row.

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

Confirmation requires HTTP 201 and an object with integer `id`, `table` and
`seats` fields; booleans are rejected. Returned `table` and `seats` must match
the request exactly. A mismatch leaves creation unconfirmed, with no
continuation menu or dish addition. Consult `4) Orders` before trying again;
there is no automatic retry. The confirmation shows Order ID,
Table ID and Seats, then offers `0) Return to menu` and
`1) Add dish to this order`. Return sends no request. Add passes the returned
ID directly to the dish addition flow; an invalid choice repeats these
options without creating another order. No ID is inferred from a list.
A missing or incompatible ID leaves creation unconfirmed and offers no
transition. Consult `4) Orders` before trying again.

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


## Add a dish to an order

Choose `6) Add dish to order` and enter Order ID, or select
`1) Add dish to this order` after opening an order. Both entries share the
same flow: show Order ID, then ask for Dish ID and Quantity. Invalid integer
syntax repeats only that field. Empty input cancels without sending a POST;
the order is kept. Ranges, availability, existence and permissions belong to
the backend.

`ApiClient.add_order_item(order, dish, quantity)` sends one authenticated POST
to `/api/v1/restaurant/order-items/` with exactly `order`, `dish`, `quantity`.
It performs no GET beforehand. Confirmation requires HTTP 201 and an object
with exact integer `id`, `order`, `dish`, `quantity` fields and string
`dish_name`; booleans cannot replace integers. Order and dish must match the
request. Extra fields are omitted from the screen, and terminal controls in
the dish name are escaped.

The confirmation shows Item ID, Order ID, Dish ID, Dish name and the resulting
Quantity. Adding an existing dish increments its quantity on the backend;
the returned quantity can differ from the increment sent. The client does
not calculate quantities or totals. After success, Return/Add options allow
another addition to the same order. The ID is retained only inside this flow,
never across workspace visits, logout or application sessions.

A 401 returns to sign in; a 403 keeps authentication. Other errors return to
the workspace. Addition errors do not undo or cast doubt on an already
confirmed creation. Timeout, network/service failure, incompatible responses
and interruption during the POST leave the addition unconfirmed. Consult
`4) Orders` before trying again: an automatic retry could duplicate the
increment, so the client never retries. An interrupted POST then exits with
session cleanup. EOF or Ctrl+C during input also exits with cleanup.

Tests use real request preparation, client, menu and shell with simulated
network and terminal I/O. They cover both entries, repeated additions,
returned IDs and quantities, cancellation, invalid input, errors, malformed
responses, terminal controls, secrets, no retries and session isolation.
They do not prove live HTTP behavior, backend order/dish uniqueness or backend
CI health, and create no real users or restaurant data.

## Update or remove an order item

Choose `7) Update item quantity`. Enter Item ID, visible in `4) Orders`,
then New quantity. Use the row's Item ID, not Order ID or Dish ID. The new
quantity is absolute: entering 2 replaces the previous quantity with 2.
Entering 0 removes the row. Leaving either field empty cancels without a
request and returns to the workspace. Invalid integer syntax repeats only
that field. All integers are sent unchanged; the backend decides ranges,
availability and permissions. Unavailable dishes are not blocked locally.

For zero, the confirmation shows Item ID, `0) Cancel` and `1) Remove item`.
Invalid choices repeat the confirmation without contacting the backend.
Cancel returns to the workspace; Remove sends one PATCH. Nonzero quantities
send one PATCH immediately after input.

`ApiClient.update_order_item_quantity(item_id, quantity)` sends an
authenticated PATCH to `/api/v1/restaurant/order-items/{id}/` with exactly
`{"quantity": quantity}`. It performs no preliminary GET, PUT or DELETE.
Without a local token, no request is sent. Nonzero updates require HTTP 200
and an object containing exact integer `id`, `order`, `dish`, `quantity` and
string `dish_name`; booleans are rejected. ID and quantity must match the
request. The confirmation shows only these fields with safe terminal output.
Extra fields are ignored by the screen. Zero requires HTTP 204, returns
`None` without parsing JSON and confirms only the removed Item ID.

Success and errors return to the workspace, except that 401 returns to sign
in. A 403 keeps authentication. Other rejections never confirm a change.
Timeouts, network/service failures and incompatible responses leave the
outcome unconfirmed: consult `4) Orders` before trying again. There is no
automatic retry. An interruption during PATCH gives the same warning, then
exits with session cleanup. EOF or Ctrl+C during input also exits with cleanup.
No selection persists across workspace visits or sessions. The client does
not recalculate quantities, prices or totals.

Quantity tests exercise the real client, request preparation, menu and shell
with simulated terminal/network I/O, including adversarial responses,
confirmation loops, secret-safe errors, explicit retries and cleanup. They
create no real users or restaurant data and do not prove live HTTP or CI.

## Create a dish

Choose `8) Create dish` after login. This operation requires membership in
`managers`; the backend checks permissions. The action is available in manager
menus. Enter Name and Category code as text. The guide lists APP (Appetizer),
FIR (First Course), MAI (Main Course), DES (Dessert) and DRI (Drink). Text is
sent exactly as entered, without normalization or local category validation.
Enter Price in EUR with exactly two decimals, e.g. `12,50` or `12.50`.
ASCII digits and an optional leading `+` or `-` are accepted. Spaces, currency
symbols, thousands separators, scientific notation and other precision are
rejected without normalization or rounding. Invalid syntax repeats only Price
without restaurant requests. Zero, negative and large valid amounts are
converted exactly; ranges and all domain rules belong to the backend.
Internally and in API JSON, prices remain integer cents: `12,50` sends `1250`.
An exactly empty price cancels; `0,00` sends `0`.

For availability, enter exactly `0` (Unavailable) or `1` (Available). Other
choices repeat this field without network access. An exactly empty field at
any step cancels and returns to the workspace without a POST. Price zero and
unavailable (`False`) are values, not cancellation.

`ApiClient.create_dish(name, category, price, available)` sends one protected
POST to `/api/v1/restaurant/dishes/` with only these four fields and no prior
GET. A missing local token prevents network access. Confirmation requires
HTTP 201 and an object containing exact integer id/price, string name/category
and boolean available; booleans cannot replace integers. The panel shows all
five returned fields, formatting price in EUR with two decimals, safely
escaping terminal controls and omitting extras.
Returned text may reflect backend normalization. Success returns to the
workspace; choose `2) Dishes` to reload. There is no cache or automatic repeat.

A 401 returns to sign in; a 403 keeps authentication. Other rejections never
confirm creation. Timeouts, service failures, incompatible responses and an
interrupted POST leave the outcome unconfirmed: consult `2) Dishes` before
trying again. The client never retries automatically. An interrupted POST
then exits with normal session cleanup. EOF or Ctrl+C during input also exits
with cleanup.

Tests exercise the real client, request preparation, menu and shell with
simulated network and terminal I/O, including adversarial responses, explicit
retries, secrets and cookie cleanup. They create no real users or restaurant
data and do not prove live HTTP behavior or remote CI health.

## Update a dish

Choose `9) Update dish` after login. This operation requires membership in
`managers`; the backend checks permissions. The action is available in manager
menus. Enter Dish ID as an integer; empty input cancels. Invalid integer syntax
repeats only that field.

For the subsequent Name, Category code, Price and Availability fields,
**empty input means leave unchanged**. This screen cannot set an empty string.
Nonempty text is sent exactly as entered, without stripping, uppercasing or
local category checks. The category guide shows APP (Appetizer), FIR (First
Course), MAI (Main Course), DES (Dessert) and DRI (Drink). Price uses the
same EUR syntax as Create dish: `12,50` or `12.50`, exactly two decimals,
ASCII digits and an optional leading sign, without local domain ranges.
Invalid monetary syntax repeats only Price. Valid input converts exactly to
integer cents for the API. An exactly empty price is omitted; `0,00` sends `0`.
Availability accepts exactly `0` (Unavailable),
`1` (Available) or empty (unchanged); other choices repeat only this field.
Price zero and availability `False` are supplied values, not omissions.

If all fields are omitted, `No changes requested.` returns to the workspace
without a request. Otherwise a safe panel shows Dish ID and only the proposed
changes, with prices in EUR with two decimals, `0) Cancel` and
`1) Apply changes`. Invalid choices repeat the
confirmation without network access. Cancel returns without a request.
Apply sends one PATCH and returns to the workspace after its result.

`ApiClient.update_dish(dish_id, name=None, category=None, price=None,
available=None)` omits fields whose value is `None`. It sends one protected
PATCH to `/api/v1/restaurant/dishes/{id}/` with only supplied fields. An empty
update raises `ApiError` before network access. A missing token also prevents
network access. There is no preliminary GET, cache or optimistic update.
The backend restricts detail changes for dishes present in orders, while
allowing availability changes. A refusal is handled as received; the client
never retries with a reduced payload. The user can explicitly start a new
update supplying only Availability.

Confirmation requires HTTP 200 and a complete object with exact integer
id/price, string name/category and boolean available. Boolean values cannot
replace integers, and the returned ID must match Dish ID. Missing fields,
wrong types, a different ID or unexpected status raise `InvalidResponseError`.
The result panel shows all five returned values, formatting price in EUR
with two decimals, with terminal controls escaped and extra fields omitted.
Returned text may reflect backend normalization; it need not equal the input.
Choose `2) Dishes` to reload.

A 401 returns to login; a 403 keeps authentication. Other rejections never
confirm an update. Timeout, network/service failures and incompatible responses
leave the outcome unconfirmed: consult `2) Dishes` before trying again.
There is no automatic retry. An interruption during PATCH gives the same
warning, then exits with session cleanup. EOF or Ctrl+C during input also
exits with cleanup. Passwords and tokens remain hidden and cookies are cleared.

Update tests exercise the real client, request preparation, menu and shell
with simulated terminal/network I/O. They include partial payloads, validation,
confirmation loops, rejections, adversarial responses, explicit availability
changes after detail refusal, terminal controls and secret/cookie cleanup.
They create no real users or restaurant data and do not prove live HTTP or CI.

## Delete a dish

Choose `10) Delete dish` after login. This operation requires membership in
`managers`; the backend checks permissions. The action is available in manager
menus. Enter Dish ID as an integer; empty input cancels and invalid syntax
repeats only that field. All integers are sent unchanged, without local ranges
or preliminary GET requests.

The confirmation shows Dish ID, `0) Cancel` and `1) Delete dish`. It deletes
the dish, not an order item. Invalid choices repeat the confirmation without
network access. Cancel returns to the workspace without a DELETE.

`ApiClient.delete_dish(dish_id)` sends one authenticated DELETE to
`/api/v1/restaurant/dishes/{id}/` without a payload. A missing local token
prevents network access. Only HTTP 204 confirms deletion; the client returns
`None` without parsing JSON. Confirmation shows only the requested Dish ID.
Choose `2) Dishes` to reload. There is no cache or optimistic removal.

The backend rejects deletion with HTTP 400 when a dish appears in order rows.
The client handles this refusal without checking orders first, deleting rows
or changing availability. A 401 returns to login; a 403 keeps authentication.
Other rejections never confirm deletion. A 404 remains a refusal even if its
message says the dish was already deleted.

Timeouts, network/service failures and unexpected responses leave the outcome
unconfirmed: consult `2) Dishes` before trying again. There is no automatic
retry. An interruption during DELETE gives the same warning, then exits with
session cleanup. EOF or Ctrl+C before sending exits with cleanup without
reporting an uncertain outcome. Passwords and tokens stay hidden and cookies
are cleared.

Deletion tests exercise the real client, request preparation, menu and shell
with simulated terminal/network I/O, including adversarial responses,
confirmation loops, explicit attempts after refusal and secret/cookie cleanup.
They create no real users or restaurant data and do not prove live HTTP or CI.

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
data; accounts without either role see `No operational role`.
Existing lists may be empty.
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
dishes; tables show id and number. Both keep server order. Prices and order
totals display EUR with two decimals and no thousands separators:
`1250` becomes `12,50 €`, `5` becomes `0,05 €`, `0` becomes `0,00 €`, and
`-5` becomes `-0,05 €`. This presentation preserves received values exactly;
internal values and API JSON remain integer cents. IDs, quantities, seats and
table numbers remain numbers. Empty lists are explicit.
Incompatible fields are rejected and nonprintable characters are escaped.
A 401 returns to login; a 403 keeps authentication. To show recovery, stop
the backend with Ctrl+C, select `2`, restart the backend, then select `2`.


## Terminal presentation

Sign-in and workspace panels separate session actions, resource reads
and creation/order actions.
Dish, table and order screens show a record count and aligned fields in cards,
with explicit empty states and a refresh hint. Content wraps to the terminal
width without truncating values. The interface uses plain ASCII frames,
preserves scrollback, and needs no color support or extra dependencies.
Choices retain their existing numbers: managers have 0–14 and
waiters have 0–7. Choice 13 deletes a table and choice 14 deletes
an order, both after explicit confirmation.


## Create a table

Choose `11) Create table` after login. This operation requires membership in
`managers`; the backend checks permissions. The action is available in manager
menus. Enter Table number as an integer. Empty input cancels and returns to the
workspace without a POST. Invalid integer syntax repeats only this field. Zero
and all other integers are sent unchanged; uniqueness and number ranges belong
to the backend. Table number identifies the displayed number, while Table ID is
the identity assigned by the backend. Tables have no seats, capacity or state
fields in this contract.

`ApiClient.create_table(number)` sends one authenticated POST to
`/api/v1/restaurant/tables/` with exactly `{"number": number}` and no prior
GET. A missing local token prevents network access. Confirmation requires
HTTP 201 and an object containing exact integer `id` and `number` fields;
booleans are rejected. The panel shows only the returned Table ID and Table
number, omitting extra fields. No identity or value is inferred locally.
Success returns to the workspace; choose `3) Tables` to reload. There is no
cache, order creation or additional transition.

A 401 returns to login; a 403 keeps authentication. A 400, including duplicate
or invalid numbers, never confirms creation or suggests an alternative number.
Timeouts, network/service failures, unexpected success/redirect statuses and
incompatible responses leave the outcome unconfirmed: consult `3) Tables`
before trying again. There is no automatic retry. An interruption during the
POST gives the same warning, then exits with session cleanup. EOF or Ctrl+C
before sending exits with cleanup without an uncertain outcome. Passwords and
tokens stay hidden, and cookies are cleared.

Tests exercise the real client, request preparation, menu and shell with
simulated network and terminal I/O. They cover cancellation, syntax, returned
IDs and numbers, rejections, adversarial responses, explicit retries, resource
guidance and secret/cookie cleanup. They create no real users or restaurant
data and do not prove live HTTP behavior or remote CI health.


## Update a table number

Choose `12) Update table` after login. Membership in `managers` is required;
the backend checks permissions. The action is available in manager menus. Enter
Table ID, the table's unchanged identity, then New table number, its proposed
displayed number. Both use the integer parser. Empty input in either field
cancels without a request and returns to the workspace. Invalid syntax repeats
only that field. Zero and all other integers are sent unchanged; ranges and
uniqueness belong to the backend.

The confirmation shows Table ID and New table number, with `0) Cancel` and
`1) Apply changes`. Invalid choices repeat this panel without network access.
Cancel returns to the workspace. Apply sends one PATCH, with no prior GET,
cache or optimistic update. It does not create tables or change order links.

`ApiClient.update_table(table_id, number)` sends an authenticated PATCH to
`/api/v1/restaurant/tables/{id}/` with exactly `{"number": number}`. Without a
local token, no request is sent. Confirmation requires HTTP 200 and an object
with exact integer `id` and `number` fields; booleans are rejected. Both must
match the request. Missing fields, incompatible types, mismatched values or
unexpected success/redirect statuses raise `InvalidResponseError`. Extra
fields are omitted from the screen. The result shows the returned Table ID
and Table number, then returns to the workspace. Choose `3) Tables` to reload.
This contract contains no seats, capacity, availability or state fields.

A 401 returns to login; a 403 keeps authentication. Rejections, including
400 for a duplicate number and 404 for a missing table, never confirm an
update or select another number. Timeout, network/service failures and
incompatible responses leave the outcome unconfirmed: consult `3) Tables`
before trying again. There is no automatic retry. An interruption during
PATCH gives the same warning, then exits with session cleanup. EOF or Ctrl+C
before sending exits with cleanup without an uncertain outcome. Passwords
and tokens remain hidden, and cookies are cleared.

Tests exercise the real client, request preparation, menu and shell with
simulated terminal/network I/O, including adversarial responses and explicit
retries after refusal. They create no real users or restaurant data and do
not prove live HTTP behavior or remote CI health.


## Delete a table

Choose `13) Delete table` after login. Membership in `managers` is required;
the backend checks permissions. The action is available in manager menus. Enter
Table ID, visible in `3) Tables`, not the displayed table number. Empty input
cancels and invalid integer syntax repeats only that field. All integers are
sent unchanged without local ranges.

The confirmation shows Table ID, `0) Cancel` and `1) Delete table`. Invalid
choices repeat this panel without network access. Cancel returns to the
workspace without a request. Delete sends one authenticated DELETE to
`/api/v1/restaurant/tables/{id}/` through `ApiClient.delete_table(table_id)`.
There is no payload, preliminary GET, cache or optimistic removal.
A missing local token prevents network access.

Only HTTP 204 confirms deletion. The client returns `None` without reading
JSON, and the result shows only the requested Table ID. Choose `3) Tables`
to reload. The backend rejects deletion with HTTP 400 when the table is
associated with an order. The client does not check this rule or delete,
modify or unlink orders. A 401 returns to login; a 403 keeps authentication.
Rejections never confirm deletion. A 404 remains a refusal even if its
message says the table was already deleted.

Timeouts, network/service failures and unexpected responses leave the outcome
unconfirmed: consult `3) Tables` before trying again. There is no automatic
retry or fallback. An interruption during DELETE gives the same warning,
then exits with session cleanup. EOF or Ctrl+C before sending exits with
cleanup without an uncertain outcome. Passwords and tokens remain hidden,
and cookies are cleared.

Tests exercise the real client, request preparation, menu and shell with
simulated terminal/network I/O, including adversarial responses, repeated
confirmations, explicit attempts after refusal and secret/cookie cleanup.
They create or delete no real users or restaurant data and do not prove live
HTTP behavior or remote CI health.


## Delete an order

Choose `14) Delete order` after login. The backend requires membership in
`managers`; the action is available in manager menus.
Enter Order ID from `4) Orders`, not Item ID, Table ID or table number.
Empty input cancels. Invalid integer syntax repeats the field. IDs have no
local numeric limits.

The confirmation shows Order ID and explains that the order and its rows
are deleted while the table and dishes remain. This is not a payment and
no history is retained. Choose `0) Cancel` or `1) Delete order`. Other input
repeats confirmation without a request.

`ApiClient.delete_order(order_id)` sends one authenticated DELETE to
`/api/v1/restaurant/orders/{order_id}/` without a payload. Only HTTP 204
confirms deletion; the client returns `None` without parsing JSON.
`ORDER DELETED` shows the requested ID and returns to the menu. Choose
`4) Orders` to reload. No automatic GET, retry, cache or separate DELETE
for rows, tables or dishes is performed. Effects belong to the backend.

Missing local authentication prevents network access. A 401 returns to login;
a 403 keeps the session. A 404 is a refusal, never proof of deletion.
Timeout, transport/service failure or incompatible status leaves the outcome
unconfirmed: consult `4) Orders` before trying again. Ctrl+C during DELETE
shows the same warning, then exits with session cleanup. EOF or Ctrl+C before
sending exits with cleanup without reporting an uncertain outcome.
Tokens and passwords stay hidden; cookies are cleared.

Tests exercise the real client, menu, shell and CLI with simulated terminal
and network I/O. They do not prove live HTTP behavior or remote CI health.
