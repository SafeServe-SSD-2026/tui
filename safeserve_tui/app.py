"""Interactive login and authenticated application menu."""

import re

from safeserve_tui.api import (
    AccessDeniedError,
    ApiClient,
    ApiError,
    AuthenticationError,
    InvalidResponseError,
    ServiceUnavailableError,
)
from safeserve_tui.menu import Menu, MenuBuilder, MenuHeader
from safeserve_tui.terminal import (
    InputCancelled,
    PasswordInputUnavailable,
    read_password,
    read_text,
    safe_text,
    show_error,
    show_panel,
    show_records,
)


DISH_CATEGORY_GUIDE = (
    "Category codes:",
    "APP - Appetizer | FIR - First Course | MAI - Main Course",
    "DES - Dessert | DRI - Drink",
)


def parse_euros(value: str) -> int:
    """Convert exact EUR syntax to integer cents without domain limits."""
    if re.fullmatch(r"[+-]?[0-9]+[.,][0-9]{2}", value) is None:
        raise ValueError("Invalid EUR format.")
    sign = -1 if value.startswith("-") else 1
    digits = value.lstrip("+-").replace(",", ".")
    euros, cents = digits.split(".")
    return sign * (int(euros) * 100 + int(cents))


def format_cents(value: int) -> str:
    """Present received integer cents in EUR without rounding or limits."""
    if type(value) is not int:
        raise TypeError("Expected integer cents.")
    euros, cents = divmod(abs(value), 100)
    sign = "-" if value < 0 else ""
    return f"{sign}{euros},{cents:02d} €"


def _read_price(empty_action: str = "cancel") -> int | None:
    while True:
        value = read_text("Price (EUR, e.g. 12,50 or 12.50): ")
        if value == "":
            return None
        try:
            return parse_euros(value)
        except ValueError:
            show_error(
                "Enter EUR with two decimals (12,50 or 12.50), "
                f"or leave empty to {empty_action}.",
            )


def _resource_records(
    items: list[dict[str, object]], fields: dict[str, type],
) -> list[list[str]]:
    lines = []
    for item in items:
        if any(
            type(item.get(field)) is not kind
            for field, kind in fields.items()
        ):
            raise ApiError("Incompatible server response.")
        lines.append([
            f"{field + ':':<11}"
            + (format_cents(item[field]) if field == "price"
               else safe_text(item[field]))
            for field in fields
        ])
    return lines


def _order_records(orders: list[dict[str, object]]) -> list[list[str]]:
    """Prepare all order cards before displaying any records."""
    records = []
    for order in orders:
        if any(
            type(order.get(field)) is not int
            for field in ("id", "table", "seats", "total")
        ) or type(order.get("items")) is not list:
            raise ApiError("Incompatible server response.")
        lines = [
            f"Order ID:  {order['id']}",
            f"Table ID:  {order['table']}",
            f"Seats:     {order['seats']}",
            f"Total:     {format_cents(order['total'])}",
        ]
        if not order["items"]:
            lines.append("No items in this order.")
        for item in order["items"]:
            if type(item) is not dict or any(
                type(item.get(field)) is not int
                for field in ("id", "order", "dish", "quantity")
            ) or type(item.get("dish_name")) is not str:
                raise ApiError("Incompatible server response.")
            if item["order"] != order["id"]:
                raise ApiError("Incompatible server response.")
            lines.extend([
                "",
                f"Item ID:   {item['id']}",
                f"Order ID:  {item['order']}",
                f"Dish ID:   {item['dish']}",
                f"Dish name: {safe_text(item['dish_name'])}",
                f"Quantity:  {item['quantity']}",
            ])
        records.append(lines)
    return records


def _read_integer(
    label: str, empty_action: str = "cancel",
) -> int | None:
    while True:
        value = read_text(f"{label}: ")
        if value == "":
            return None
        try:
            return int(value)
        except ValueError:
            show_error(
                f"Enter an integer, or leave empty to {empty_action}.",
            )


def _unconfirmed(reason: str, resource: str = "4) Orders") -> None:
    show_error(
        f"{reason} Outcome unconfirmed. "
        f"Consult {resource} before trying again.",
    )


def _continue_order(order: int) -> bool:
    while True:
        show_panel("ORDER ACTIONS", [
            f"Order ID: {order}",
            "0) Return to menu",
            "1) Add dish to this order",
        ])
        try:
            choice = int(read_text("Choice: "))
        except ValueError:
            choice = -1
        if choice in (0, 1):
            return choice == 1
        show_error("Invalid choice. Enter 0 or 1.")


def _confirm_item_removal(item_id: int) -> bool:
    while True:
        show_panel("REMOVE ORDER ITEM", [
            f"Item ID: {item_id}",
            "0) Cancel",
            "1) Remove item",
        ])
        try:
            choice = int(read_text("Choice: "))
        except ValueError:
            choice = -1
        if choice in (0, 1):
            return choice == 1
        show_error("Invalid choice. Enter 0 or 1.")


def _confirm_dish_update(
    dish_id: int, changes: dict[str, object],
) -> bool:
    while True:
        show_panel("PROPOSED CHANGES", [
            f"Dish ID: {dish_id}",
            *(f"{field}: "
              + (format_cents(value) if field == "price"
                 else safe_text(value))
              for field, value in changes.items()),
            "0) Cancel",
            "1) Apply changes",
        ])
        choice = read_text("Choice: ")
        if choice in ("0", "1"):
            return choice == "1"
        show_error("Invalid choice. Enter 0 or 1.")


def _confirm_dish_deletion(dish_id: int) -> bool:
    while True:
        show_panel("CONFIRM DISH DELETION", [
            f"Dish ID: {dish_id}",
            "Delete this dish, not an order item.",
            "0) Cancel",
            "1) Delete dish",
        ])
        choice = read_text("Choice: ")
        if choice in ("0", "1"):
            return choice == "1"
        show_error("Invalid choice. Enter 0 or 1.")


def _confirm_table_update(table_id: int, number: int) -> bool:
    while True:
        show_panel("PROPOSED TABLE CHANGES", [
            f"Table ID: {table_id}",
            f"New table number: {number}",
            "0) Cancel",
            "1) Apply changes",
        ])
        choice = read_text("Choice: ")
        if choice in ("0", "1"):
            return choice == "1"
        show_error("Invalid choice. Enter 0 or 1.")


def _confirm_table_deletion(table_id: int) -> bool:
    while True:
        show_panel("CONFIRM TABLE DELETION", [
            f"Table ID: {table_id}",
            "0) Cancel",
            "1) Delete table",
        ])
        choice = read_text("Choice: ")
        if choice in ("0", "1"):
            return choice == "1"
        show_error("Invalid choice. Enter 0 or 1.")


def _confirm_order_deletion(order_id: int) -> bool:
    while True:
        show_panel("CONFIRM ORDER DELETION", [
            f"Order ID: {order_id}",
            "The order and its rows will be deleted.",
            "The table and dishes remain.",
            "This is not a payment; no history is retained.",
            "0) Cancel",
            "1) Delete order",
        ])
        choice = read_text("Choice: ")
        if choice in ("0", "1"):
            return choice == "1"
        show_error("Invalid choice. Enter 0 or 1.")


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
        else:
            print("\n[OK] Signed out. Returning to sign in.")

    def show_dishes() -> None:
        print("\nLoading dishes...")
        show_records("Dishes", _resource_records(client.list_dishes(), {
            "id": int, "name": str, "category": str,
            "price": int, "available": bool,
        }), "No dishes available.")

    def create_dish() -> None:
        show_panel("CREATE DISH", [
            "Requires manager permissions (managers group).",
            "Leave any field empty to cancel and return to the menu.",
            *DISH_CATEGORY_GUIDE,
        ])
        name = read_text("Name: ")
        if name == "":
            print("Dish creation cancelled.")
            return
        category = read_text("Category code: ")
        if category == "":
            print("Dish creation cancelled.")
            return
        price = _read_price()
        if price is None:
            print("Dish creation cancelled.")
            return
        while True:
            show_panel("AVAILABILITY", ["0) Unavailable", "1) Available"])
            choice = read_text("Availability: ")
            if choice == "":
                print("Dish creation cancelled.")
                return
            if choice in ("0", "1"):
                available = choice == "1"
                break
            show_error("Invalid choice. Enter 0 or 1.")
        try:
            dish = client.create_dish(name, category, price, available)
        except ServiceUnavailableError:
            _unconfirmed("Dish creation: Service unavailable.", "2) Dishes")
            return
        except InvalidResponseError:
            _unconfirmed("Dish creation: Incompatible server response.",
                         "2) Dishes")
            return
        except KeyboardInterrupt:
            _unconfirmed("Dish creation: Request interrupted.", "2) Dishes")
            raise
        show_panel("DISH CREATED", [
            "Dish created.",
            *_resource_records([dish], {
                "id": int, "name": str, "category": str,
                "price": int, "available": bool,
            })[0],
            "Select 2) Dishes to consult dishes.",
        ])

    def update_dish() -> None:
        show_panel("UPDATE DISH", [
            "Requires manager permissions (managers group).",
            "Enter Dish ID, or leave empty to cancel.",
        ])
        dish_id = _read_integer("Dish ID")
        if dish_id is None:
            print("Dish update cancelled.")
            return
        show_panel("DISH CHANGES", [
            "For the following fields, leave empty to leave unchanged.",
            "An empty string cannot be set through this screen.",
            *DISH_CATEGORY_GUIDE,
        ])
        name = read_text("Name: ")
        category = read_text("Category code: ")
        price = _read_price("leave unchanged")
        while True:
            show_panel("AVAILABILITY", [
                "Leave empty to leave unchanged.",
                "0) Unavailable", "1) Available",
            ])
            choice = read_text("Availability: ")
            if choice in ("", "0", "1"):
                available = None if choice == "" else choice == "1"
                break
            show_error("Invalid choice. Enter 0 or 1.")
        changes = {
            field: value for field, value in {
                "name": name if name != "" else None,
                "category": category if category != "" else None,
                "price": price, "available": available,
            }.items() if value is not None
        }
        if not changes:
            print("No changes requested.")
            return
        if not _confirm_dish_update(dish_id, changes):
            print("Dish update cancelled.")
            return
        try:
            dish = client.update_dish(dish_id, **changes)
        except ServiceUnavailableError:
            _unconfirmed("Dish update: Service unavailable.", "2) Dishes")
            return
        except InvalidResponseError:
            _unconfirmed("Dish update: Incompatible server response.",
                         "2) Dishes")
            return
        except KeyboardInterrupt:
            _unconfirmed("Dish update: Request interrupted.", "2) Dishes")
            raise
        show_panel("DISH UPDATED", [
            "Dish updated.",
            *_resource_records([dish], {
                "id": int, "name": str, "category": str,
                "price": int, "available": bool,
            })[0],
            "Select 2) Dishes to consult dishes.",
        ])

    def delete_dish() -> None:
        show_panel("DELETE DISH", [
            "Requires manager permissions (managers group).",
            "Enter Dish ID, or leave empty to cancel.",
        ])
        dish_id = _read_integer("Dish ID")
        if dish_id is None or not _confirm_dish_deletion(dish_id):
            print("Dish deletion cancelled.")
            return
        try:
            client.delete_dish(dish_id)
        except ServiceUnavailableError:
            _unconfirmed("Dish deletion: Service unavailable.", "2) Dishes")
            return
        except InvalidResponseError:
            _unconfirmed("Dish deletion: Incompatible server response.",
                         "2) Dishes")
            return
        except KeyboardInterrupt:
            _unconfirmed("Dish deletion: Request interrupted.", "2) Dishes")
            raise
        show_panel("DISH DELETED", [
            f"Dish ID {dish_id} deleted.",
            "Select 2) Dishes to consult dishes.",
        ])

    def create_table() -> None:
        show_panel("CREATE TABLE", [
            "Requires manager permissions (managers group).",
            "Enter Table number, or leave empty to cancel.",
        ])
        number = _read_integer("Table number")
        if number is None:
            print("Table creation cancelled.")
            return
        try:
            table = client.create_table(number)
        except ServiceUnavailableError:
            _unconfirmed("Table creation: Service unavailable.", "3) Tables")
            return
        except InvalidResponseError:
            _unconfirmed("Table creation: Incompatible server response.",
                         "3) Tables")
            return
        except KeyboardInterrupt:
            _unconfirmed("Table creation: Request interrupted.", "3) Tables")
            raise
        show_panel("TABLE CREATED", [
            "Table created.",
            f"Table ID: {table['id']}",
            f"Table number: {table['number']}",
            "Select 3) Tables to consult tables.",
        ])

    def update_table() -> None:
        show_panel("UPDATE TABLE", [
            "Requires manager permissions (managers group).",
            "Table ID is the table's identity and does not change.",
            "New table number replaces its displayed number.",
            "Leave either field empty to cancel and return to the menu.",
        ])
        table_id = _read_integer("Table ID")
        if table_id is None:
            print("Table update cancelled.")
            return
        number = _read_integer("New table number")
        if number is None or not _confirm_table_update(table_id, number):
            print("Table update cancelled.")
            return
        try:
            table = client.update_table(table_id, number)
        except ServiceUnavailableError:
            _unconfirmed("Table update: Service unavailable.", "3) Tables")
            return
        except InvalidResponseError:
            _unconfirmed("Table update: Incompatible server response.",
                         "3) Tables")
            return
        except KeyboardInterrupt:
            _unconfirmed("Table update: Request interrupted.", "3) Tables")
            raise
        show_panel("TABLE UPDATED", [
            "Table updated.",
            f"Table ID: {table['id']}",
            f"Table number: {table['number']}",
            "Select 3) Tables to consult tables.",
        ])

    def delete_table() -> None:
        show_panel("DELETE TABLE", [
            "Requires manager permissions (managers group).",
            "Enter Table ID, visible in 3) Tables, not the table number.",
            "Leave empty to cancel and return to the menu.",
        ])
        table_id = _read_integer("Table ID")
        if table_id is None or not _confirm_table_deletion(table_id):
            print("Table deletion cancelled.")
            return
        try:
            client.delete_table(table_id)
        except ServiceUnavailableError:
            _unconfirmed("Table deletion: Service unavailable.", "3) Tables")
            return
        except InvalidResponseError:
            _unconfirmed("Table deletion: Incompatible server response.",
                         "3) Tables")
            return
        except KeyboardInterrupt:
            _unconfirmed("Table deletion: Request interrupted.", "3) Tables")
            raise
        show_panel("TABLE DELETED", [
            f"Table ID {table_id} deleted.",
            "Select 3) Tables to consult tables.",
        ])

    def delete_order() -> None:
        show_panel("DELETE ORDER", [
            "Requires manager permissions (managers group).",
            "Enter Order ID, visible in 4) Orders;",
            "not Item ID, Table ID or table number.",
            "Leave empty to cancel and return to the menu.",
        ])
        order_id = _read_integer("Order ID")
        if order_id is None or not _confirm_order_deletion(order_id):
            print("Order deletion cancelled.")
            return
        try:
            client.delete_order(order_id)
        except ServiceUnavailableError:
            _unconfirmed("Order deletion: Service unavailable.")
            return
        except InvalidResponseError:
            _unconfirmed("Order deletion: Incompatible server response.")
            return
        except KeyboardInterrupt:
            _unconfirmed("Order deletion: Request interrupted.")
            raise
        show_panel("ORDER DELETED", [
            f"Order ID {order_id} deleted.",
            "Select 4) Orders to consult orders.",
        ])

    def show_tables() -> None:
        print("\nLoading tables...")
        show_records("Tables", _resource_records(client.list_tables(), {
            "id": int, "number": int,
        }), "No tables available.")

    def show_orders() -> None:
        print("\nLoading orders...")
        show_records("Orders", _order_records(client.list_orders()),
                     "No orders available.")

    def add_dish(order: int) -> bool:
        show_panel("ADD DISH TO ORDER", [
            f"Order ID: {order}",
            "Enter Dish ID and Quantity as integers.",
            "Leave either field empty to cancel; the order is kept.",
        ])
        dish = _read_integer("Dish ID")
        if dish is None:
            print("Dish addition cancelled; the order is kept.")
            return False
        quantity = _read_integer("Quantity")
        if quantity is None:
            print("Dish addition cancelled; the order is kept.")
            return False
        try:
            item = client.add_order_item(order, dish, quantity)
        except ServiceUnavailableError:
            _unconfirmed("Dish addition: Service unavailable.")
            return False
        except InvalidResponseError:
            _unconfirmed("Dish addition: Incompatible server response.")
            return False
        except KeyboardInterrupt:
            _unconfirmed("Dish addition: Request interrupted.")
            raise
        except ApiError:
            show_error("Dish addition failed.")
            raise
        show_panel("DISH ADDED", [
            "Dish added.",
            f"Item ID: {item['id']}",
            f"Order ID: {item['order']}",
            f"Dish ID: {item['dish']}",
            f"Dish name: {safe_text(item['dish_name'])}",
            f"Quantity: {item['quantity']}",
        ])
        return True

    def add_to_order(order: int) -> None:
        while add_dish(order):
            if not _continue_order(order):
                return

    def choose_order() -> None:
        show_panel("ADD DISH TO ORDER", [
            "Enter Order ID, or leave empty to cancel.",
        ])
        order = _read_integer("Order ID")
        if order is None:
            print("Dish addition cancelled.")
            return
        add_to_order(order)

    def update_item_quantity() -> None:
        show_panel("UPDATE ITEM QUANTITY", [
            "Use Item ID, visible in 4) Orders; not Order ID or Dish ID.",
            "New quantity is absolute; 0 removes the row.",
            "Leave either field empty to cancel and return to the menu.",
        ])
        item_id = _read_integer("Item ID")
        if item_id is None:
            print("Quantity change cancelled.")
            return
        quantity = _read_integer("New quantity")
        if quantity is None:
            print("Quantity change cancelled.")
            return
        if quantity == 0 and not _confirm_item_removal(item_id):
            print("Quantity change cancelled.")
            return
        try:
            item = client.update_order_item_quantity(item_id, quantity)
        except ServiceUnavailableError:
            _unconfirmed("Quantity change: Service unavailable.")
            return
        except InvalidResponseError:
            _unconfirmed("Quantity change: Incompatible server response.")
            return
        except KeyboardInterrupt:
            _unconfirmed("Quantity change: Request interrupted.")
            raise
        if quantity == 0:
            show_panel("ITEM REMOVED", [f"Item ID {item_id} removed."])
        else:
            show_panel("QUANTITY UPDATED", [
                "Quantity updated.",
                f"Item ID: {item['id']}",
                f"Order ID: {item['order']}",
                f"Dish ID: {item['dish']}",
                f"Dish name: {safe_text(item['dish_name'])}",
                f"Quantity: {item['quantity']}",
            ])

    def open_order() -> None:
        show_panel("OPEN ORDER", [
            "Enter Table ID and Seats as integers.",
            "Leave either field empty to cancel and return to the menu.",
        ])
        table = _read_integer("Table ID")
        if table is None:
            print("Order opening cancelled.")
            return
        seats = _read_integer("Seats")
        if seats is None:
            print("Order opening cancelled.")
            return
        try:
            order = client.create_order(table, seats)
        except ServiceUnavailableError:
            _unconfirmed("Service unavailable.")
        except InvalidResponseError:
            _unconfirmed("Incompatible server response.")
        except KeyboardInterrupt:
            _unconfirmed("Request interrupted.")
            raise
        else:
            show_panel("ORDER OPENED", [
                "Order opened.",
                f"Order ID: {order['id']}",
                f"Table ID: {order['table']}",
                f"Seats: {order['seats']}",
                "Select 4) Orders to consult orders.",
            ])
            if _continue_order(order["id"]):
                add_to_order(order["id"])

    def session_menu() -> Menu:
        builder = MenuBuilder(MenuHeader("SafeServe"))
        builder.with_entry("Logout", logout)
        builder.with_entry("Exit", exit_app)
        if client.roles:
            builder.with_entry("Dishes", show_dishes)
            builder.with_entry("Tables", show_tables)
            builder.with_entry("Orders", show_orders)
            builder.with_entry("Open order", open_order)
            builder.with_entry("Add dish to order", choose_order)
            builder.with_entry("Update item quantity", update_item_quantity)
        if client.roles and "managers" in client.roles:
            builder.with_entry("Create dish", create_dish)
            builder.with_entry("Update dish", update_dish)
            builder.with_entry("Delete dish", delete_dish)
            builder.with_entry("Create table", create_table)
            builder.with_entry("Update table", update_table)
            builder.with_entry("Delete table", delete_table)
            builder.with_entry("Delete order", delete_order)
        return builder.build()

    result = 0
    try:
        while not exiting:
            if not client.authenticated:
                show_panel("SAFESERVE / SIGN IN", [
                    "Welcome back.",
                    "Password stays hidden. Ctrl+C or EOF exits.",
                ])
                username = read_text("Username: ")
                password = read_password()
                try:
                    client.login(username, password)
                    print("\n[OK] Signed in.")
                    try:
                        client.acquire_roles()
                    except AuthenticationError:
                        show_error(
                            "Roles unavailable. Please log in again.",
                        )
                    except ApiError:
                        show_error(
                            "Roles unavailable. Log out and sign in again.",
                        )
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
                menu = session_menu()
                choices = menu.render().splitlines()[1:]
                print()
                if len(choices) == 15:
                    show_panel("SAFESERVE / WORKSPACE", [
                        "Authenticated | Restaurant workspace",
                        f"SESSION   {choices[0]:<14} {choices[1]}",
                        f"BROWSE    {choices[2]:<14} {choices[3]:<14} "
                        f"{choices[4]}",
                        f"CREATE    {choices[5]:<20} "
                        f"{choices[8]:<20} {choices[11]}",
                        f"ADD       {choices[6]}",
                        f"UPDATE    {choices[7]:<26} {choices[9]:<16} "
                        f"{choices[12]}",
                        f"DELETE    {choices[10]:<26} {choices[13]}",
                        f"          {choices[14]}",
                        "Enter a number and press Enter.",
                        "2 / 3 / 4 reload live data. 5 opens an order.",
                        "6 adds a dish to an existing order.",
                        "7 changes an item quantity; zero removes the row.",
                        "8 creates a dish; requires manager permissions.",
                        "9 updates a dish; requires manager permissions.",
                        "10 deletes a dish; requires manager permissions.",
                        "11 creates a table; requires manager permissions.",
                        "12 updates a table; requires manager permissions.",
                        "13 deletes a table; requires manager permissions.",
                        "14 deletes an order; requires manager permissions.",
                        "Ctrl+C or EOF exits.",
                    ])
                else:
                    guidance = []
                    if client.roles == frozenset():
                        guidance.append("No operational role")
                    if len(choices) == 8:
                        guidance.extend([
                            "2 / 3 / 4 reload live data. 5 opens an order.",
                            "6 adds a dish to an existing order.",
                            "7 changes an item quantity; "
                            "zero removes the row.",
                        ])
                    show_panel("SAFESERVE / WORKSPACE", [
                        "Authenticated | Restaurant workspace",
                        *choices, *guidance,
                        "Enter a number and press Enter.",
                        "Ctrl+C or EOF exits.",
                    ])
                try:
                    menu.select(int(read_text("Choice: ")))
                except ValueError:
                    show_error(
                        "Invalid choice. Enter "
                        + ", ".join(str(i) for i in range(len(choices) - 1))
                        + f" or {len(choices) - 1}.",
                    )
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
    if exiting:
        print("Goodbye.")
    return result
