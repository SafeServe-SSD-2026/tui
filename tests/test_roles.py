"""Role snapshots and navigation with real client, menus and CLI."""

from collections.abc import Iterator
from unittest.mock import Mock

import pytest
import requests

from safeserve_tui import app
from safeserve_tui.api import (
    ApiClient, ApiError, AuthenticationError,
    InvalidResponseError, ServiceUnavailableError,
)
from tests.test_read_resources import response, transport


@pytest.mark.parametrize("roles", [
    [], ["waiters"], ["managers"], ["waiters", "managers"],
    ["managers", "waiters"],
])
def test_roles_request_and_immutable_snapshot(
    transport: tuple[ApiClient, Mock],
    roles: list[str],
) -> None:
    client, send = transport
    assert client.roles is None
    send.return_value = response({"roles": roles, "email": "private-profile"})
    assert client.acquire_roles() == frozenset(roles)
    assert client.roles == frozenset(roles)
    assert isinstance(client.roles, frozenset)
    send.assert_called_once()
    request = send.call_args.args[0]
    assert request.method == "GET"
    assert request.url == "https://backend.example/api/v1/auth/user/"
    assert request.headers["Authorization"] == "Token test-token"
    assert request.body is None
    assert "Content-Type" not in request.headers
    assert send.call_args.kwargs["timeout"] == 10
    assert send.call_args.kwargs["allow_redirects"] is False
    assert "private-profile" not in repr(client.__dict__)


INVALID_PROFILES = [
    None, [], "private-profile", {}, {"roles": None}, {"roles": "managers"},
    {"roles": {}}, {"roles": [None]}, {"roles": [True]}, {"roles": [1]},
    {"roles": [[]]}, {"roles": [{}]}, {"roles": ["staff"]},
    {"roles": ["managers", "managers"]},
    {"roles": ["waiters", "waiters"]},
    {"roles": ["waiters", "managers", "unknown"]},
    {"roles": ["Managers"]}, {"roles": [" waiters"]},
    {"roles": ["managers\x1b[31m"]},
]


@pytest.mark.parametrize("profile", INVALID_PROFILES)
def test_invalid_profile_erases_previous_roles(
    transport: tuple[ApiClient, Mock],
    profile: object,
) -> None:
    client, send = transport
    send.return_value = response({"roles": ["managers"]})
    client.acquire_roles()
    send.reset_mock()
    send.return_value = response(profile)
    with pytest.raises(InvalidResponseError, match="Invalid server response"):
        client.acquire_roles()
    assert client.roles is None and client.authenticated
    send.assert_called_once()


def test_roles_without_token_never_contacts_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    send = Mock()
    monkeypatch.setattr(requests.Session, "send", send)
    client = ApiClient("https://backend.example")
    with pytest.raises(AuthenticationError):
        client.acquire_roles()
    assert client.roles is None
    send.assert_not_called()


@pytest.mark.parametrize("status", [
    201, 202, 204, 301, 302, 307, 400, 401, 403, 404, 500, 503,
])
def test_role_failure_clears_snapshot_not_valid_token(
    transport: tuple[ApiClient, Mock],
    status: int,
) -> None:
    client, send = transport
    send.return_value = response({"roles": ["managers"]})
    client.acquire_roles()
    send.reset_mock()
    send.return_value = response({"roles": ["managers"]}, status)
    with pytest.raises(ApiError):
        client.acquire_roles()
    assert client.roles is None
    assert client.authenticated == (status != 401)
    send.assert_called_once()


@pytest.mark.parametrize("problem", [
    requests.Timeout, requests.ConnectionError, KeyboardInterrupt,
])
def test_interrupted_acquisition_forgets_roles_and_cookies(
    transport: tuple[ApiClient, Mock],
    problem: type[BaseException] | BaseException,
) -> None:
    client, send = transport
    send.return_value = response({"roles": ["managers"]})
    client.acquire_roles()

    def fail(request: requests.PreparedRequest, **kwargs: object) -> None:
        assert "Cookie" not in request.headers
        client._session.cookies.set("sessionid", "private-cookie")
        raise problem("private-token private-password")

    send.side_effect = fail
    expected = KeyboardInterrupt if problem is KeyboardInterrupt else ApiError
    with pytest.raises(expected):
        client.acquire_roles()
    assert client.roles is None and not client._session.cookies


@pytest.mark.parametrize("action", ["login", "logout", "401", "403"])
def test_session_events_clear_or_preserve_roles(
    transport: tuple[ApiClient, Mock],
    action: str,
) -> None:
    client, send = transport
    send.return_value = response({"roles": ["waiters"]})
    client.acquire_roles()
    send.return_value = response({"key": "next-token"})
    if action == "login":
        client.login("other", "secret")
    elif action == "logout":
        send.return_value.status_code = 503
        with pytest.raises(ServiceUnavailableError):
            client.logout()
    else:
        send.return_value.status_code = int(action)
        with pytest.raises(ApiError):
            client.list_dishes()
    assert client.roles == (frozenset({"waiters"}) if action == "403"
                            else None)


@pytest.fixture
def role_io(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[Mock, Mock, Mock, list[requests.PreparedRequest]]]:
    reader = Mock()
    monkeypatch.setattr("builtins.input", reader)
    monkeypatch.setattr(
        "getpass.getpass", Mock(return_value="private-password"),
    )
    profiles = Mock(return_value=response({"roles": ["managers"]}))
    operations = Mock(return_value=response([]))
    calls = []
    sessions = []

    def transmit(
        session: requests.Session,
        request: requests.PreparedRequest,
        **kwargs: object,
    ) -> requests.Response:
        calls.append(request)
        sessions.append(session)
        assert "Cookie" not in request.headers
        assert kwargs["timeout"] == 10
        assert kwargs["allow_redirects"] is False
        if request.url.endswith("/auth/user/"):
            assert request.method == "GET" and request.body is None
            assert request.headers["Authorization"] == "Token private-token"
            return profiles(request)
        if "/restaurant/" in request.url:
            return operations(request)
        assert request.method == "POST"
        return response({"key": "private-token"})

    monkeypatch.setattr(requests.Session, "send", transmit)
    yield reader, profiles, operations, calls
    for session in sessions:
        assert "Authorization" not in session.headers
        assert not session.cookies


@pytest.mark.parametrize("roles, size", [
    (["managers"], 15), (["waiters", "managers"], 15),
    (["managers", "waiters"], 15), (["waiters"], 8), ([], 2),
])
def test_current_menu_and_hidden_dispatch(
    role_io: tuple[Mock, Mock, Mock, list[requests.PreparedRequest]],
    capsys: pytest.CaptureFixture[str],
    roles: list[str],
    size: int,
) -> None:
    from safeserve_tui.__main__ import main

    reader, profiles, operations, calls = role_io
    profiles.return_value = response({"roles": roles,
                                      "username": "private-profile"})
    reader.side_effect = ["user", *map(str, range(size, 15)), "-1", "x", "1"]
    assert main(["--server", "https://backend.example"]) == 0
    output = capsys.readouterr()
    profiles.assert_called_once()
    operations.assert_not_called()
    labels = ["Logout", "Exit", "Dishes", "Tables", "Orders", "Open order",
              "Add dish to order", "Update item quantity", "Create dish",
              "Update dish", "Delete dish", "Create table", "Update table",
              "Delete table", "Delete order"]
    for index, label in enumerate(labels):
        assert (f"{index}) {label}" in output.out) == (index < size)
    assert ("No operational role" in output.out) == (not roles)
    if size < 15:
        assert "manager" not in output.out.lower()
    if size == 2:
        assert "reload live data" not in output.out
    assert f"or {size - 1}." in output.err
    assert len(calls) == 3
    for secret in ("private-profile", "private-token", "private-password"):
        assert secret not in output.out + output.err


@pytest.mark.parametrize("profile", INVALID_PROFILES)
def test_incompatible_profile_never_exposes_operations(
    role_io: tuple[Mock, Mock, Mock, list[requests.PreparedRequest]],
    capsys: pytest.CaptureFixture[str],
    profile: object,
) -> None:
    reader, profiles, operations, _ = role_io
    profiles.return_value = response(profile)
    reader.side_effect = ["user", *map(str, range(2, 15)), "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "No operational role" not in output.out
    assert "Roles unavailable" in output.err
    assert "2) Dishes" not in output.out
    assert "private-profile" not in output.out + output.err
    profiles.assert_called_once()
    operations.assert_not_called()


@pytest.mark.parametrize("first, second", [
    (["managers"], ["waiters"]), (["waiters"], ["managers"]),
    (["managers"], None),
])
def test_relogin_rebuilds_menu(
    role_io: tuple[Mock, Mock, Mock, list[requests.PreparedRequest]],
    capsys: pytest.CaptureFixture[str],
    first: list[str],
    second: list[str] | None,
) -> None:
    reader, profiles, operations, calls = role_io
    profiles.side_effect = [response({"roles": first}),
                            response({"roles": second})]
    reader.side_effect = ["first", "0", "second", "14", "", "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    after = output.out.split("Signed out.")[1]
    assert ("14) Delete order" in after) == (second == ["managers"])
    assert ("DELETE ORDER" in after) == (second == ["managers"])
    assert profiles.call_count == 2
    operations.assert_not_called()
    assert len(calls) == 6


@pytest.mark.parametrize("stage", ["profile", "operation"])
@pytest.mark.parametrize("status", [401, 403])
def test_authorization_errors_preserve_only_correct_session(
    role_io: tuple[Mock, Mock, Mock, list[requests.PreparedRequest]],
    capsys: pytest.CaptureFixture[str],
    stage: str,
    status: int,
) -> None:
    reader, profiles, operations, calls = role_io
    if stage == "profile":
        profiles.side_effect = [response({}, status),
                                response({"roles": ["waiters"]})]
        reader.side_effect = (["user", "user", "1"] if status == 401
                              else ["user", "2", "1"])
    else:
        profiles.return_value = response({"roles": ["waiters"]})
        operations.side_effect = [response({}, status), response([])]
        reader.side_effect = (["user", "2", "user", "1"] if status == 401
                              else ["user", "2", "2", "1"])
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert profiles.call_count == (2 if status == 401 else 1)
    assert sum(r.url.endswith("/login/") for r in calls) == (
        2 if status == 401 else 1
    )
    if stage == "profile":
        operations.assert_not_called()
        assert "Roles unavailable" in output.err
    else:
        assert operations.call_count == (1 if status == 401 else 2)
        assert "8) Create dish" not in output.out


@pytest.mark.parametrize("problem", [
    requests.Timeout("private-token"),
    requests.ConnectionError("private-token"),
    KeyboardInterrupt(), EOFError(),
])
def test_profile_transport_failure_or_interruption(
    role_io: tuple[Mock, Mock, Mock, list[requests.PreparedRequest]],
    capsys: pytest.CaptureFixture[str],
    problem: type[BaseException] | BaseException,
) -> None:
    reader, profiles, operations, calls = role_io
    profiles.side_effect = problem
    reader.side_effect = ["user", "2", "1"]
    # EOFError is outside requests' transport contract; simulate it at input.
    if isinstance(problem, EOFError):
        profiles.side_effect = None
        reader.side_effect = ["user", EOFError()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    profiles.assert_called_once()
    operations.assert_not_called()
    assert calls[-1].url.endswith("/logout/")
    assert "private-token" not in output.out + output.err


def test_invalid_profile_json_forgets_snapshot(
    transport: tuple[ApiClient, Mock],
) -> None:
    client, send = transport
    send.return_value = response({"roles": ["managers"]})
    client.acquire_roles()
    send.return_value.json = Mock(side_effect=ValueError("private-profile"))
    with pytest.raises(InvalidResponseError) as caught:
        client.acquire_roles()
    assert str(caught.value) == "Invalid server response."
    assert client.roles is None and client.authenticated


def test_failed_new_login_forgets_roles(
    transport: tuple[ApiClient, Mock],
) -> None:
    client, send = transport
    send.return_value = response({"roles": ["managers"]})
    client.acquire_roles()
    send.return_value = response({}, 400)
    with pytest.raises(ApiError):
        client.login("other", "wrong")
    assert client.roles is None and not client.authenticated


def test_interrupted_logout_clears_roles(
    transport: tuple[ApiClient, Mock],
) -> None:
    client, send = transport
    send.return_value = response({"roles": ["managers"]})
    client.acquire_roles()
    send.side_effect = KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        client.logout()
    assert client.roles is None and not client.authenticated


@pytest.mark.parametrize("status", [201, 202, 204, 301, 400, 404, 503])
def test_profile_status_failure_has_only_session_choices(
    role_io: tuple[Mock, Mock, Mock, list[requests.PreparedRequest]],
    capsys: pytest.CaptureFixture[str],
    status: int,
) -> None:
    reader, profiles, operations, calls = role_io
    profiles.return_value = response(
        {"roles": ["managers"], "email": "private-profile"}, status,
    )
    reader.side_effect = ["user", *map(str, range(2, 15)), "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    profiles.assert_called_once()
    operations.assert_not_called()
    assert len(calls) == 3
    assert "Roles unavailable" in output.err
    assert "No operational role" not in output.out
    assert "2) Dishes" not in output.out
    assert "private-profile" not in output.out + output.err


@pytest.mark.parametrize("fields", [
    {"is_staff": True, "is_superuser": True, "username": "managers"},
    {"groups": ["managers"], "key": "managers"},
])
def test_profile_flags_never_supply_missing_roles(
    role_io: tuple[Mock, Mock, Mock, list[requests.PreparedRequest]],
    capsys: pytest.CaptureFixture[str],
    fields: dict[str, object],
) -> None:
    reader, profiles, operations, _ = role_io
    profiles.return_value = response(fields)
    reader.side_effect = ["managers", "8", "2", "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Roles unavailable" in output.err
    assert "8) Create dish" not in output.out
    operations.assert_not_called()


@pytest.mark.parametrize("script, method, path, body, reply, status", [
    (["2"], "GET", "dishes/", None, [], 200),
    (["3"], "GET", "tables/", None, [], 200),
    (["4"], "GET", "orders/", None, [], 200),
    (["5", "7", "2", "0"], "POST", "orders/",
     {"table": 7, "seats": 2}, {"id": 9, "table": 7, "seats": 2}, 201),
    (["6", "9", "3", "1", "0"], "POST", "order-items/",
     {"order": 9, "dish": 3, "quantity": 1},
     {"id": 11, "order": 9, "dish": 3, "quantity": 1,
      "dish_name": "Soup"}, 201),
    (["7", "11", "2"], "PATCH", "order-items/11/", {"quantity": 2},
     {"id": 11, "order": 9, "dish": 3, "quantity": 2,
      "dish_name": "Soup"}, 200),
])
def test_waiter_callbacks_keep_existing_request_contract(
    role_io: tuple[Mock, Mock, Mock, list[requests.PreparedRequest]],
    capsys: pytest.CaptureFixture[str],
    script: list[str],
    method: str,
    path: str,
    body: dict[str, int] | None,
    reply: object,
    status: int,
) -> None:
    import json

    reader, profiles, operations, calls = role_io
    profiles.return_value = response({"roles": ["waiters"]})
    operations.return_value = response(reply, status)
    reader.side_effect = ["user", *script, "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err == ""
    profiles.assert_called_once()
    operations.assert_called_once()
    request = operations.call_args.args[0]
    assert request.method == method
    assert request.url == "https://backend.example/api/v1/restaurant/" + path
    assert (json.loads(request.body) if request.body else None) == body
    assert request.headers["Authorization"] == "Token private-token"
    assert len(calls) == 4


def test_both_roles_keep_manager_delete_callback(
    role_io: tuple[Mock, Mock, Mock, list[requests.PreparedRequest]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    reader, profiles, operations, calls = role_io
    profiles.return_value = response({"roles": ["waiters", "managers"]})
    operations.return_value = response(None, 204)
    reader.side_effect = ["user", "14", "9", "1", "1"]
    assert app.run("https://backend.example") == 0
    assert "ORDER DELETED" in capsys.readouterr().out
    profiles.assert_called_once()
    operations.assert_called_once()
    request = operations.call_args.args[0]
    assert request.method == "DELETE"
    assert request.url.endswith("/restaurant/orders/9/")
    assert request.body is None
    assert len(calls) == 4


@pytest.mark.parametrize("roles", [[], ["waiters"]])
def test_profile_extra_fields_never_reach_terminal(
    role_io: tuple[Mock, Mock, Mock, list[requests.PreparedRequest]],
    capsys: pytest.CaptureFixture[str],
    roles: list[str],
) -> None:
    reader, profiles, operations, _ = role_io
    profiles.return_value = response({
        "roles": roles, "email": "private-profile\x1b[31m\nInjected",
        "username": "managers", "is_staff": True,
    })
    reader.side_effect = ["user", "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    for text in ("private-profile", "Injected", "\x1b", "managers"):
        assert text not in output.out + output.err
    operations.assert_not_called()
