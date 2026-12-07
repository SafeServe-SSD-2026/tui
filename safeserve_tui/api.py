"""HTTP transport for the SafeServe terminal client."""

from typing import Any
from urllib.parse import urlsplit

import requests

REQUEST_TIMEOUT_SECONDS = 10


class ApiError(Exception):
    """The server rejected a request or returned an invalid response."""


class InvalidResponseError(ApiError):
    """The response cannot confirm the requested operation."""


class AuthenticationError(ApiError):
    """The request needs authentication."""


class AccessDeniedError(ApiError):
    """The authenticated user cannot access the resource."""


class ServiceUnavailableError(ApiError):
    """The service could not be reached or failed."""


def _payload_strings(payload: object) -> list[str]:
    if isinstance(payload, str):
        return [payload] if payload else []
    if isinstance(payload, dict):
        values = payload.values()
    elif isinstance(payload, list):
        values = payload
    else:
        return []
    strings = []
    for value in values:
        strings.extend(_payload_strings(value))
    return strings


def _validation_message(
    data: object, payload: object, token: str | None = None,
) -> str:
    if not isinstance(data, dict):
        return "Request rejected."
    secrets = _payload_strings([payload, token])
    messages = []
    for field, errors in data.items():
        if (
            not isinstance(field, str)
            or not field.strip()
            or not field.isprintable()
        ):
            continue
        if field == "detail" and payload is None:
            continue
        if isinstance(errors, str):
            errors = [errors]
        if not isinstance(errors, list):
            continue
        for error in errors:
            if not isinstance(error, str):
                continue
            if not error.strip() or not error.isprintable():
                continue
            message = error if field == "detail" else f"{field}: {error}"
            if any(secret in message for secret in secrets):
                continue
            messages.append(message)
    return "; ".join(messages) if messages else "Request rejected."


def _dish_response(data: object) -> dict[str, Any]:
    """Check the complete dish representation before confirmation."""
    if (
        not isinstance(data, dict)
        or any(type(data.get(field)) is not int
               for field in ("id", "price"))
        or any(type(data.get(field)) is not str
               for field in ("name", "category"))
        or type(data.get("available")) is not bool
    ):
        raise InvalidResponseError("Invalid server response.")
    return data


def _table_response(data: object) -> dict[str, Any]:
    """Check table fields before confirming a write."""
    if not isinstance(data, dict) or any(
        type(data.get(field)) is not int for field in ("id", "number")
    ):
        raise InvalidResponseError("Invalid server response.")
    return data


class ApiClient:
    """Send HTTP requests to one backend address."""

    def __init__(self, base_url: str) -> None:
        if not isinstance(base_url, str):
            raise ValueError("Invalid backend address.")
        try:
            parsed = urlsplit(base_url)
            valid = (
                parsed.scheme in ("http", "https")
                and parsed.hostname
                and parsed.port != 0
                and parsed.username is None
                and parsed.password is None
                and not parsed.query
                and not parsed.fragment
                and not any(char.isspace() for char in base_url)
            )
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("Invalid backend address.")
        self._base_url = base_url.rstrip("/")
        self._session = requests.Session()
        self._roles: frozenset[str] | None = None

    @property
    def authenticated(self) -> bool:
        return "Authorization" in self._session.headers

    @property
    def roles(self) -> frozenset[str] | None:
        """Return the acquired snapshot, or None when unavailable."""
        return self._roles

    def acquire_roles(self) -> frozenset[str]:
        """Read only operational roles; discard all other profile fields."""
        self._roles = None
        data = self._request(
            "GET", "api/v1/auth/user/", requires_auth=True,
            expected_status=200,
        )
        roles = data.get("roles") if isinstance(data, dict) else None
        if (
            not isinstance(roles, list)
            or any(not isinstance(role, str)
                   or role not in ("waiters", "managers") for role in roles)
            or len(set(roles)) != len(roles)
        ):
            raise InvalidResponseError("Invalid server response.")
        self._roles = frozenset(roles)
        return self._roles

    def _clear_authentication(self) -> None:
        self._roles = None
        self._session.headers.pop("Authorization", None)
        self._session.cookies.clear()

    def login(self, username: object, password: object) -> None:
        self._clear_authentication()
        data = self._request("POST", "api/v1/auth/login/", {
            "username": username, "password": password,
        })
        token = data.get("key") if isinstance(data, dict) else None
        if not isinstance(token, str) or not token:
            raise ApiError("Invalid authentication response.")
        if not token.isascii() or any(
            not 33 <= ord(char) <= 126 for char in token
        ):
            raise ApiError("Invalid authentication response.")
        self._session.headers["Authorization"] = f"Token {token}"

    def _read_resource_list(self, path: str) -> list[dict[str, Any]]:
        data = self._request("GET", path, requires_auth=True)
        if not isinstance(data, list) or any(
            not isinstance(item, dict) for item in data
        ):
            raise ApiError("Invalid server response.")
        return data

    def list_dishes(self) -> list[dict[str, Any]]:
        return self._read_resource_list("api/v1/restaurant/dishes/")

    def list_tables(self) -> list[dict[str, Any]]:
        return self._read_resource_list("api/v1/restaurant/tables/")

    def list_orders(self) -> list[dict[str, Any]]:
        return self._read_resource_list("api/v1/restaurant/orders/")

    def create_table(self, number: int) -> dict[str, Any]:
        data = self._request(
            "POST", "api/v1/restaurant/tables/", {"number": number},
            requires_auth=True, expected_status=201,
        )
        return _table_response(data)

    def update_table(self, table_id: int, number: int) -> dict[str, Any]:
        data = _table_response(self._request(
            "PATCH", f"api/v1/restaurant/tables/{table_id}/",
            {"number": number}, requires_auth=True, expected_status=200,
        ))
        if data["id"] != table_id or data["number"] != number:
            raise InvalidResponseError("Invalid server response.")
        return data

    def delete_table(self, table_id: int) -> None:
        self._request(
            "DELETE", f"api/v1/restaurant/tables/{table_id}/",
            requires_auth=True, expected_status=204,
        )

    def create_dish(
        self, name: str, category: str, price: int, available: bool,
    ) -> dict[str, Any]:
        data = self._request(
            "POST", "api/v1/restaurant/dishes/",
            {"name": name, "category": category, "price": price,
             "available": available}, requires_auth=True,
            expected_status=201,
        )
        return _dish_response(data)

    def update_dish(
        self, dish_id: int, name: str | None = None,
        category: str | None = None, price: int | None = None,
        available: bool | None = None,
    ) -> dict[str, Any]:
        changes = {
            field: value for field, value in {
                "name": name, "category": category, "price": price,
                "available": available,
            }.items() if value is not None
        }
        if not changes:
            raise ApiError("No changes requested.")
        data = _dish_response(self._request(
            "PATCH", f"api/v1/restaurant/dishes/{dish_id}/", changes,
            requires_auth=True, expected_status=200,
        ))
        if data["id"] != dish_id:
            raise InvalidResponseError("Invalid server response.")
        return data

    def delete_dish(self, dish_id: int) -> None:
        self._request(
            "DELETE", f"api/v1/restaurant/dishes/{dish_id}/",
            requires_auth=True, expected_status=204,
        )

    def delete_order(self, order_id: int) -> None:
        self._request(
            "DELETE", f"api/v1/restaurant/orders/{order_id}/",
            requires_auth=True, expected_status=204,
        )

    def create_order(self, table: int, seats: int) -> dict[str, Any]:
        data = self._request(
            "POST", "api/v1/restaurant/orders/",
            {"table": table, "seats": seats}, requires_auth=True,
            expected_status=201,
        )
        if not isinstance(data, dict) or any(
            type(data.get(field)) is not int
            for field in ("id", "table", "seats")
        ):
            raise InvalidResponseError("Invalid server response.")
        if data["table"] != table or data["seats"] != seats:
            raise InvalidResponseError("Invalid server response.")
        return data

    def add_order_item(
        self, order: int, dish: int, quantity: int,
    ) -> dict[str, Any]:
        data = self._request(
            "POST", "api/v1/restaurant/order-items/",
            {"order": order, "dish": dish, "quantity": quantity},
            requires_auth=True, expected_status=201,
        )
        if (
            not isinstance(data, dict)
            or any(type(data.get(field)) is not int
                   for field in ("id", "order", "dish", "quantity"))
            or type(data.get("dish_name")) is not str
            or data["order"] != order or data["dish"] != dish
        ):
            raise InvalidResponseError("Invalid server response.")
        return data

    def update_order_item_quantity(
        self, item_id: int, quantity: int,
    ) -> dict[str, Any] | None:
        data = self._request(
            "PATCH", f"api/v1/restaurant/order-items/{item_id}/",
            {"quantity": quantity}, requires_auth=True,
            expected_status=204 if quantity == 0 else 200,
        )
        if quantity == 0:
            return None
        if (
            not isinstance(data, dict)
            or any(type(data.get(field)) is not int
                   for field in ("id", "order", "dish", "quantity"))
            or type(data.get("dish_name")) is not str
            or data["id"] != item_id or data["quantity"] != quantity
        ):
            raise InvalidResponseError("Invalid server response.")
        return data

    def logout(self) -> None:
        try:
            if self.authenticated:
                self._request(
                    "POST", "api/v1/auth/logout/", requires_auth=True,
                )
        finally:
            self._clear_authentication()

    def _request(
        self, method: str, path: str, payload: object = None,
        *, requires_auth: bool = False, expected_status: int | None = None,
    ) -> Any:
        if requires_auth and not self.authenticated:
            raise AuthenticationError("Authentication required.")
        url = f"{self._base_url}/{path.lstrip('/')}"
        options = {
            "timeout": REQUEST_TIMEOUT_SECONDS,
            "allow_redirects": False,
        }
        if payload is not None:
            options["json"] = payload
        self._session.cookies.clear()
        try:
            response = self._session.request(method, url, **options)
        except requests.RequestException:
            raise ServiceUnavailableError("Service unavailable.") from None
        finally:
            self._session.cookies.clear()

        status = response.status_code
        if status == 401:
            self._clear_authentication()
            raise AuthenticationError("Authentication required.")
        if status == 403:
            raise AccessDeniedError("Access denied.")
        if status >= 500:
            raise ServiceUnavailableError("Service unavailable.")
        if status == 400:
            try:
                data = response.json()
            except ValueError:
                data = None
            token = self._session.headers.get(
                "Authorization", "",
            ).removeprefix("Token ")
            raise ApiError(_validation_message(data, payload, token))
        if (
            expected_status is not None and status < 400
            and status != expected_status
        ):
            raise InvalidResponseError("Invalid server response.")
        if status >= 300:
            raise ApiError("Request rejected.")
        if status == 204:
            return None
        try:
            return response.json()
        except ValueError:
            raise InvalidResponseError("Invalid server response.") from None
