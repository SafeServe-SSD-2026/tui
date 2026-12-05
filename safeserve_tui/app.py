"""Interactive login and authenticated application menu."""

from safeserve_tui.api import (
    AccessDeniedError,
    ApiClient,
    ApiError,
    AuthenticationError,
    ServiceUnavailableError,
)
from safeserve_tui.menu import MenuBuilder, MenuHeader
from safeserve_tui.terminal import (
    InputCancelled,
    PasswordInputUnavailable,
    read_password,
    read_text,
    safe_text,
    show_error,
    show_items,
)


def _resource_lines(
    items: list[dict[str, object]], fields: dict[str, type],
) -> list[str]:
    lines = []
    for item in items:
        if any(
            type(item.get(field)) is not kind
            for field, kind in fields.items()
        ):
            raise ApiError("Incompatible server response.")
        lines.append(" | ".join(
            f"{field}: {safe_text(item[field])}" for field in fields
        ))
    return lines


def run(server: str) -> int:
    client = ApiClient(server)
    exiting = False

    def exit_app() -> None:
        nonlocal exiting
        exiting = True

    def logout() -> None:
        try:
            client.logout()
        except ApiError:
            show_error(
                "Remote logout failed; local authentication was cleared.",
            )

    def show_dishes() -> None:
        show_items(_resource_lines(client.list_dishes(), {
            "id": int, "name": str, "category": str,
            "price": int, "available": bool,
        }), "No dishes available.")

    def show_tables() -> None:
        show_items(_resource_lines(client.list_tables(), {
            "id": int, "number": int,
        }), "No tables available.")

    menu = (
        MenuBuilder(MenuHeader("SafeServe"))
        .with_entry("Logout", logout)
        .with_entry("Exit", exit_app)
        .with_entry("Dishes", show_dishes)
        .with_entry("Tables", show_tables)
        .build()
    )
    result = 0
    try:
        while not exiting:
            if not client.authenticated:
                username = read_text("Username: ")
                password = read_password()
                try:
                    client.login(username, password)
                except ServiceUnavailableError:
                    show_error(
                        "Login failed. Service unavailable; please try again.",
                    )
                except ApiError:
                    show_error(
                        "Login failed. Request rejected; please try again.",
                    )
                finally:
                    del password
            else:
                print(menu.render(), end="")
                try:
                    menu.select(int(read_text("Choice: ")))
                except ValueError:
                    show_error("Invalid choice. Enter 0, 1, 2 or 3.")
                except AuthenticationError:
                    show_error("Authentication required. Please log in again.")
                except AccessDeniedError:
                    show_error("Access denied.")
                except ServiceUnavailableError:
                    show_error("Service unavailable; please try again.")
                except ApiError:
                    show_error("Request rejected or incompatible response.")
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
                show_error(
                    "Remote logout failed; local authentication was cleared.",
                )
                result = 1
    return result
