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
