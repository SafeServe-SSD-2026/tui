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




def test_cli_server_argument_runs_application(io):
    from safeserve_tui.__main__ import main

    assert main(["--server", "https://backend.example"]) == 0
    assert io[2].call_count == 2




# Stress tests: repeated failures, interrupted input, and cleanup errors.







@pytest.mark.parametrize("choice", ["0", "1"])
@pytest.mark.parametrize("problem", [requests.Timeout("private-token")])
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


@pytest.mark.parametrize("failure", [400])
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


@pytest.mark.parametrize("position", ["last"])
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






@pytest.mark.parametrize("scope, field", [
    ("order", "id"), ("order", "table"), ("order", "seats"),
    ("order", "total"), ("order", "items"),
    ("item", "id"), ("item", "order"), ("item", "dish"),
    ("item", "dish_name"), ("item", "quantity"),
])
@pytest.mark.parametrize("defect", ["missing"])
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






