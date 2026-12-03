"""HTTP transport tests with only the network call mocked."""

from unittest.mock import Mock

import pytest
import requests

from safeserve_tui.api import (
    REQUEST_TIMEOUT_SECONDS,
    AccessDeniedError,
    ApiClient,
    ApiError,
    AuthenticationError,
    ServiceUnavailableError,
)


@pytest.fixture
def http(monkeypatch):
    request = Mock()
    monkeypatch.setattr(requests.Session, "request", request)
    return request


def response(status, data):
    result = Mock(status_code=status)
    result.json.return_value = data
    return result


@pytest.mark.parametrize("base", ["http://localhost:8000", "http://localhost:8000/"])
def test_request_composes_url_and_sends_payload(http, base):
    http.return_value = response(201, {"id": 1})
    client = ApiClient(base)
    assert client._request("POST", "/api/v1/items/", {"name": " tea "}) == {"id": 1}
    http.assert_called_once_with(
        "POST", "http://localhost:8000/api/v1/items/",
        json={"name": " tea "}, timeout=REQUEST_TIMEOUT_SECONDS,
        allow_redirects=False,
    )
    assert REQUEST_TIMEOUT_SECONDS > 0


def test_clients_have_separate_sessions():
    assert ApiClient("https://example.com")._session is not ApiClient("https://example.com")._session


def test_get_returns_json_without_payload(http):
    http.return_value = response(200, [1, 2])
    assert ApiClient("https://example.com")._request("GET", "items") == [1, 2]
    assert "json" not in http.call_args.kwargs


def test_no_content_does_not_decode_json(http):
    http.return_value = response(204, None)
    assert ApiClient("https://example.com")._request("DELETE", "items/1") is None
    http.return_value.json.assert_not_called()


@pytest.mark.parametrize("status, error", [
    (400, ApiError), (401, AuthenticationError), (403, AccessDeniedError),
    (404, ApiError), (500, ServiceUnavailableError), (302, ApiError),
])
def test_status_errors_are_distinct(http, status, error):
    http.return_value = response(status, {"detail": "Internal database details"})
    with pytest.raises(error) as caught:
        ApiClient("https://example.com")._request("GET", "items")
    assert "database" not in str(caught.value)


def test_validation_errors_are_useful(http):
    http.return_value = response(400, {"name": ["This field is required."]})
    with pytest.raises(ApiError, match="name: This field is required"):
        ApiClient("https://example.com")._request("POST", "items", {})


@pytest.mark.parametrize("problem", [requests.Timeout, requests.ConnectionError])
def test_network_errors_hide_details(http, problem):
    http.side_effect = problem("Sensitive connection details")
    with pytest.raises(ServiceUnavailableError) as caught:
        ApiClient("https://example.com")._request("GET", "items")
    assert "Sensitive" not in str(caught.value)


def test_invalid_json_has_generic_error(http):
    http.return_value = response(200, None)
    http.return_value.json.side_effect = ValueError("Sensitive response")
    with pytest.raises(ApiError) as caught:
        ApiClient("https://example.com")._request("GET", "items")
    assert "Sensitive" not in str(caught.value)


@pytest.mark.parametrize("base", [
    "", "ftp://example.com", "http://", "http://user:secret@example.com",
    "http://example.com?x=1", "https://example.com#fragment",
])
def test_invalid_backend_address_is_rejected(base):
    with pytest.raises(ValueError):
        ApiClient(base)


def test_empty_embedded_credentials_are_rejected():
    with pytest.raises(ValueError):
        ApiClient("https://@example.com")


def test_validation_error_with_list_payload_is_safe(http):
    http.return_value = response(400, {"item": ["Rejected."]})
    with pytest.raises(ApiError, match="item: Rejected"):
        ApiClient("https://example.com")._request("POST", "items", ["secret"])


def test_validation_error_does_not_repeat_payload(http):
    http.return_value = response(400, {"password": ["secret is invalid"]})
    with pytest.raises(ApiError) as caught:
        ApiClient("https://example.com")._request("POST", "items", {"password": "secret"})
    assert "secret" not in str(caught.value)


def test_string_field_validation_error_is_displayed(http):
    http.return_value = response(
        400, {"dish": "Dish not available to increase quantity."}
    )
    with pytest.raises(ApiError, match="dish: Dish not available to increase quantity"):
        ApiClient("https://backend.example")._request("PATCH", "items/1", {})


def test_detail_validation_error_is_displayed(http):
    http.return_value = response(400, {"detail": "Invalid request."})
    with pytest.raises(ApiError, match="Invalid request"):
        ApiClient("https://backend.example")._request("POST", "items", {})


def test_unauthenticated_wording_without_wire_code_remains_access_denied(http):
    http.return_value = response(
        403, {"detail": "Authentication credentials were not provided."}
    )
    with pytest.raises(AccessDeniedError):
        ApiClient("https://backend.example")._request("GET", "items")


# Stress tests: hostile inputs and untrusted responses.

@pytest.mark.parametrize("address", [
    "https://user:@example.com",
    "https://example.com:99999",
    "https://example.com\r\nX-Test: injected",
    "https://example.com/path?token=secret",
])
def test_stress_unsafe_address_is_rejected_before_network(address, http):
    with pytest.raises(ValueError):
        ApiClient(address)
    http.assert_not_called()


def test_stress_absolute_looking_path_keeps_backend_origin(http):
    http.return_value = response(204, None)
    ApiClient("https://backend.example")._request("GET", "//elsewhere.example/items")
    assert http.call_args.args[1] == "https://backend.example/elsewhere.example/items"


def test_stress_network_exception_does_not_expose_details_in_traceback(http):
    import traceback

    http.side_effect = requests.ConnectionError("private-host:8443 secret")
    with pytest.raises(ServiceUnavailableError) as caught:
        ApiClient("https://backend.example")._request("GET", "items")
    rendered = "".join(traceback.format_exception(caught.value))
    assert "private-host" not in rendered
    assert "secret" not in rendered


def test_stress_nested_payload_secret_is_not_echoed(http):
    http.return_value = response(400, {"credentials": ["private-value is invalid"]})
    with pytest.raises(ApiError) as caught:
        ApiClient("https://backend.example")._request(
            "POST", "items", {"credentials": {"password": "private-value"}}
        )
    assert "private-value" not in str(caught.value)


def test_stress_validation_error_cannot_inject_terminal_controls(http):
    http.return_value = response(400, {"name\x1b[31m": ["Invalid\nvalue\x1b[0m"]})
    with pytest.raises(ApiError) as caught:
        ApiClient("https://backend.example")._request("POST", "items", {})
    assert "\x1b" not in str(caught.value)
    assert "\n" not in str(caught.value)


@pytest.mark.parametrize("data", [
    {},
    {"detail": "Authentication credentials were not provided."},
    {"code": "not_authenticated"},
    {"code": "unknown"},
    {"code": 17},
    {"detail": {"code": "not_authenticated"}},
    {"other": {"code": "not_authenticated"}},
])
def test_stress_403_without_transmitted_contract_code_stays_denied(http, data):
    http.return_value = response(403, data)
    with pytest.raises(AccessDeniedError):
        ApiClient("https://backend.example")._request("GET", "items")


@pytest.mark.parametrize("data", [
    {"detail": ""}, {"dish": ""}, {"dish": "   "}, {"": ["Invalid"]},
    "Invalid request", [], None, {"dish": {}},
])
def test_stress_empty_or_unexpected_400_is_generic(http, data):
    http.return_value = response(400, data)
    with pytest.raises(ApiError, match="Request rejected"):
        ApiClient("https://backend.example")._request("POST", "items", {})


def test_stress_string_error_cannot_echo_nested_secret(http):
    http.return_value = response(400, {"password": "private-value is invalid"})
    with pytest.raises(ApiError) as caught:
        ApiClient("https://backend.example")._request(
            "POST", "items", {"credentials": {"password": "private-value"}}
        )
    assert "private-value" not in str(caught.value)


def test_stress_string_error_cannot_emit_terminal_controls(http):
    http.return_value = response(400, {"dish": "Invalid\x1b[31m\nvalue"})
    with pytest.raises(ApiError) as caught:
        ApiClient("https://backend.example")._request("POST", "items", {})
    assert "\x1b" not in str(caught.value)
    assert "\n" not in str(caught.value)


def test_stress_server_error_does_not_read_or_expose_body(http):
    http.return_value = response(503, {"detail": "private database host"})
    with pytest.raises(ServiceUnavailableError) as caught:
        ApiClient("https://backend.example")._request("GET", "items")
    assert "database" not in str(caught.value)
    http.return_value.json.assert_not_called()
