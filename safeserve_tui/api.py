"""HTTP transport for the SafeServe terminal client."""

from urllib.parse import urlsplit

import requests

REQUEST_TIMEOUT_SECONDS = 10


class ApiError(Exception):
    """The server rejected a request or returned an invalid response."""


class AuthenticationError(ApiError):
    """The request needs authentication."""


class AccessDeniedError(ApiError):
    """The authenticated user cannot access the resource."""


class ServiceUnavailableError(ApiError):
    """The service could not be reached or failed."""


def _payload_strings(payload):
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


def _validation_message(data, payload):
    if not isinstance(data, dict):
        return "Request rejected."
    secrets = _payload_strings(payload)
    messages = []
    for field, errors in data.items():
        if not isinstance(field, str) or not field.strip() or not field.isprintable():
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


class ApiClient:
    """Send HTTP requests to one backend address."""

    def __init__(self, base_url):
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

    def _request(self, method, path, payload=None):
        url = f"{self._base_url}/{path.lstrip('/')}"
        options = {
            "timeout": REQUEST_TIMEOUT_SECONDS,
            "allow_redirects": False,
        }
        if payload is not None:
            options["json"] = payload
        try:
            response = self._session.request(method, url, **options)
        except requests.RequestException:
            raise ServiceUnavailableError("Service unavailable.") from None

        status = response.status_code
        if status == 401:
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
            raise ApiError(_validation_message(data, payload))
        if status >= 300:
            raise ApiError("Request rejected.")
        if status == 204:
            return None
        try:
            return response.json()
        except ValueError:
            raise ApiError("Invalid server response.") from None
