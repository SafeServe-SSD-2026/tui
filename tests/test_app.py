"""Application flows with only terminal input and network I/O simulated."""

import json
from unittest.mock import Mock

import pytest
import requests

from safeserve_tui import app


def response(status=200):
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps({"key": "private-token"}).encode()
    return result


@pytest.fixture
def io(monkeypatch):
    reader = Mock(side_effect=["user", "1"])
    password = Mock(return_value="private-password")
    send = Mock(return_value=response())
    send.sessions = []
    profiles = Mock(return_value=resource_response({"roles": ["managers"]}))
    send.profiles = profiles

    def transmit(session, request, **kwargs):
        send.sessions.append(session)
        if request.url.endswith("/api/v1/auth/user/"):
            assert request.method == "GET"
            assert request.body is None
            assert request.headers["Authorization"] == "Token private-token"
            assert "Cookie" not in request.headers
            assert kwargs["timeout"] == 10
            assert kwargs["allow_redirects"] is False
            return profiles(request, **kwargs)
        return send(request, **kwargs)

    monkeypatch.setattr("builtins.input", reader)
    monkeypatch.setattr("getpass.getpass", password)
    monkeypatch.setattr(requests.Session, "send", transmit)
    yield reader, password, send
    successful_logins = 0
    for index, call in enumerate(send.call_args_list):
        if call.args[0].url.endswith("/auth/login/"):
            following = send.call_args_list[index + 1:index + 2]
            if following and "Authorization" in following[0].args[0].headers:
                successful_logins += 1
    assert profiles.call_count == successful_logins


def test_login_and_exit_use_real_client_and_menu(io, capsys):
    _, password, send = io
    assert app.run("https://backend.example") == 0
    paths = [call.args[0].url.rsplit("/", 2)[-2]
             for call in send.call_args_list]
    assert paths == ["login", "logout"]
    assert (send.call_args.args[0].headers["Authorization"]
            == "Token private-token")
    password.assert_called_once_with("Password: ")
    output = capsys.readouterr()
    assert "0) Logout" in output.out and "1) Exit" in output.out
    assert "private-password" not in output.out + output.err
    assert "private-token" not in output.out + output.err


def test_failed_login_can_retry(io, capsys):
    reader, _, send = io
    reader.side_effect = ["wrong", "user", "1"]
    send.side_effect = [response(400), response(), response()]
    assert app.run("https://backend.example") == 0
    assert send.call_count == 3
    assert "Login failed" in capsys.readouterr().err


def test_logout_returns_to_login(io):
    reader, password, send = io
    reader.side_effect = ["user", "0", "user", "1"]
    assert app.run("https://backend.example") == 0
    assert password.call_count == 2 and send.call_count == 4


def test_invalid_choice_repeats_menu(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "invalid", "-1", "15", "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.out.count("0) Logout") == 4
    assert output.err.count("Invalid choice") == 3
    assert ("Enter 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13 or 14."
            in output.err)
    assert send.call_count == 2


@pytest.mark.parametrize("problem", [EOFError, KeyboardInterrupt])
def test_input_interruption_attempts_logout(io, problem):
    reader, _, send = io
    reader.side_effect = ["user", problem()]
    assert app.run("https://backend.example") == 0
    assert send.call_count == 2


def test_unavailable_password_input_terminates(io, capsys):
    import getpass
    import warnings

    def unavailable(*args, **kwargs):
        warnings.warn("Cannot hide input", getpass.GetPassWarning)

    _, password, send = io
    password.side_effect = unavailable
    assert app.run("https://backend.example") == 1
    send.assert_not_called()
    assert "Hidden password input unavailable" in capsys.readouterr().err


@pytest.mark.parametrize("arguments", [
    [], ["--server"], ["--server", "ftp://bad"], ["--unknown"],
])
def test_invalid_cli_arguments_terminate_without_traceback(arguments):
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, "-m", "safeserve_tui", *arguments],
        input="", text=True, capture_output=True, timeout=10,
    )
    assert result.returncode == 2
    assert result.stderr and "Traceback" not in result.stderr


def test_cli_server_argument_runs_application(io):
    from safeserve_tui.__main__ import main

    assert main(["--server", "https://backend.example"]) == 0
    assert io[2].call_count == 2


@pytest.mark.parametrize("status, message", [
    (503, "Service unavailable"),
    (400, "Request rejected"),
    (401, "Request rejected"),
    (403, "Request rejected"),
])
def test_login_failure_distinguishes_service_from_rejection(
    io, capsys, status, message,
):
    reader, _, send = io
    reader.side_effect = ["user", "user", "1"]
    send.side_effect = [response(status), response(), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert message in output.err
    assert "credentials" not in output.err.lower()
    assert output.out.count("0) Logout") == 1
    assert "Authorization" not in send.call_args_list[1].args[0].headers
    assert (send.call_args.args[0].headers["Authorization"]
            == "Token private-token")


# Stress tests: repeated failures, interrupted input, and cleanup errors.

def test_repeated_login_and_navigation_errors_do_not_expose_secrets(
    io, capsys,
):
    reader, _, send = io
    reader.side_effect = ["user"] * 4 + ["x", "999", "", "1"]
    send.side_effect = [response(400)] * 3 + [response(), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err.count("Login failed") == 3
    assert output.err.count("Invalid choice") == 3
    assert "private-password" not in output.out + output.err
    assert "private-token" not in output.out + output.err


@pytest.mark.parametrize("stage", ["username", "password"])
@pytest.mark.parametrize("problem", [EOFError, KeyboardInterrupt])
def test_stress_interrupted_credentials_never_contact_network(
    io, stage, problem,
):
    reader, password, send = io
    if stage == "username":
        reader.side_effect = problem()
    else:
        password.side_effect = problem()
    assert app.run("https://backend.example") == 0
    send.assert_not_called()


def test_unreachable_server_allows_cancellation(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", EOFError()]
    send.side_effect = requests.ConnectionError(
        "private-password private-token",
    )
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Login failed" in output.err
    assert "private-password" not in output.err
    assert "private-token" not in output.err


@pytest.mark.parametrize("choice", ["0", "1"])
@pytest.mark.parametrize("problem", [
    requests.Timeout("private-token"), KeyboardInterrupt(),
])
def test_stress_logout_failure_never_restores_token(
    io, capsys, choice, problem,
):
    reader, _, send = io
    reader.side_effect = ["user", choice, EOFError()]
    send.side_effect = [response(), problem]
    result = app.run("https://backend.example")
    assert result in (0, 1)
    assert send.call_count == 2
    output = capsys.readouterr()
    assert "private-token" not in output.out + output.err
    assert "Traceback" not in output.err
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies


@pytest.mark.parametrize("failure", [
    requests.Timeout("private-password private-token\x1b[31m"),
    requests.ConnectionError("private-password private-token\ninternal host"),
    400, 401, 403, 503,
])
def test_stress_hostile_login_failure_then_success(io, capsys, failure):
    reader, _, send = io
    reader.side_effect = ["user", "user", "0", EOFError()]
    if isinstance(failure, int):
        failed = response(failure)
        failed._content = json.dumps({
            "detail": "private-password private-token\x1b[31m\ninternal host",
        }).encode()
    else:
        failed = failure
    send.side_effect = [failed, response(), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    unavailable = not isinstance(failure, int) or failure == 503
    expected = "Service unavailable" if unavailable else "Request rejected"
    assert expected in output.err
    assert output.out.count("0) Logout") == 1
    assert "Session ended" in output.out
    for forbidden in (
        "private-password", "private-token", "\x1b", "internal host",
    ):
        assert forbidden not in output.out + output.err
    assert "Authorization" not in send.call_args_list[1].args[0].headers
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies


def test_stress_interrupted_login_request_clears_cookies(io, capsys):
    _, _, send = io

    def interrupted(*args, **kwargs):
        send.sessions[-1].cookies.set("sessionid", "private-cookie")
        raise KeyboardInterrupt

    send.side_effect = interrupted
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Session ended" in output.out
    assert "private-cookie" not in output.out + output.err
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies


@pytest.fixture(params=[
    ("2", "dishes", {"id": 9, "name": "Soup", "category": "APP",
                     "price": 123, "available": False},
     "id:        9"),
    ("3", "tables", {"id": 9, "number": 7}, "id:        9"),
])
def resource(request):
    return request.param


def resource_response(data, status=200):
    result = response(status)
    result._content = json.dumps(data).encode()
    return result


def test_resource_reads_reload_and_return_to_menu(io, capsys, resource):
    choice, path, row, line = resource
    reader, _, send = io
    reader.side_effect = ["user", choice, choice, "1"]
    send.side_effect = [response(), resource_response([row, row | {"id": 0}]),
                        resource_response([]), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert f"{choice}) {path.title()}" in output.out
    assert output.out.count(f"Loading {path}...") == 2
    for field, value in row.items():
        if field == "price":
            value = "1,23 €"
        assert f"{field + ':':<11}{value}" in output.out
    assert output.out.index(line) < output.out.index("id:        0")
    assert f"No {path} available." in output.out
    assert output.out.count("0) Logout") == 3
    assert output.err == ""
    for call in send.call_args_list[1:3]:
        request = call.args[0]
        assert request.method == "GET" and request.body is None
        assert request.url.endswith(f"/restaurant/{path}/")
        assert request.headers["Authorization"] == "Token private-token"
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies


@pytest.mark.parametrize("status, message", [
    (401, "Authentication required"), (403, "Access denied"),
    (503, "Service unavailable"), (400, "Request rejected"),
])
def test_resource_errors_have_distinct_safe_messages(
    io, capsys, resource, status, message,
):
    choice = resource[0]
    reader, password, send = io
    reader.side_effect = ["user", choice] + (
        ["user", "1"] if status == 401 else ["1"]
    )
    replies = [response(), resource_response({
        "detail": "private-password private-token\x1b[31m",
    }, status)]
    send.side_effect = replies + (
        [response(), response()] if status == 401 else [response()]
    )
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert message in output.err and "logout failed" not in output.err
    assert password.call_count == (2 if status == 401 else 1)
    next_request = send.call_args_list[2].args[0]
    assert ("Authorization" in next_request.headers) == (status != 401)
    for secret in ("private-password", "private-token", "\x1b", "Traceback"):
        assert secret not in output.out + output.err
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies


@pytest.mark.parametrize("data", [
    {}, [None], [{}], [{"id": True, "number": 7}],
    [{"id": 1, "number": "7"}], [{"id": 1, "number": None}],
])
def test_incompatible_resource_response_is_not_empty(io, capsys, data):
    reader, _, send = io
    reader.side_effect = ["user", "3", "1"]
    send.side_effect = [response(), resource_response(data), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Request rejected" in output.err
    assert "No tables" not in output.out and "id:" not in output.out
    assert "logout failed" not in output.err


@pytest.mark.parametrize("field, bad", [
    ("id", True), ("name", 1), ("category", None),
    ("price", "123"), ("price", True), ("price", False),
    ("available", 0),
])
def test_bad_dish_fields_never_print_partial_lists(io, capsys, field, bad):
    reader, _, send = io
    row = {"id": 1, "name": "Soup", "category": "APP",
           "price": 123, "available": False}
    reader.side_effect = ["user", "2", "1"]
    send.side_effect = [
        response(), resource_response([row, row | {field: bad}]), response(),
    ]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Request rejected" in output.err and "id:" not in output.out


@pytest.mark.parametrize("field", ["name", "category"])
def test_resource_text_escapes_terminal_controls(io, capsys, field):
    reader, _, send = io
    controls = "".join(map(chr, [*range(32), *range(127, 160),
                                0x2028, 0x2029, 0x202e, 0x2066, 0xfeff]))
    row = {"id": 0, "name": " Caffè ", "category": "future", "price": -1,
           "available": False, "extra": "private-password private-token"}
    row[field] = controls
    reader.side_effect = ["user", "2", "1"]
    send.side_effect = [response(), resource_response([row]), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    unwrapped = "".join(
        line[2:-2].rstrip() for line in output.out.splitlines()
        if line.startswith("| ")
    )
    assert "".join(ascii(char)[1:-1] for char in controls) in unwrapped
    assert all(char.isprintable() or char == "\n" for char in output.out)
    assert "price:     -0,01 €" in output.out and output.err == ""
    for secret in ("private-password", "private-token"):
        assert secret not in output.out + output.err


@pytest.mark.parametrize("failure", [403, 503, 422, "invalid JSON",
                                    requests.Timeout("private-token")])
def test_resource_failure_then_success(io, capsys, resource, failure):
    choice, _, row, line = resource
    reader, _, send = io
    failed = resource_response({"detail": "private-token"}, failure) if (
        isinstance(failure, int)
    ) else failure
    if isinstance(failed, str):
        failed = response()
        failed._content = b"private-token <html>invalid JSON</html>"
    reader.side_effect = ["user", choice, choice, "1"]
    send.side_effect = [
        response(), failed, resource_response([row]), response(),
    ]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert line in output.out and output.err
    assert "private-token" not in output.out + output.err
    assert "logout failed" not in output.err and send.call_count == 4


@pytest.mark.parametrize("problem", [EOFError, KeyboardInterrupt])
def test_resource_input_interruption_preserves_cleanup(
    io, capsys, resource, problem,
):
    choice, _, row, _ = resource
    reader, _, send = io
    reader.side_effect = ["user", choice, problem()]
    send.side_effect = [response(), resource_response([row]), response()]
    assert app.run("https://backend.example") == 0
    assert "Session ended" in capsys.readouterr().out
    assert send.call_count == 3
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies


def test_resource_request_interruption_preserves_cleanup(io, resource):
    reader, _, send = io
    reader.side_effect = ["user", resource[0]]
    send.side_effect = [response(), KeyboardInterrupt(), response()]
    assert app.run("https://backend.example") == 0
    assert send.call_args.args[0].url.endswith("/auth/logout/")
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies



def test_workspace_explains_navigation_without_exposing_identity(io, capsys):
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr().out
    assert "SAFESERVE / SIGN IN" in output
    assert "SAFESERVE / WORKSPACE" in output
    assert "Password stays hidden" in output
    assert "Authenticated" in output
    assert "Enter a number and press Enter." in output
    assert "2 / 3 / 4 reload live data" in output
    assert "Goodbye." in output
    for secret in ("private-password", "private-token", "backend.example"):
        assert secret not in output



def test_interrupted_resource_render_still_cleans_session(
    io, capsys, monkeypatch, resource,
):
    reader, _, send = io
    choice, path, row, _ = resource
    reader.side_effect = ["user", choice]
    send.side_effect = [response(), resource_response([row]), response()]
    original_print = print

    def interrupt_panel(*args, **kwargs):
        if args and path.upper() in str(args[0]):
            raise KeyboardInterrupt
        original_print(*args, **kwargs)

    monkeypatch.setattr("builtins.print", interrupt_panel)
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Session ended" in output.out
    assert send.call_args.args[0].url.endswith("/auth/logout/")
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies
    assert "private-token" not in output.out + output.err


@pytest.fixture
def orders():
    return [
        {"id": 91, "table": 37, "seats": 4, "total": 1234567890123456789,
         "items": [
             {"id": 81, "order": 91, "dish": 62, "dish_name": "Soup",
              "quantity": 3},
             {"id": 12, "order": 91, "dish": 24, "dish_name": "Bread",
              "quantity": 2},
         ]},
        {"id": 2, "table": 10, "seats": 1, "total": 0, "items": []},
    ]


def test_orders_reload_and_return_to_menu(io, capsys, orders):
    reader, _, send = io
    reader.side_effect = ["user", "4", "4", "1"]
    send.side_effect = [response(), resource_response(orders),
                        resource_response([]), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err == ""
    assert output.out.count("4) Orders") == 3
    assert output.out.count("Loading orders...") == 2
    for label, value in [
        ("Order ID", 91), ("Table ID", 37), ("Seats", 4),
        ("Total", "12345678901234567,89 €"), ("Item ID", 81),
        ("Order ID", 91), ("Dish ID", 62), ("Dish name", "Soup"),
        ("Quantity", 3), ("Item ID", 12), ("Order ID", 91),
        ("Dish ID", 24), ("Dish name", "Bread"), ("Quantity", 2),
        ("Table ID", 10), ("Seats", 1), ("Total", "0,00 €"),
    ]:
        assert f"{label + ':':<11}{value}" in output.out
    assert output.out.index("Order ID:  91") < output.out.index("Order ID:  2")
    assert (
        output.out.index("Item ID:   81") < output.out.index("Item ID:   12")
    )
    assert "No items in this order." in output.out
    assert "No orders available." in output.out
    assert "Records: 2" in output.out and "Records: 0" in output.out
    assert "Select this screen again to refresh." in output.out
    assert output.out.count("0) Logout") == 3
    assert len(send.call_args_list) == 4
    for call in send.call_args_list[1:3]:
        request = call.args[0]
        assert request.method == "GET" and request.body is None
        assert request.url.endswith("/restaurant/orders/")
        assert request.headers["Authorization"] == "Token private-token"
    for secret in ("private-password", "private-token"):
        assert secret not in output.out + output.err
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies


@pytest.mark.parametrize("position", ["first", "last"])
def test_orders_reject_item_from_another_order(io, capsys, orders, position):
    if position == "first":
        orders[0]["items"][0]["order"] = 92
    else:
        orders[1]["items"] = [
            item | {"order": orders[1]["id"]} for item in orders[0]["items"]
        ]
        orders[1]["items"][-1]["order"] = orders[0]["id"]
    orders[0]["extra"] = "private-password private-token"
    reader, _, send = io
    reader.side_effect = ["user", "4", "1"]

    def transmit(request, **kwargs):
        assert "Cookie" not in request.headers
        if request.url.endswith("/restaurant/orders/"):
            send.sessions[-1].cookies.set("sessionid", "private-cookie")
            return resource_response(orders)
        return response()

    send.side_effect = transmit
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Request rejected or incompatible response." in output.err
    for label in ("Records:", "Order ID:", "Table ID:", "Seats:", "Total:",
                  "Item ID:", "Dish ID:", "Dish name:", "Quantity:"):
        assert label not in output.out
    assert send.call_count == 3
    assert send.call_args.args[0].url.endswith("/auth/logout/")
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies
    for secret in ("private-password", "private-token", "private-cookie",
                   "Soup", "Bread", "Traceback"):
        assert secret not in output.out + output.err


@pytest.mark.parametrize("status, message", [
    (401, "Authentication required"), (403, "Access denied"),
    (503, "Service unavailable"), (400, "Request rejected"),
])
def test_order_errors_preserve_authentication_contract(
    io, capsys, status, message,
):
    reader, password, send = io
    reader.side_effect = ["user", "4"] + (
        ["user", "1"] if status == 401 else ["1"]
    )
    send.side_effect = [response(), resource_response({
        "detail": "private-password private-token\x1b[31m",
    }, status)] + (
        [response(), response()] if status == 401 else [response()]
    )
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert message in output.err and "logout failed" not in output.err
    assert password.call_count == (2 if status == 401 else 1)
    next_request = send.call_args_list[2].args[0]
    assert ("Authorization" in next_request.headers) == (status != 401)
    assert "Records:" not in output.out
    for secret in ("private-password", "private-token", "\x1b", "Traceback"):
        assert secret not in output.out + output.err
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies


@pytest.mark.parametrize("data", [None, {}, [None], [{}], [{"items": []}]])
def test_incompatible_orders_are_errors_without_records(io, capsys, data):
    reader, _, send = io
    reader.side_effect = ["user", "4", "1"]
    send.side_effect = [response(), resource_response(data), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Request rejected" in output.err
    assert "No orders" not in output.out and "Records:" not in output.out
    assert "Order ID:" not in output.out


@pytest.mark.parametrize("scope, field", [
    ("order", "id"), ("order", "table"), ("order", "seats"),
    ("order", "total"), ("order", "items"),
    ("item", "id"), ("item", "order"), ("item", "dish"),
    ("item", "dish_name"), ("item", "quantity"),
])
@pytest.mark.parametrize("defect", ["missing", "wrong type", "bool"])
def test_adversarial_second_order_never_renders_partial_data(
    io, capsys, orders, scope, field, defect,
):
    orders[1]["items"] = [orders[0]["items"][0] | {"order": orders[1]["id"]}]
    target = orders[1] if scope == "order" else orders[1]["items"][0]
    if defect == "missing":
        del target[field]
    elif defect == "bool":
        target[field] = True
    else:
        target[field] = (
            0 if field in ("items", "dish_name") else "private-token"
        )
    reader, _, send = io
    reader.side_effect = ["user", "4", "1"]
    send.side_effect = [response(), resource_response(orders), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Request rejected or incompatible response." in output.err
    assert "Records:" not in output.out and "Order ID:" not in output.out
    assert "No orders" not in output.out and "Soup" not in output.out
    for secret in ("private-password", "private-token", "Traceback"):
        assert secret not in output.out + output.err


@pytest.mark.parametrize("bad", [None, {}, "items", [None], [1], [True], [[]]])
def test_adversarial_item_containers_are_rejected(io, capsys, orders, bad):
    orders[1]["items"] = bad
    reader, _, send = io
    reader.side_effect = ["user", "4", "1"]
    send.side_effect = [response(), resource_response(orders), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Request rejected" in output.err
    assert "Records:" not in output.out and "Order ID:" not in output.out


def test_orders_only_validate_structure_and_ignore_extra_fields(
    io, capsys, orders,
):
    order = orders[0]
    order.update(id=-7, table=0, seats=-1, total=-99,
                 extra="private-password private-token")
    for row in order["items"]:
        row["order"] = order["id"]
    item = order["items"][1]
    item.update(id=-5, dish=-3, quantity=0,
                extra="private-password private-token")
    reader, _, send = io
    reader.side_effect = ["user", "4", "1"]
    send.side_effect = [response(), resource_response(orders), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err == ""
    for line in (
        "Order ID:  -7", "Table ID:  0", "Seats:     -1", "Total:     -0,99 €",
        "Item ID:   -5", "Dish ID:   -3",
        "Dish name: Bread", "Quantity:  0",
    ):
        assert line in output.out
    for secret in ("private-password", "private-token"):
        assert secret not in output.out + output.err
    assert send.call_count == 3


def test_order_dish_names_escape_terminal_controls(io, capsys, orders):
    controls = "".join(map(chr, [*range(32), *range(127, 160),
                                0x2028, 0x2029, 0x202e, 0x2066, 0xfeff]))
    orders[0]["items"][0]["dish_name"] = controls
    reader, _, send = io
    reader.side_effect = ["user", "4", "1"]
    send.side_effect = [response(), resource_response(orders), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    unwrapped = "".join(
        line[2:-2].rstrip() for line in output.out.splitlines()
        if line.startswith("| ")
    )
    assert "".join(ascii(char)[1:-1] for char in controls) in unwrapped
    assert all(char.isprintable() or char == "\n" for char in output.out)
    assert output.err == ""


@pytest.mark.parametrize("failure", [
    403, 503, 422, "invalid JSON", "malformed items", "wrong order",
    requests.Timeout("private-token private-password"),
])
def test_orders_failure_then_success(io, capsys, orders, failure):
    failed = resource_response({"detail": "private-token"}, failure) if (
        isinstance(failure, int)
    ) else failure
    if failure == "invalid JSON":
        failed = response()
        failed._content = b"private-token <html>invalid JSON</html>"
    elif failure == "malformed items":
        failed = resource_response([orders[0] | {"items": [None]}])
    elif failure == "wrong order":
        failed = resource_response([orders[0] | {"items": [
            orders[0]["items"][0] | {"order": orders[1]["id"]},
        ]}])
    reader, password, send = io
    reader.side_effect = ["user", "4", "4", "1"]
    send.side_effect = [response(), failed, resource_response(orders),
                        response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.out.count("Records: 2") == 1
    assert "Order ID:  91" in output.out
    assert output.out.count("0) Logout") == 3
    assert password.call_count == 1 and send.call_count == 4
    assert output.err and "logout failed" not in output.err
    for secret in ("private-token", "private-password", "Traceback"):
        assert secret not in output.out + output.err


@pytest.mark.parametrize("problem", [EOFError, KeyboardInterrupt])
def test_orders_input_interruption_cleans_session(io, capsys, orders, problem):
    reader, _, send = io
    reader.side_effect = ["user", "4", problem()]
    send.side_effect = [response(), resource_response(orders), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Session ended" in output.out
    assert send.call_count == 3
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies
    for secret in ("private-token", "private-password", "Traceback"):
        assert secret not in output.out + output.err


@pytest.mark.parametrize("stage", ["request", "render"])
def test_orders_interruption_cleans_token_and_cookies(
    io, capsys, orders, monkeypatch, stage,
):
    reader, _, send = io
    reader.side_effect = ["user", "4"]

    def transmit(request, **kwargs):
        if request.url.endswith("/orders/"):
            send.sessions[-1].cookies.set("sessionid", "private-cookie")
            if stage == "request":
                raise KeyboardInterrupt
            return resource_response(orders)
        assert "Cookie" not in request.headers
        return response()

    send.side_effect = transmit
    original_print = print

    def interrupt_panel(*args, **kwargs):
        if args and "| ORDERS " in str(args[0]):
            raise KeyboardInterrupt
        original_print(*args, **kwargs)

    if stage == "render":
        monkeypatch.setattr("builtins.print", interrupt_panel)
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Session ended" in output.out and output.err == ""
    assert send.call_count == 3
    assert send.call_args.args[0].url.endswith("/auth/logout/")
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies
    for secret in ("private-token", "private-password", "private-cookie"):
        assert secret not in output.out + output.err
