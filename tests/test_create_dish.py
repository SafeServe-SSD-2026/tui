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


@pytest.mark.parametrize("available", [False])
@pytest.mark.parametrize("price", [0])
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


@pytest.mark.parametrize("available", [False])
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


@pytest.mark.parametrize("answers, prompts", [([""], ["Name: "])])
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








@pytest.mark.parametrize("failure", [KeyboardInterrupt])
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
    ("id", "missing"),
    ("price", "missing"),
    ("name", "missing"),
    ("category", "missing"),
    ("available", "missing"),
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














