"""Partial dish updates with real client/menu and simulated I/O."""

import json
from itertools import combinations
from unittest.mock import Mock

import pytest
import requests

from safeserve_tui import app
from safeserve_tui.api import ApiClient, ApiError, AuthenticationError
from tests.test_app import io, resource_response, response
from tests.test_create_dish import dish_data
from tests.test_create_order import assert_clean
from tests.test_read_resources import transport


CHANGES = {"name": "  soup  ", "category": " app ", "price": 0,
           "available": False}
SUBSETS = [dict(items) for size in range(1, 5)
           for items in combinations(CHANGES.items(), size)]


def dish_patches(send):
    return [call.args[0] for call in send.call_args_list
            if call.args[0].method == "PATCH"]


@pytest.mark.parametrize("changes", SUBSETS)
def test_client_sends_only_supplied_fields_once(transport, changes):
    client, send = transport
    data = dish_data(name="Normalized Soup")
    send.return_value = resource_response(data)
    client._session.cookies.set("sessionid", "private-cookie")
    assert client.update_dish(62, **changes) == data
    send.assert_called_once()
    request = send.call_args.args[0]
    assert request.method == "PATCH"
    assert request.url == (
        "https://backend.example/api/v1/restaurant/dishes/62/"
    )
    assert request.headers["Authorization"] == "Token test-token"
    assert request.headers["Content-Type"] == "application/json"
    payload = json.loads(request.body)
    assert payload == changes
    assert {key: type(value) for key, value in payload.items()} == {
        key: type(value) for key, value in changes.items()
    }
    assert send.call_args.kwargs["timeout"] == 10
    assert send.call_args.kwargs["allow_redirects"] is False
    assert "Cookie" not in request.headers
    assert not client._session.cookies


def test_none_omits_fields_but_false_and_zero_are_sent(transport):
    client, send = transport
    send.return_value = resource_response(dish_data())
    client.update_dish(62, name=None, category=None, price=0, available=False)
    assert json.loads(dish_patches(send)[0].body) == {
        "price": 0, "available": False,
    }
    send.assert_called_once()


def test_no_authentication_prevents_network(monkeypatch):
    send = Mock()
    monkeypatch.setattr(requests.Session, "send", send)
    with pytest.raises(AuthenticationError):
        ApiClient("https://backend.example").update_dish(62, available=False)
    send.assert_not_called()


@pytest.mark.parametrize("changes", [{}, dict.fromkeys(CHANGES)])
def test_empty_update_never_sends_patch(transport, changes):
    client, send = transport
    with pytest.raises(ApiError, match="No changes requested"):
        client.update_dish(62, **changes)
    send.assert_not_called()


@pytest.mark.parametrize("values, changes", [
    (["  soup  ", "", "", ""], {"name": "  soup  "}),
    (["", " future ", "", ""], {"category": " future "}),
    (["", "", "0,00", ""], {"price": 0}),
    (["", "", "-0,01", ""], {"price": -1}),
    (["", "", "1000,00", ""], {"price": 100000}),
    (["", "", "", "0"], {"available": False}),
    (["", "", "", "1"], {"available": True}),
    (["  soup  ", " app ", "0,00", "0"], CHANGES),
])
def test_shell_proposes_then_applies_partial_update(io, capsys, values,
                                                  changes):
    from safeserve_tui.__main__ import main

    reader, _, send = io
    reader.side_effect = ["user", "9", "62", *values, "1", "2", "1"]
    data = dish_data(name="Normalized Soup", category="FIR", price=12,
                     available=False)
    send.side_effect = [response(), resource_response(data),
                        resource_response([data]), response()]
    assert main(["--server", "https://backend.example"]) == 0
    output = capsys.readouterr()
    for label in ("9) Update dish", "UPDATE DISH", "manager",
                  "APP - Appetizer", "FIR - First Course",
                  "MAI - Main Course", "DES - Dessert", "DRI - Drink",
                  "0) Cancel", "1) Apply changes", "Dish updated.",
                  "id:        62", "name:      Normalized Soup",
                  "category:  FIR", "price:     0,12 €", "available: False"):
        assert label in output.out
    assert "leave unchanged" in output.out.lower()
    assert "empty string" in output.out.lower()
    proposal = output.out.split("PROPOSED CHANGES")[1].split(
        "1) Apply changes",
    )[0]
    assert "Dish ID: 62" in proposal
    for field in CHANGES:
        assert (f"{field}:" in proposal) == (field in changes)
    assert json.loads(dish_patches(send)[0].body) == changes
    assert [call.args[0].method for call in send.call_args_list] == [
        "POST", "PATCH", "GET", "POST",
    ]
    assert output.out.count("0) Logout") == 3
    assert output.err == ""
    assert_clean(send, output)


@pytest.mark.parametrize("fields, message", [
    ([""], "Dish update cancelled."),
    (["62", "", "", "", ""], "No changes requested."),
    (["62", "Soup", "", "", "", "0"], "Dish update cancelled."),
])
def test_cancel_or_no_changes_never_patch(io, capsys, fields, message):
    reader, _, send = io
    reader.side_effect = ["user", "9", *fields, "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert message in output.out
    assert "Dish updated." not in output.out
    assert not dish_patches(send) and send.call_count == 2
    assert output.out.count("0) Logout") == 2
    assert output.err == ""
    assert_clean(send, output)


def test_invalid_inputs_repeat_only_the_field_without_network(io, capsys):
    reader, _, send = io
    answers = iter(["user", "9", "bad", "-7", " ", " future ",
                    "1.5", " ", "-0,01", "false", "2", " 1 ", "01", "0",
                    "bad", "2", "-1", "1", "1"])

    def read(prompt):
        if prompt != "Username: " and send.call_count < 2:
            assert send.call_count == 1 and not dish_patches(send)
        return next(answers)

    reader.side_effect = read
    send.side_effect = [response(), resource_response(dish_data(id=-7)),
                        response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err.count("Enter an integer") == 1
    assert output.err.count("Enter EUR") == 2
    assert "leave unchanged" in output.err
    assert output.err.count("Invalid choice. Enter 0 or 1.") == 7
    prompts = [call.args[0] for call in reader.call_args_list]
    assert prompts.count("Dish ID: ") == 2
    assert prompts.count("Name: ") == prompts.count("Category code: ") == 1
    assert prompts.count("Price (EUR, e.g. 12,50 or 12.50): ") == 3
    assert prompts.count("Availability: ") == 5
    assert output.out.count("PROPOSED CHANGES") == 4
    assert json.loads(dish_patches(send)[0].body) == {
        "name": " ", "category": " future ", "price": -1,
        "available": False,
    }
    assert len(dish_patches(send)) == 1 and send.call_count == 3
    assert "Dish updated." in output.out
    assert_clean(send, output)


@pytest.mark.parametrize("status, message", [
    (400, "Request rejected"), (401, "Authentication required"),
    (403, "Access denied"), (404, "Request rejected"),
    (409, "Request rejected"), (500, "Outcome unconfirmed"),
    (503, "Outcome unconfirmed"),
])
def test_rejections_never_confirm_and_preserve_session_contract(
    io, capsys, status, message,
):
    reader, password, send = io
    reader.side_effect = ["user", "9", "62", "Soup", "", "", "", "1"] + (
        ["user", "1"] if status == 401 else ["1"]
    )
    send.side_effect = [response(), resource_response({
        "detail": "private-password private-token\x1b internal host",
    }, status)] + ([response(), response()] if status == 401
                  else [response()])
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert message in output.err
    assert "Dish updated." not in output.out
    assert len(dish_patches(send)) == 1
    assert password.call_count == (2 if status == 401 else 1)
    assert ("Authorization" in send.call_args_list[2].args[0].headers) == (
        status != 401
    )
    assert ("Outcome unconfirmed" in output.err) == (status >= 500)
    if status >= 500:
        assert "2) Dishes before trying again" in output.err
    assert_clean(send, output)


@pytest.mark.parametrize("fields", [
    [], ["62"], ["62", "Soup"], ["62", "Soup", "APP"],
    ["62", "Soup", "APP", "0,00"], ["62", "Soup", "APP", "0,00", "0"],
])
@pytest.mark.parametrize("problem", [EOFError, KeyboardInterrupt])
def test_input_interruption_exits_and_cleans_without_patch(
    io, capsys, fields, problem,
):
    reader, _, send = io
    reader.side_effect = ["user", "9", *fields, problem("private-token")]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Session ended" in output.out
    assert "Outcome unconfirmed" not in output.err
    assert not dish_patches(send) and send.call_count == 2
    assert_clean(send, output)


# Adversarial cases added after the initial end-to-end implementation passed.

@pytest.mark.parametrize("field, defect", [
    *((field, defect) for field in ("id", "price")
      for defect in ("missing", None, False, True, 2.0, "2", [], {})),
    *((field, defect) for field in ("name", "category")
      for defect in ("missing", None, False, 2, [], {})),
    *(("available", defect) for defect in
      ("missing", None, 0, 1, "false", [], {})),
    ("id", 63),
])
def test_bad_confirmation_fields_never_confirm(io, capsys, field, defect):
    data = dish_data()
    if defect == "missing":
        del data[field]
    else:
        data[field] = defect
    reader, _, send = io
    reader.side_effect = ["user", "9", "62", "", "", "", "0", "1", "1"]
    send.side_effect = [response(), resource_response(data), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Incompatible server response" in output.err
    assert "Outcome unconfirmed" in output.err
    assert "2) Dishes before trying again" in output.err
    assert "4) Orders" not in output.err
    assert "Dish updated." not in output.out
    assert "DISH UPDATED" not in output.out
    assert len(dish_patches(send)) == 1 and send.call_count == 3
    assert_clean(send, output)


@pytest.mark.parametrize("data", [
    None, [], {}, "private-token", True, 62,
    dish_data(id=True), dish_data(id=63), dish_data(price=False),
    dish_data(available=0), dish_data(name=None), dish_data(category=None),
])
def test_invalid_response_raises_specific_error(transport, data):
    from safeserve_tui.api import InvalidResponseError

    client, send = transport
    send.return_value = resource_response(data)
    with pytest.raises(InvalidResponseError):
        client.update_dish(62, available=False)
    send.assert_called_once()


@pytest.mark.parametrize("status", [201, 202, 204, 301, 307])
def test_unexpected_status_never_parses_or_confirms(io, capsys, status):
    reader, _, send = io
    reader.side_effect = ["user", "9", "62", "", "", "", "0", "1", "1"]
    reply = resource_response(dish_data(), status)
    reply.json = Mock(side_effect=AssertionError("Unexpected body parsing"))
    send.side_effect = [response(), reply, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "2) Dishes before trying again" in output.err
    assert "Dish updated." not in output.out
    assert len(dish_patches(send)) == 1 and send.call_count == 3
    assert_clean(send, output)


def test_invalid_json_does_not_confirm(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "9", "62", "", "", "", "0", "1", "1"]
    reply = resource_response(None)
    reply._content = b"private-token <html>private-password</html>"
    send.side_effect = [response(), reply, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "2) Dishes before trying again" in output.err
    assert "Dish updated." not in output.out
    assert len(dish_patches(send)) == 1
    assert_clean(send, output)


@pytest.mark.parametrize("failure", [
    requests.Timeout, requests.ConnectionError, requests.RequestException,
    KeyboardInterrupt,
])
def test_failed_patch_warns_without_retry_and_cleans(io, capsys, failure):
    reader, _, send = io
    reader.side_effect = ["user", "9", "62", "", "", "", "0", "1"] + (
        [] if failure is KeyboardInterrupt else ["2", "1"]
    )

    def transmit(request, **kwargs):
        assert "Cookie" not in request.headers
        if request.method == "PATCH":
            send.sessions[-1].cookies.set("sessionid", "private-cookie")
            raise failure("private-token private-password internal host")
        if request.method == "GET":
            return resource_response([])
        return response()

    send.side_effect = transmit
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "2) Dishes before trying again" in output.err
    assert "4) Orders" not in output.err
    assert "Dish updated." not in output.out
    assert len(dish_patches(send)) == 1
    assert ("Session ended" in output.out) == (failure is KeyboardInterrupt)
    assert ("No dishes available." in output.out) == (
        failure is not KeyboardInterrupt
    )
    assert send.call_args.args[0].url.endswith("/auth/logout/")
    assert_clean(send, output)


@pytest.mark.parametrize("columns", [1, 5, 6, 20, 80])
def test_controls_are_escaped_in_proposal_and_result(
    io, capsys, monkeypatch, columns,
):
    from os import terminal_size

    monkeypatch.setattr("safeserve_tui.terminal.get_terminal_size",
                        lambda fallback: terminal_size((columns, 24)))
    controls = "".join(map(chr, [*range(32), *range(127, 160),
                                0x2028, 0x2029, 0x202e, 0x2066, 0xfeff]))
    reader, _, send = io
    reader.side_effect = ["user", "9", "62", controls, controls,
                          "0,00", "0", "1", "1"]
    send.side_effect = [response(), resource_response(dish_data(
        name=controls, category=controls, price=0, available=False,
        extra="private-password private-token",
    )), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    unwrapped = "".join(
        line[2:-2].rstrip() if columns >= 6 else line
        for line in output.out.splitlines()
    )
    escaped = "".join(ascii(char)[1:-1] for char in controls)
    assert unwrapped.count(escaped) == 4
    assert all(char.isprintable() or char == "\n" for char in output.out)
    payload = json.loads(dish_patches(send)[0].body)
    assert payload["name"] == payload["category"] == controls
    assert len(dish_patches(send)) == 1 and output.err == ""
    assert_clean(send, output)


def test_detail_rejection_then_explicit_availability_only(io, capsys):
    reader, password, send = io
    reader.side_effect = ["user", "9", "62", "Soup", "APP", "0,10", "0", "1",
                          "9", "62", "", "", "", "0", "1", "1"]
    send.side_effect = [response(), resource_response({
        "detail": "Cannot modify dish details while in an active order.",
        "name": ["private-password private-token", "\x1b[31m", "Soup"],
        "private-token": ["reflected token"],
    }, 400), resource_response(dish_data(available=False)), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.out.count("Dish updated.") == 1
    assert "Request rejected" in output.err
    assert "Outcome unconfirmed" not in output.err
    assert [json.loads(request.body) for request in dish_patches(send)] == [
        {"name": "Soup", "category": "APP", "price": 10, "available": False},
        {"available": False},
    ]
    assert [call.args[0].method for call in send.call_args_list] == [
        "POST", "PATCH", "PATCH", "POST",
    ]
    assert reader.call_args_list.count((("Dish ID: ",), {})) == 2
    assert password.call_count == 1
    assert_clean(send, output)


def test_invalid_confirmation_then_cancel_never_sends(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "9", "62", "", "", "", "0",
                          "bad", "2", "0", "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err.count("Invalid choice") == 2
    assert "Dish update cancelled." in output.out
    assert not dish_patches(send) and send.call_count == 2
    assert_clean(send, output)


def test_logout_does_not_retain_update_inputs(io, capsys):
    reader, password, send = io
    reader.side_effect = ["user", "9", "62", "Soup", "", "", "", "1", "0",
                          "user", "9", "62", "", "", "", "", "1"]
    send.side_effect = [response(), resource_response(dish_data()),
                        response(), response(), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert password.call_count == 2
    prompts = [call.args[0] for call in reader.call_args_list]
    assert prompts.count("Dish ID: ") == prompts.count("Name: ") == 2
    assert len(dish_patches(send)) == 1
    assert "No changes requested." in output.out
    assert output.err == ""
    assert_clean(send, output)
