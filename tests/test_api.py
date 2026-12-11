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


@pytest.mark.parametrize("base", ["http://localhost:8000"])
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


@pytest.mark.parametrize("problem", [requests.Timeout])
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


@pytest.mark.parametrize("base", ["http://user:secret@example.com"])
def test_invalid_backend_address_is_rejected(base):
    with pytest.raises(ValueError):
        ApiClient(base)














# Stress tests: hostile inputs and untrusted responses.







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










def test_stress_server_error_does_not_read_or_expose_body(http):
    http.return_value = response(503, {"detail": "private database host"})
    with pytest.raises(ServiceUnavailableError) as caught:
        ApiClient("https://backend.example")._request("GET", "items")
    assert "database" not in str(caught.value)
    http.return_value.json.assert_not_called()
