"""Order item flows with real client/menu and simulated terminal/network."""

import json
from unittest.mock import Mock

import pytest
import requests

from safeserve_tui import app
from safeserve_tui.api import ApiClient, AuthenticationError
from tests.test_app import io, resource_response, response
from tests.test_create_order import assert_clean, order_requests
from tests.test_read_resources import transport


def item_data(order=91, dish=62, quantity=7):
    return {"id": 81, "order": order, "dish": dish,
            "dish_name": "Soup", "quantity": quantity}


def item_requests(send):
    return [call.args[0] for call in send.call_args_list
            if call.args[0].url.endswith("/restaurant/order-items/")]


def test_add_item_posts_once_with_exact_payload_and_token(transport):
    client, send = transport
    data = item_data()
    send.return_value = resource_response(data, 201)
    assert client.add_order_item(91, 62, 2) == data
    send.assert_called_once()
    request = send.call_args.args[0]
    assert request.method == "POST"
    assert request.url == (
        "https://backend.example/api/v1/restaurant/order-items/"
    )
    assert request.headers["Authorization"] == "Token test-token"
    assert request.headers["Content-Type"] == "application/json"
    assert json.loads(request.body) == {
        "order": 91, "dish": 62, "quantity": 2,
    }
    assert send.call_args.kwargs["allow_redirects"] is False


def test_add_item_without_authentication_never_sends(monkeypatch):
    send = Mock()
    monkeypatch.setattr(requests.Session, "send", send)
    with pytest.raises(AuthenticationError):
        ApiClient("https://backend.example").add_order_item(91, 62, 2)
    send.assert_not_called()




@pytest.mark.parametrize("entry", ["created", "workspace"])
def test_both_entries_reuse_order_for_successive_additions(io, capsys, entry):
    reader, _, send = io
    created = entry == "created"
    reader.side_effect = ["user"] + (
        ["5", "37", "4", "invalid", "2", "1"] if created
        else ["6", "91"]
    ) + ["62", "2", "1", "62", "3", "0", "1"]
    send.side_effect = [response()] + (
        [resource_response({"id": 91, "table": 37, "seats": 4}, 201)]
        if created else []
    ) + [resource_response(item_data(quantity=7), 201),
         resource_response(item_data(quantity=10), 201), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "6) Add dish to order" in output.out
    assert output.out.count("Dish added.") == 2
    for line in ("Item ID: 81", "Order ID: 91", "Dish ID: 62",
                 "Dish name: Soup", "Quantity: 7", "Quantity: 10"):
        assert line in output.out
    assert [json.loads(request.body) for request in item_requests(send)] == [
        {"order": 91, "dish": 62, "quantity": 2},
        {"order": 91, "dish": 62, "quantity": 3},
    ]
    assert len(order_requests(send)) == int(created)
    assert all(call.args[0].method == "POST" for call in send.call_args_list)
    if created:
        assert output.err.count("Invalid choice") == 2
        assert "Enter 0 or 1" in output.err
    else:
        assert output.err == ""
    assert_clean(send, output)


@pytest.mark.parametrize("entry, answers, prompts", [
    ("workspace", [""], ["Order ID: "]),
    ("created", [""], ["Dish ID: "]),
])
def test_empty_fields_cancel_addition_without_deleting_order(
    io, capsys, entry, answers, prompts,
):
    reader, _, send = io
    created = entry == "created"
    prefix = ["user", "5", "37", "4", "1"] if created else ["user", "6"]
    reader.side_effect = [*prefix, *answers, "1"]
    send.side_effect = [response()] + (
        [resource_response({"id": 91, "table": 37, "seats": 4}, 201)]
        if created else []
    ) + [response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Dish addition cancelled" in output.out
    assert [call.args[0] for call in reader.call_args_list[
        len(prefix):-1
    ]] == prompts
    assert not item_requests(send)
    assert len(order_requests(send)) == int(created)
    assert all(call.args[0].method == "POST" for call in send.call_args_list)
    assert output.out.count("0) Logout") == 2
    assert_clean(send, output)




@pytest.mark.parametrize("status, message", [(403, "Access denied")])
@pytest.mark.parametrize("entry", ["created"])
def test_addition_errors_keep_creation_and_session_outcomes_distinct(
    io, capsys, status, message, entry,
):
    reader, password, send = io
    created = entry == "created"
    reader.side_effect = ["user"] + (
        ["5", "37", "4", "1"] if created else ["6", "91"]
    ) + ["62", "2"] + (["user", "1"] if status == 401 else ["1"])
    send.side_effect = [response()] + (
        [resource_response({"id": 91, "table": 37, "seats": 4}, 201)]
        if created else []
    ) + [resource_response({"detail": "private-token private-password"},
                          status)] + (
        [response(), response()] if status == 401 else [response()]
    )
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert message in output.err
    assert "Dish addition" in output.err
    assert "Dish added." not in output.out
    assert output.out.count("Order opened.") == int(created)
    assert len(order_requests(send)) == int(created)
    assert len(item_requests(send)) == 1
    assert password.call_count == (2 if status == 401 else 1)
    after_item = send.call_args_list[2 + int(created)].args[0]
    assert ("Authorization" in after_item.headers) == (status != 401)
    if status >= 500 or status == 201:
        assert "4) Orders before trying again" in output.err
    else:
        assert "Outcome unconfirmed" not in output.err
    assert_clean(send, output)




# Adversarial cases added after the initial end-to-end implementation passed.

@pytest.mark.parametrize("defect", [False])
def test_creation_requires_exact_id_before_transition(
    transport, defect,
):
    from safeserve_tui.api import InvalidResponseError

    data = {"id": defect, "table": 37, "seats": 4}
    if defect == "missing":
        del data["id"]
    client, direct_send = transport
    direct_send.return_value = resource_response(data, 201)
    with pytest.raises(InvalidResponseError):
        client.create_order(37, 4)
    direct_send.assert_called_once()




@pytest.mark.parametrize("field", ["id", "order", "dish", "quantity"])
@pytest.mark.parametrize("defect", [False])
def test_item_confirmation_requires_exact_integers(
    transport, field, defect,
):
    from safeserve_tui.api import InvalidResponseError

    data = item_data()
    if defect == "missing":
        del data[field]
    else:
        data[field] = defect
    client, send = transport
    send.return_value = resource_response(data, 201)
    with pytest.raises(InvalidResponseError):
        client.add_order_item(91, 62, 2)
    send.assert_called_once()
    assert client.authenticated
















@pytest.mark.parametrize("restart", ["logout"])
def test_second_session_cannot_reuse_previous_order(io, capsys, restart):
    reader, password, send = io
    first = ["user", "5", "37", "4", "1", "62", "2", "0"]
    second = ["user", "6", "", "1"]
    replies = [response(), resource_response({
        "id": 91, "table": 37, "seats": 4,
    }, 201), resource_response(item_data(), 201), response(),
        response(), response()]
    send.side_effect = replies
    if restart == "logout":
        reader.side_effect = [*first, "0", *second]
        assert app.run("https://backend.example") == 0
    else:
        reader.side_effect = [*first, "1"]
        assert app.run("https://backend.example") == 0
        reader.side_effect = second
        assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert password.call_count == 2
    assert len(item_requests(send)) == 1
    assert len(order_requests(send)) == 1
    assert reader.call_args_list[-2].args == ("Order ID: ",)
    assert output.out.count("Dish added.") == 1
    assert output.err == ""
    assert_clean(send, output)
