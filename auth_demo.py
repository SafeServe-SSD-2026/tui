"""Local database and backend setup (run these steps manually).

Prerequisites: Python 3.14 and Poetry, with the backend and TUI checked out
in sibling directories. Commands below start from the TUI repository root.
The backend uses its configured SQLite database; migrate updates that database.

1. In a separate terminal, install and prepare the backend:

   cd ../django-backend
   poetry install
   poetry run python manage.py migrate
   poetry run python manage.py createsuperuser
   poetry run python manage.py runserver 127.0.0.1:8000

   Copy these example values into the createsuperuser prompts:
   Username: demo-admin
   Email address: demo-admin@example.com
   Password: Cedar!47-River#92
   Password (again): Cedar!47-River#92

   These are public demo credentials for a local development database only.
   Leave this server running while you try the demo.

2. Open http://127.0.0.1:8000/admin-k9Xm4pR2/ and sign in as that administrator.
   Under Authentication and Authorization > Groups, create these exact names:
   - managers
   - waiters

   For BOTH groups, leave the Permissions selector empty and save.
   The current restaurant API checks group membership by these exact names;
   it does not use Django's add/change/delete/view model permissions.
   - managers: read and modify tables, dishes, orders, and order items.
   - waiters: read tables/dishes, read/create/update orders (no deletion),
     and read/create/patch/delete order items. PUT on order items is disabled
     for both groups by the endpoint itself.
   These API permissions do not grant access to Django Admin. Use the setup
   administrator for the Admin UI and the regular auth-demo user in the demo.

3. Under Users > Add, copy these waiter account values:
   Username: auth-demo
   Password: Maple!83-Cloud#61
   Password confirmation: Maple!83-Cloud#61
   Password-based authentication: Enabled (if this option is shown).

   Save, then open the user's edit page and set:
   Active: checked
   Staff status: unchecked
   Superuser status: unchecked
   Groups (Chosen groups): waiters
   User permissions: empty
   Save again. Groups may appear only after the first save.

   Login itself does not require either group. The tables read in this demo
   requires waiters or managers. A superuser without either group does not
   automatically pass the restaurant's custom group checks.

4. In the TUI terminal, install dependencies and start this file:

   poetry install
   poetry run python auth_demo.py

   At the demo prompts, paste:
   Username: auth-demo
   Password: Maple!83-Cloud#61

   The password stays hidden. To use another backend address:
   poetry run python auth_demo.py http://127.0.0.1:8000

The demo checks /api/v1/auth/user/ and read access to restaurant/tables/,
then logs out. It does not create restaurant records. Runtime credentials and
tokens are not printed or saved by the demo. The setup commands and example
credentials above are documentation, not executed or loaded by the script.
"""

import sys

from safeserve_tui.api import AccessDeniedError, ApiClient, ApiError
from safeserve_tui.terminal import (
    InputCancelled,
    PasswordInputUnavailable,
    read_password,
    read_text,
    show_error,
)


def main(base_url="http://127.0.0.1:8000"):
    """Try token authentication against a running backend."""
    client = None
    result = 0
    print("+------------------------------------------+")
    print("|     SAFESERVE | Authentication demo      |")
    print("+------------------------------------------+")
    print("  Sign in -> Check access -> Sign out")
    print("  Password input is hidden. Ctrl+C cancels.\n")
    print("[1/3] Sign in")
    try:
        client = ApiClient(base_url)
        username = read_text("Username: ")
        password = read_password()
        try:
            client.login(username, password)
        finally:
            del password
        print(f"[OK] Local authentication after login: {client.authenticated}")
        print("\n[2/3] Check access")
        client._request("GET", "api/v1/auth/user/", requires_auth=True)
        print("[OK] Protected account endpoint accepted the token.")
        try:
            client._request(
                "GET", "api/v1/restaurant/tables/", requires_auth=True,
            )
            print("[OK] Table read permission confirmed.")
        except AccessDeniedError:
            print("[!] Table access denied. Assign waiters or managers in Django Admin.")
    except (InputCancelled, PasswordInputUnavailable, KeyboardInterrupt):
        show_error("Demo cancelled or hidden password input unavailable.")
        result = 1
    except (ApiError, ValueError):
        show_error("Authentication or backend request failed. Check setup and credentials.")
        result = 1
    finally:
        if client is not None:
            print("\n[3/3] Sign out")
            try:
                client.logout()
            except (ApiError, KeyboardInterrupt):
                show_error("Remote logout failed; local authentication was cleared.")
                result = 1
            print(f"[OK] Local authentication after logout: {client.authenticated}")
    return result


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"))
