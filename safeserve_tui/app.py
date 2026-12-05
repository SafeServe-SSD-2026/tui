"""Interactive login and authenticated application menu."""

from safeserve_tui.api import ApiClient, ApiError
from safeserve_tui.menu import MenuBuilder, MenuHeader
from safeserve_tui.terminal import (
    InputCancelled, PasswordInputUnavailable, read_password, read_text, show_error,
)


def run(server):
    client = ApiClient(server)
    exiting = False

    def exit_app():
        nonlocal exiting
        exiting = True

    menu = (MenuBuilder(MenuHeader("SafeServe"))
            .with_entry("Logout", client.logout)
            .with_entry("Exit", exit_app).build())
    result = 0
    try:
        while not exiting:
            if not client.authenticated:
                username = read_text("Username: ")
                password = read_password()
                try:
                    client.login(username, password)
                except ApiError:
                    show_error("Login failed. Check credentials and server, then retry.")
                finally:
                    del password
            else:
                print(menu.render(), end="")
                try:
                    menu.select(int(read_text("Choice: ")))
                except ValueError:
                    show_error("Invalid choice. Enter 0 or 1.")
                except ApiError:
                    show_error("Remote logout failed; local authentication was cleared.")
    except (InputCancelled, KeyboardInterrupt):
        print("Session ended.")
    except PasswordInputUnavailable:
        show_error("Hidden password input unavailable.")
        result = 1
    finally:
        if client.authenticated:
            try:
                client.logout()
            except (ApiError, KeyboardInterrupt):
                show_error("Remote logout failed; local authentication was cleared.")
                result = 1
    return result
