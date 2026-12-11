"""Token authentication and local session cleanup."""

from unittest.mock import Mock

import pytest
import requests

from safeserve_tui.api import (
    AccessDeniedError, ApiClient, ApiError, AuthenticationError,
    ServiceUnavailableError,
)


@pytest.fixture
def http(monkeypatch):
    request = Mock()
    request.return_value.status_code = 200
    request.return_value.json.return_value = {"key": "test-token"}
    monkeypatch.setattr(requests.Session, "request", request)
    return request


def test_login_preserves_credentials_and_sets_token(http):
    client = ApiClient("https://backend.example")
    assert not client.authenticated
    client.login(" user ", " secret ")
    assert client.authenticated
    assert client._session.headers["Authorization"] == "Token test-token"
    assert http.call_args.args == (
        "POST", "https://backend.example/api/v1/auth/login/",
    )
    assert http.call_args.kwargs["json"] == {
        "username": " user ", "password": " secret ",
    }


@pytest.mark.parametrize("data", [None])
def test_login_rejects_missing_or_unusable_token(http, data):
    http.return_value.json.return_value = data
    client = ApiClient("https://backend.example")
    with pytest.raises(ApiError):
        client.login("user", "secret")
    assert not client.authenticated


def test_failed_relogin_forgets_previous_authentication(http):
    client = ApiClient("https://backend.example")
    client.login("user", "secret")
    http.return_value.status_code = 400
    with pytest.raises(ApiError):
        client.login("other", "wrong")
    assert not client.authenticated
    assert "Authorization" not in client._session.headers


def test_login_discards_session_cookies(http):
    client = ApiClient("https://backend.example")
    client._session.cookies.set("sessionid", "old-cookie")

    def receive_cookie(*args, **kwargs):
        assert not client._session.cookies
        client._session.cookies.set("sessionid", "new-cookie")
        return http.return_value

    http.side_effect = receive_cookie
    client.login("user", "secret")
    assert client.authenticated
    assert not client._session.cookies




@pytest.mark.parametrize("status, error", [
    (401, AuthenticationError), (403, AccessDeniedError),
])
def test_401_clears_token_but_403_keeps_it(http, status, error):
    client = ApiClient("https://backend.example")
    client.login("user", "secret")
    http.return_value.status_code = status
    with pytest.raises(error):
        client._request("GET", "private", requires_auth=True)
    assert client.authenticated == (status == 403)
    assert not client._session.cookies




def test_logout_without_session_is_local_only(http):
    client = ApiClient("https://backend.example")
    client._session.cookies.set("sessionid", "stale")
    client.logout()
    assert not client.authenticated
    assert not client._session.cookies
    http.assert_not_called()


def test_failed_logout_cleans_locally_and_reports_remote_failure(http):
    client = ApiClient("https://backend.example")
    client.login("user", "secret")
    http.return_value.status_code = 503
    with pytest.raises(ServiceUnavailableError):
        client.logout()
    assert not client.authenticated
    assert not client._session.cookies


# Stress tests: hostile tokens, untrusted errors, and failure cleanup.

@pytest.mark.parametrize("token", ["bad\r\nInjected: value"])
def test_stress_invalid_token_after_login_cannot_restore_old_session(http, token):
    client = ApiClient("https://backend.example")
    client.login("user", "secret")
    http.return_value.json.return_value = {"key": token}
    with pytest.raises(ApiError):
        client.login("user", "secret")
    assert not client.authenticated
    assert not client._session.cookies








