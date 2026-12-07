"""Dish creation with real client/menu and simulated terminal/network I/O."""

import json
from unittest.mock import Mock

import pytest
import requests

from safeserve_tui import app
from safeserve_tui.api import ApiClient, AuthenticationError
from tests.test_app import io, resource_response, response
from tests.test_create_order import assert_clean
from tests.test_read_resources import transport


def dish_data(**changes):
    return {"id": 62, "name": "Soup", "category": "APP", "price": 10,
            "available": True} | changes


def dish_posts(send):
    return [call.args[0] for call in send.call_args_list
            if call.args[0].method == "POST"
            and call.args[0].url.endswith("/restaurant/dishes/")]


@pytest.mark.parametrize("available", [False, True])
@pytest.mark.parametrize("price", [0, -1, 100000])
def test_client_posts_exact_json_once_with_token(transport, available, price):
    client, send = transport
    data = dish_data(price=price, available=available)
    send.return_value = resource_response(data, 201)
    client._session.cookies.set("sessionid", "private-cookie")
    assert client.create_dish("  Soup  ", " future ", price, available) == data
    send.assert_called_once()
    request = send.call_args.args[0]
    assert request.method == "POST"
    assert request.url == "https://backend.example/api/v1/restaurant/dishes/"
    assert request.headers["Authorization"] == "Token test-token"
    assert request.headers["Content-Type"] == "application/json"
    assert json.loads(request.body) == {
        "name": "  Soup  ", "category": " future ", "price": price,
        "available": available,
    }
    assert send.call_args.kwargs["allow_redirects"] is False
    assert send.call_args.kwargs["timeout"] == 10
    assert "Cookie" not in request.headers
    assert not client._session.cookies


def test_without_authentication_never_sends(monkeypatch):
    send = Mock()
    monkeypatch.setattr(requests.Session, "send", send)
    with pytest.raises(AuthenticationError):
        ApiClient("https://backend.example").create_dish("Soup", "APP", 0,
                                                      False)
    send.assert_not_called()


@pytest.mark.parametrize("available", [False, True])
def test_shell_creates_then_returns_and_can_reload_dishes(io, capsys,
                                                        available):
    from safeserve_tui.__main__ import main

    reader, _, send = io
    reader.side_effect = ["user", "8", "  soup  ", " app ", "0,00",
                          str(int(available)), "2", "1"]
    data = dish_data(name="Normalized Soup", category="FIR", price=12,
                     available=available)
    send.side_effect = [response(), resource_response(data, 201),
                        resource_response([data]), response()]
    assert main(["--server", "https://backend.example"]) == 0
    output = capsys.readouterr()
    for label in ("8) Create dish", "CREATE DISH", "manager",
                  "APP - Appetizer", "FIR - First Course",
                  "MAI - Main Course", "DES - Dessert", "DRI - Drink",
                  "0) Unavailable", "1) Available", "Dish created.",
                  "id:        62", "name:      Normalized Soup",
                  "category:  FIR", "price:     0,12 €",
                  f"available: {available}"):
        assert label in output.out
    assert "Leave any field empty to cancel" in output.out
    assert "2) Dishes" in output.out
    assert output.out.count("0) Logout") == 3
    assert len(dish_posts(send)) == 1
    assert json.loads(dish_posts(send)[0].body) == {
        "name": "  soup  ", "category": " app ", "price": 0,
        "available": available,
    }
    assert [call.args[0].method for call in send.call_args_list] == [
        "POST", "POST", "GET", "POST",
    ]
    assert output.err == ""
    assert_clean(send, output)


@pytest.mark.parametrize("answers, prompts", [
    ([""], ["Name: "]),
    (["Soup", ""], ["Name: ", "Category code: "]),
    (["Soup", "APP", ""],
     ["Name: ", "Category code: ",
      "Price (EUR, e.g. 12,50 or 12.50): "]),
    (["Soup", "APP", "0,00", ""],
     ["Name: ", "Category code: ",
      "Price (EUR, e.g. 12,50 or 12.50): ", "Availability: "]),
])
def test_empty_field_cancels_without_post(io, capsys, answers, prompts):
    reader, _, send = io
    reader.side_effect = ["user", "8", *answers, "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Dish creation cancelled." in output.out
    assert [call.args[0] for call in reader.call_args_list[2:-1]] == prompts
    assert not dish_posts(send) and send.call_count == 2
    assert output.out.count("0) Logout") == 2
    assert output.err == ""
    assert_clean(send, output)


@pytest.mark.parametrize("price, text", [(-1, "-0,01"),
                                         (100000, "1000,00")])
def test_syntax_and_availability_repeat_without_network(
    io, capsys, price, text,
):
    reader, _, send = io
    answers = iter(["user", "8", " ", " future ", "1.5", " ", text,
                    "false", "2", "-1", " 1 ", "01", "0", "1"])

    def read(prompt):
        if prompt in ("Price (EUR, e.g. 12,50 or 12.50): ", "Availability: "):
            assert send.call_count == 1 and not dish_posts(send)
        return next(answers)

    reader.side_effect = read
    send.side_effect = [response(), resource_response(
        dish_data(price=price, available=False), 201,
    ), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err.count("Enter EUR") == 2
    assert output.err.count("Invalid choice. Enter 0 or 1.") == 5
    assert [call.args[0] for call in reader.call_args_list].count(
        "Price (EUR, e.g. 12,50 or 12.50): ",
    ) == 3
    assert [call.args[0] for call in reader.call_args_list].count(
        "Availability: ",
    ) == 6
    assert json.loads(dish_posts(send)[0].body) == {
        "name": " ", "category": " future ", "price": price,
        "available": False,
    }
    assert "Dish created." in output.out
    assert len(dish_posts(send)) == 1 and send.call_count == 3
    assert_clean(send, output)


@pytest.mark.parametrize("status, message", [
    (400, "Request rejected"), (401, "Authentication required"),
    (403, "Access denied"), (404, "Request rejected"),
    (409, "Request rejected"), (500, "Outcome unconfirmed"),
    (503, "Outcome unconfirmed"),
])
def test_rejections_and_service_failures_keep_session_contract(
    io, capsys, status, message,
):
    reader, password, send = io
    reader.side_effect = ["user", "8", "Soup", "APP", "0,10", "1"] + (
        ["user", "1"] if status == 401 else ["1"]
    )
    send.side_effect = [response(), resource_response({
        "detail": "private-password private-token\x1b internal host",
    }, status)] + ([response(), response()] if status == 401
                  else [response()])
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert message in output.err
    assert "Dish created." not in output.out
    assert len(dish_posts(send)) == 1
    assert password.call_count == (2 if status == 401 else 1)
    assert ("Authorization" in send.call_args_list[2].args[0].headers) == (
        status != 401
    )
    assert ("Outcome unconfirmed" in output.err) == (status >= 500)
    if status >= 500:
        assert "2) Dishes before trying again" in output.err
        assert "4) Orders" not in output.err
    assert_clean(send, output)


@pytest.mark.parametrize("fields", [
    [], ["Soup"], ["Soup", "APP"], ["Soup", "APP", "0,00"],
])
@pytest.mark.parametrize("problem", [EOFError, KeyboardInterrupt])
def test_input_interruption_cleans_session_without_post(
    io, capsys, fields, problem,
):
    reader, _, send = io
    reader.side_effect = ["user", "8", *fields, problem("private-token")]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Session ended" in output.out
    assert "Outcome unconfirmed" not in output.err
    assert not dish_posts(send) and send.call_count == 2
    assert_clean(send, output)


@pytest.mark.parametrize("failure", [
    requests.Timeout, requests.ConnectionError, KeyboardInterrupt,
])
def test_failed_post_warns_without_retry_and_cleans(io, capsys, failure):
    reader, _, send = io
    reader.side_effect = ["user", "8", "Soup", "APP", "0,10", "1"] + (
        [] if failure is KeyboardInterrupt else ["2", "1"]
    )

    def transmit(request, **kwargs):
        assert "Cookie" not in request.headers
        if request.method == "POST" and request.url.endswith("/dishes/"):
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
    assert "Dish created." not in output.out
    assert len(dish_posts(send)) == 1
    assert ("Session ended" in output.out) == (failure is KeyboardInterrupt)
    assert ("No dishes available." in output.out) == (
        failure is not KeyboardInterrupt
    )
    assert send.call_args.args[0].url.endswith("/auth/logout/")
    assert_clean(send, output)


# Adversarial cases added after the initial end-to-end implementation passed.

@pytest.mark.parametrize("field, defect", [
    *((field, defect) for field in ("id", "price")
      for defect in ("missing", None, False, True, 2.0, "2", [], {})),
    *((field, defect) for field in ("name", "category")
      for defect in ("missing", None, False, 2, [], {})),
    *(("available", defect) for defect in
      ("missing", None, 0, 1, "false", [], {})),
])
def test_bad_confirmation_fields_never_confirm(io, capsys, field, defect):
    data = dish_data()
    if defect == "missing":
        del data[field]
    else:
        data[field] = defect
    reader, _, send = io
    reader.side_effect = ["user", "8", "Soup", "APP", "0,10", "1", "1"]
    send.side_effect = [response(), resource_response(data, 201), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Incompatible server response" in output.err
    assert "Outcome unconfirmed" in output.err
    assert "2) Dishes before trying again" in output.err
    assert "4) Orders" not in output.err
    assert "Dish created." not in output.out
    assert "id:" not in output.out and "name:" not in output.out
    assert len(dish_posts(send)) == 1 and send.call_count == 3
    assert_clean(send, output)


@pytest.mark.parametrize("data", [None, [], {}, "private-token", True, 62])
def test_incompatible_object_raises_specific_error(transport, data):
    from safeserve_tui.api import InvalidResponseError

    client, send = transport
    send.return_value = resource_response(data, 201)
    with pytest.raises(InvalidResponseError):
        client.create_dish("Soup", "APP", 10, True)
    send.assert_called_once()


@pytest.mark.parametrize("status", [200, 202, 204, 301, 307])
def test_unexpected_status_never_parses_or_confirms(io, capsys, status):
    reader, _, send = io
    reader.side_effect = ["user", "8", "Soup", "APP", "0,10", "1", "1"]
    reply = resource_response(dish_data(), status)
    reply.json = Mock(side_effect=AssertionError("Unexpected body parsing"))
    send.side_effect = [response(), reply, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "2) Dishes before trying again" in output.err
    assert "Dish created." not in output.out
    assert len(dish_posts(send)) == 1 and send.call_count == 3
    assert_clean(send, output)


def test_invalid_json_does_not_confirm(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "8", "Soup", "APP", "0,10", "1", "1"]
    reply = resource_response(None, 201)
    reply._content = b"private-token <html>private-password</html>"
    send.side_effect = [response(), reply, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "2) Dishes before trying again" in output.err
    assert "Dish created." not in output.out
    assert len(dish_posts(send)) == 1
    assert_clean(send, output)


def test_text_controls_are_escaped_and_extra_fields_omitted(io, capsys):
    controls = "".join(map(chr, [*range(32), *range(127, 160),
                                0x2028, 0x2029, 0x202e, 0x2066, 0xfeff]))
    reader, _, send = io
    reader.side_effect = ["user", "8", controls, controls, "0,00", "0", "1"]
    send.side_effect = [response(), resource_response(dish_data(
        name=controls, category=controls, price=0, available=False,
        extra="private-password private-token",
    ), 201), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    unwrapped = "".join(
        line[2:-2].rstrip() for line in output.out.splitlines()
        if line.startswith("| ")
    )
    escaped = "".join(ascii(char)[1:-1] for char in controls)
    assert unwrapped.count(escaped) == 2
    assert all(char.isprintable() or char == "\n" for char in output.out)
    payload = json.loads(dish_posts(send)[0].body)
    assert payload["name"] == payload["category"] == controls
    assert "Dish created." in output.out and output.err == ""
    assert_clean(send, output)


@pytest.mark.parametrize("failure", [400, 403, 404, 503, "bad response",
                                    requests.Timeout("private-token")])
def test_failure_then_explicit_attempt_uses_new_inputs(io, capsys, failure):
    reader, password, send = io
    reader.side_effect = ["user", "8", "Soup", "APP", "0,10", "1", "2",
                          "8", "Cake", "DES", "0,00", "0", "1"]
    failed = resource_response({
        "name": ["private-password", "private-token", "\x1b[31m", "Soup"],
        "detail": "private-token", "private-token": ["reflected token"],
    }, failure) if isinstance(failure, int) else failure
    if failure == "bad response":
        failed = resource_response(dish_data(price=True), 201)
    send.side_effect = [response(), failed, resource_response([]),
                        resource_response(dish_data(
                            id=91, name="Cake", category="DES", price=0,
                            available=False,
                        ), 201), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.out.count("Dish created.") == 1
    assert "id:        91" in output.out
    assert "name:      Cake" in output.out
    assert "available: False" in output.out
    assert [json.loads(request.body) for request in dish_posts(send)] == [
        {"name": "Soup", "category": "APP", "price": 10, "available": True},
        {"name": "Cake", "category": "DES", "price": 0, "available": False},
    ]
    assert [call.args[0].method for call in send.call_args_list] == [
        "POST", "POST", "GET", "POST", "POST",
    ]
    assert "No dishes available." in output.out
    assert password.call_count == 1 and output.err
    assert_clean(send, output)


def test_unconfirmed_warnings_keep_the_correct_resource(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "8", "Soup", "APP", "0,10", "1",
                          "5", "37", "4", "1"]
    send.side_effect = [response(), requests.Timeout("private-token"),
                        requests.Timeout("private-password"), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err.count("2) Dishes before trying again") == 1
    assert output.err.count("4) Orders before trying again") == 1
    assert output.err.count("Outcome unconfirmed") == 2
    assert "Dish created." not in output.out
    assert "Order opened." not in output.out
    assert len(dish_posts(send)) == 1 and send.call_count == 4
    assert_clean(send, output)


def test_logout_does_not_retain_dish_inputs(io, capsys):
    reader, password, send = io
    reader.side_effect = ["user", "8", "Soup", "APP", "0,10", "1", "0",
                          "user", "8", "", "1"]
    send.side_effect = [response(), resource_response(dish_data(), 201),
                        response(), response(), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert password.call_count == 2
    prompts = [call.args[0] for call in reader.call_args_list]
    assert prompts.count("Name: ") == 2
    assert len(dish_posts(send)) == 1
    assert "Dish creation cancelled." in output.out
    assert output.err == ""
    assert_clean(send, output)
