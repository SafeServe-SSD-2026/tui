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


def test_creation_return_has_no_further_post(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "5", "37", "4", "0", "1"]
    send.side_effect = [response(), resource_response({
        "id": 91, "table": 37, "seats": 4,
    }, 201), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Order ID: 91" in output.out
    assert "0) Return to menu" in output.out
    assert "1) Add dish to this order" in output.out
    assert len(order_requests(send)) == 1
    assert not item_requests(send)
    assert send.call_count == 3
    assert output.err == ""
    assert_clean(send, output)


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
    ("workspace", ["91", ""], ["Order ID: ", "Dish ID: "]),
    ("workspace", ["91", "62", ""],
     ["Order ID: ", "Dish ID: ", "Quantity: "]),
    ("created", [""], ["Dish ID: "]),
    ("created", ["62", ""], ["Dish ID: ", "Quantity: "]),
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


@pytest.mark.parametrize("order, dish, quantity", [(0, -1, 0), (-4, 0, 999)])
def test_syntax_repeats_same_field_and_delegates_ranges(
    io, capsys, order, dish, quantity,
):
    reader, _, send = io
    reader.side_effect = ["user", "6", "x", str(order), "1.5", str(dish),
                          " ", str(quantity), "0", "1"]
    send.side_effect = [response(), resource_response(
        item_data(order, dish, quantity), 201,
    ), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err.count("Enter an integer") == 3
    assert [call.args[0] for call in reader.call_args_list[2:-2]] == [
        "Order ID: ", "Order ID: ", "Dish ID: ", "Dish ID: ",
        "Quantity: ", "Quantity: ",
    ]
    assert len(item_requests(send)) == 1
    assert json.loads(item_requests(send)[0].body) == {
        "order": order, "dish": dish, "quantity": quantity,
    }
    assert "Dish added." in output.out
    assert_clean(send, output)


@pytest.mark.parametrize("status, message", [
    (400, "Request rejected"), (401, "Authentication required"),
    (403, "Access denied"), (404, "Request rejected"),
    (500, "Outcome unconfirmed"), (503, "Outcome unconfirmed"),
    (201, "Outcome unconfirmed"),
])
@pytest.mark.parametrize("entry", ["created", "workspace"])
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


@pytest.mark.parametrize("stage", ["order", "dish", "quantity", "submenu"])
@pytest.mark.parametrize("problem", [EOFError, KeyboardInterrupt])
def test_input_interruption_exits_and_cleans_without_extra_post(
    io, capsys, stage, problem,
):
    reader, _, send = io
    fields = {"order": [], "dish": ["91"], "quantity": ["91", "62"],
              "submenu": ["91", "62", "2"]}[stage]
    reader.side_effect = ["user", "6", *fields, problem("private-token")]
    send.side_effect = [response()] + (
        [resource_response(item_data(), 201)] if stage == "submenu" else []
    ) + [response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Session ended" in output.out
    assert len(item_requests(send)) == int(stage == "submenu")
    assert "Outcome unconfirmed" not in output.err
    assert_clean(send, output)


# Adversarial cases added after the initial end-to-end implementation passed.

@pytest.mark.parametrize("defect", [
    "missing", None, False, True, "91", 91.0, [], {},
])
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


@pytest.mark.parametrize("defect", ["missing", False, True])
def test_shell_invalid_creation_id_returns_to_orders(io, capsys, defect):
    data = {"id": defect, "table": 37, "seats": 4}
    if defect == "missing":
        del data["id"]
    reader, _, send = io
    reader.side_effect = ["user", "5", "37", "4", "4", "1"]
    send.side_effect = [response(), resource_response(data, 201),
                        resource_response([]), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "4) Orders before trying again" in output.err
    assert "Order opened." not in output.out
    assert "1) Add dish to this order" not in output.out
    assert "No orders available." in output.out
    assert not item_requests(send)
    assert [request.method for request in order_requests(send)] == [
        "POST", "GET",
    ]
    assert_clean(send, output)


@pytest.mark.parametrize("field", ["id", "order", "dish", "quantity"])
@pytest.mark.parametrize("defect", [
    "missing", None, False, True, "91", 91.0, [], {},
])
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


@pytest.mark.parametrize("data", [
    None, [], {}, "private-token", True, 91,
    item_data() | {"order": 92}, item_data() | {"dish": 63},
    item_data() | {"dish_name": None}, item_data() | {"dish_name": False},
    item_data() | {"dish_name": 3},
    {key: value for key, value in item_data().items() if key != "dish_name"},
])
def test_incompatible_item_never_confirms_or_retries(io, capsys, data):
    reader, _, send = io
    reader.side_effect = ["user", "6", "91", "62", "2", "1"]
    send.side_effect = [response(), resource_response(data, 201), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Dish addition: Incompatible server response" in output.err
    assert "Outcome unconfirmed" in output.err
    assert "4) Orders before trying again" in output.err
    assert "Dish added." not in output.out and "Item ID:" not in output.out
    assert len(item_requests(send)) == 1
    assert not order_requests(send)
    assert_clean(send, output)


@pytest.mark.parametrize("status", [200, 202, 204, 301, 302, 307])
def test_addition_requires_201_even_with_valid_fields(io, capsys, status):
    reader, _, send = io
    reader.side_effect = ["user", "6", "91", "62", "2", "1"]
    send.side_effect = [response(), resource_response(item_data(), status),
                        response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "Dish added." not in output.out
    assert len(item_requests(send)) == 1
    assert_clean(send, output)


def test_invalid_item_json_is_unconfirmed(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "6", "91", "62", "2", "1"]
    failed = resource_response(None, 201)
    failed._content = b"private-token <html>private-password</html>"
    send.side_effect = [response(), failed, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "Dish added." not in output.out
    assert len(item_requests(send)) == 1
    assert_clean(send, output)


def test_success_escapes_name_and_omits_extra_fields(io, capsys):
    controls = "".join(map(chr, [*range(32), *range(127, 160),
                                0x2028, 0x2029, 0x202e, 0x2066, 0xfeff]))
    data = item_data() | {"dish_name": controls,
                          "extra": "private-password private-token"}
    reader, _, send = io
    reader.side_effect = ["user", "6", "91", "62", "2", "0", "1"]
    send.side_effect = [response(), resource_response(data, 201), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    unwrapped = "".join(
        line[2:-2].rstrip() for line in output.out.splitlines()
        if line.startswith("| ")
    )
    assert "".join(ascii(char)[1:-1] for char in controls) in unwrapped
    assert all(char.isprintable() or char == "\n" for char in output.out)
    assert "Dish added." in output.out and output.err == ""
    assert_clean(send, output)


@pytest.mark.parametrize("failure", [
    requests.Timeout, requests.ConnectionError,
    requests.exceptions.ChunkedEncodingError, KeyboardInterrupt,
])
def test_interrupted_addition_warns_without_retry_and_cleans(
    io, capsys, failure,
):
    reader, _, send = io
    interrupted = failure is KeyboardInterrupt
    reader.side_effect = ["user", "5", "37", "4", "1", "62", "2"] + (
        [] if interrupted else ["4", "1"]
    )

    def transmit(request, **kwargs):
        assert "Cookie" not in request.headers
        if request.url.endswith("/order-items/"):
            send.sessions[-1].cookies.set("sessionid", "private-cookie")
            raise failure("private-token private-password internal host")
        if request.url.endswith("/orders/"):
            return resource_response(
                {"id": 91, "table": 37, "seats": 4}, 201,
            ) if request.method == "POST" else resource_response([])
        return response()

    send.side_effect = transmit
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Dish addition:" in output.err
    assert "Outcome unconfirmed" in output.err
    assert "4) Orders before trying again" in output.err
    assert output.out.count("Order opened.") == 1
    assert "Dish added." not in output.out
    assert len(item_requests(send)) == 1
    assert len(order_requests(send)) == (1 if interrupted else 2)
    if interrupted:
        assert "Session ended" in output.out
    else:
        assert "No orders available." in output.out
    assert send.call_args.args[0].url.endswith("/auth/logout/")
    assert_clean(send, output)


@pytest.mark.parametrize("failure", [400, 403, 404, 503, "timeout"])
def test_error_then_explicit_attempt_asks_for_order_again(
    io, capsys, failure,
):
    reader, password, send = io
    reader.side_effect = ["user", "6", "91", "62", "2",
                          "6", "103", "24", "3", "0", "1"]
    failed = requests.Timeout("private-token private-password") if (
        failure == "timeout"
    ) else resource_response({
        "quantity": ["private-token", "private-password", "\x1b[31m"],
    }, failure)
    send.side_effect = [response(), failed, resource_response(
        item_data(order=103, dish=24, quantity=9), 201,
    ), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.out.count("Dish added.") == 1
    assert "Order ID: 103" in output.out and "Quantity: 9" in output.out
    assert output.err
    assert [json.loads(request.body) for request in item_requests(send)] == [
        {"order": 91, "dish": 62, "quantity": 2},
        {"order": 103, "dish": 24, "quantity": 3},
    ]
    assert password.call_count == 1
    assert not order_requests(send)
    assert_clean(send, output)


@pytest.mark.parametrize("returned_id", [0, -7, 10347])
def test_transition_uses_returned_id_without_lookup(io, capsys, returned_id):
    reader, _, send = io
    reader.side_effect = ["user", "5", "37", "4", "1", "62", "2", "0", "1"]
    send.side_effect = [response(), resource_response({
        "id": returned_id, "table": 37, "seats": 4,
    }, 201), resource_response(item_data(order=returned_id), 201), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert f"Order ID: {returned_id}" in output.out
    assert len(order_requests(send)) == len(item_requests(send)) == 1
    assert json.loads(item_requests(send)[0].body)["order"] == returned_id
    assert all(call.args[0].method == "POST" for call in send.call_args_list)
    assert output.err == ""
    assert_clean(send, output)


@pytest.mark.parametrize("restart", ["logout", "run"])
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
