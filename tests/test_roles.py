"""Role snapshots and navigation with real client, menus and CLI."""

from collections.abc import Iterator
from unittest.mock import Mock

import pytest
import requests

from safeserve_tui import app
from safeserve_tui.api import ApiClient, InvalidResponseError
from tests.test_read_resources import response, transport


@pytest.mark.parametrize("roles", [["waiters", "managers"]])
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




@pytest.mark.parametrize("profile", [
    {"roles": ["staff"]},
    {"roles": ["managers", "managers"]},
])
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
    (["managers"], 15),
    (["waiters", "managers"], 15),
    (["waiters"], 8),
    ([], 2),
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


@pytest.mark.parametrize("profile", [None])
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


@pytest.mark.parametrize("first, second", [(["managers"], ["waiters"])])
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












@pytest.mark.parametrize("fields", [
    {"is_staff": True, "is_superuser": True, "username": "managers"},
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






