"""Quantity changes through real client/menu and simulated terminal/network."""

import json
from unittest.mock import Mock

import pytest
import requests

from safeserve_tui import app
from safeserve_tui.api import (
    ApiClient,
    AuthenticationError,
    InvalidResponseError,
)
from tests.test_add_order_item import item_data
from tests.test_app import io, resource_response, response
from tests.test_create_order import assert_clean
from tests.test_read_resources import transport


def patch_requests(send):
    return [call.args[0] for call in send.call_args_list
            if call.args[0].method == "PATCH"]


@pytest.mark.parametrize("quantity", [2, 0, -1, 999])
def test_client_sends_one_patch_with_absolute_quantity(transport, quantity):
    client, send = transport
    data = item_data(quantity=quantity)
    reply = resource_response(data, 200 if quantity else 204)
    if quantity == 0:
        reply.json = Mock(side_effect=AssertionError("No JSON for removal"))
    send.return_value = reply
    assert client.update_order_item_quantity(81, quantity) == (
        data if quantity else None
    )
    send.assert_called_once()
    request = send.call_args.args[0]
    assert request.method == "PATCH"
    assert request.url == (
        "https://backend.example/api/v1/restaurant/order-items/81/"
    )
    assert request.headers["Authorization"] == "Token test-token"
    assert request.headers["Content-Type"] == "application/json"
    assert json.loads(request.body) == {"quantity": quantity}
    assert send.call_args.kwargs["allow_redirects"] is False
    assert send.call_args.kwargs["timeout"] == 10
    assert "Cookie" not in request.headers
    assert not client._session.cookies


@pytest.mark.parametrize("quantity", [2, 0])
def test_without_authentication_never_sends(monkeypatch, quantity):
    send = Mock()
    monkeypatch.setattr(requests.Session, "send", send)
    with pytest.raises(AuthenticationError):
        ApiClient("https://backend.example").update_order_item_quantity(
            81, quantity,
        )
    send.assert_not_called()


@pytest.mark.parametrize("quantity", [2, 0])
def test_shell_updates_or_removes_then_returns_to_workspace(
    io, capsys, quantity,
):
    from safeserve_tui.__main__ import main

    reader, _, send = io
    reader.side_effect = ["user", "7", "81", str(quantity)] + (
        ["1"] if quantity == 0 else []
    ) + ["1"]
    send.side_effect = [response(), resource_response(
        item_data(quantity=quantity), 200 if quantity else 204,
    ), response()]
    assert main(["--server", "https://backend.example"]) == 0
    output = capsys.readouterr()
    assert "7) Update item quantity" in output.out
    assert "Item ID, visible in 4) Orders" in output.out
    assert "not Order ID or Dish ID" in output.out
    assert "absolute" in output.out and "0 removes" in output.out
    assert output.out.count("0) Logout") == 2
    assert len(patch_requests(send)) == 1 and send.call_count == 3
    assert json.loads(patch_requests(send)[0].body) == {"quantity": quantity}
    if quantity:
        for line in ("Quantity updated.", "Item ID: 81", "Order ID: 91",
                     "Dish ID: 62", "Dish name: Soup", "Quantity: 2"):
            assert line in output.out
        assert "Remove item" not in output.out
    else:
        assert "Item ID: 81" in output.out
        assert "0) Cancel" in output.out and "1) Remove item" in output.out
        assert "Item ID 81 removed." in output.out
        for label in ("Order ID:", "Dish ID:", "Dish name:", "Quantity:"):
            assert label not in output.out
        assert "Quantity updated." not in output.out
    assert output.err == ""
    assert_clean(send, output)


@pytest.mark.parametrize("answers, prompts", [
    ([""], ["Item ID: "]),
    (["81", ""], ["Item ID: ", "New quantity: "]),
    (["81", "0", "0"], ["Item ID: ", "New quantity: ", "Choice: "]),
])
def test_cancel_each_field_or_confirmation_without_patch(
    io, capsys, answers, prompts,
):
    reader, _, send = io
    reader.side_effect = ["user", "7", *answers, "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Quantity change cancelled." in output.out
    assert [call.args[0] for call in reader.call_args_list[2:-1]] == prompts
    assert not patch_requests(send) and send.call_count == 2
    assert output.out.count("0) Logout") == 2
    assert output.err == ""
    assert_clean(send, output)


@pytest.mark.parametrize("item_id, quantity", [(0, -1), (-4, 999)])
def test_syntax_repeats_same_field_and_forwards_ranges(
    io, capsys, item_id, quantity,
):
    reader, _, send = io
    reader.side_effect = ["user", "7", "x", str(item_id), "1.5", " ",
                          str(quantity), "1"]
    send.side_effect = [response(), resource_response(
        item_data(quantity=quantity) | {"id": item_id},
    ), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err.count("Enter an integer") == 3
    assert [call.args[0] for call in reader.call_args_list[2:-1]] == [
        "Item ID: ", "Item ID: ", "New quantity: ", "New quantity: ",
        "New quantity: ",
    ]
    assert len(patch_requests(send)) == 1 and send.call_count == 3
    assert patch_requests(send)[0].url.endswith(f"/order-items/{item_id}/")
    assert json.loads(patch_requests(send)[0].body) == {"quantity": quantity}
    assert "Quantity updated." in output.out
    assert_clean(send, output)


@pytest.mark.parametrize("quantity", [2, 0])
@pytest.mark.parametrize("status, message", [
    (400, "Request rejected"), (401, "Authentication required"),
    (403, "Access denied"), (404, "Request rejected"),
    (500, "Outcome unconfirmed"), (503, "Outcome unconfirmed"),
])
def test_errors_preserve_session_contract(io, capsys, quantity, status,
                                         message):
    reader, password, send = io
    reader.side_effect = ["user", "7", "81", str(quantity)] + (
        ["1"] if quantity == 0 else []
    ) + (["user", "1"] if status == 401 else ["1"])
    send.side_effect = [response(), resource_response({
        "detail": "private-password private-token\x1b internal host",
    }, status)] + ([response(), response()] if status == 401
                  else [response()])
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert message in output.err
    assert "Quantity updated." not in output.out
    assert "Item ID 81 removed." not in output.out
    assert len(patch_requests(send)) == 1
    assert password.call_count == (2 if status == 401 else 1)
    after_patch = send.call_args_list[2].args[0]
    assert ("Authorization" in after_patch.headers) == (status != 401)
    assert ("Outcome unconfirmed" in output.err) == (status >= 500)
    if status >= 500:
        assert "4) Orders before trying again" in output.err
    assert_clean(send, output)


@pytest.mark.parametrize("fields", [[], ["81"], ["81", "0"]])
@pytest.mark.parametrize("problem", [EOFError, KeyboardInterrupt])
def test_input_interruption_cleans_session_without_patch(
    io, capsys, fields, problem,
):
    reader, _, send = io
    reader.side_effect = ["user", "7", *fields, problem("private-token")]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Session ended" in output.out
    assert "Outcome unconfirmed" not in output.err
    assert not patch_requests(send) and send.call_count == 2
    assert_clean(send, output)


@pytest.mark.parametrize("quantity", [2, 0])
@pytest.mark.parametrize("failure", [
    requests.Timeout, requests.ConnectionError, KeyboardInterrupt,
])
def test_failed_patch_warns_without_retry_and_cleans(
    io, capsys, quantity, failure,
):
    reader, _, send = io
    reader.side_effect = ["user", "7", "81", str(quantity)] + (
        ["1"] if quantity == 0 else []
    ) + ([] if failure is KeyboardInterrupt else ["4", "1"])

    def transmit(request, **kwargs):
        assert "Cookie" not in request.headers
        if request.method == "PATCH":
            send.sessions[-1].cookies.set("sessionid", "private-cookie")
            raise failure("private-token private-password internal host")
        if request.url.endswith("/orders/"):
            return resource_response([])
        return response()

    send.side_effect = transmit
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "4) Orders before trying again" in output.err
    assert "Quantity updated." not in output.out
    assert "Item ID 81 removed." not in output.out
    assert len(patch_requests(send)) == 1
    assert ("Session ended" in output.out) == (failure is KeyboardInterrupt)
    assert ("No orders available." in output.out) == (
        failure is not KeyboardInterrupt
    )
    assert send.call_args.args[0].url.endswith("/auth/logout/")
    assert_clean(send, output)


# Adversarial cases added after the initial end-to-end implementation passed.

@pytest.mark.parametrize("field", ["id", "order", "dish", "quantity",
                                   "dish_name"])
@pytest.mark.parametrize("defect", ["missing", None, False, True, 2.0, [], {}])
def test_bad_confirmation_fields_never_confirm(io, capsys, field, defect):
    data = item_data(quantity=2)
    if defect == "missing":
        del data[field]
    else:
        data[field] = defect
    reader, _, send = io
    reader.side_effect = ["user", "7", "81", "2", "1"]
    send.side_effect = [response(), resource_response(data), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Incompatible server response" in output.err
    assert "Outcome unconfirmed" in output.err
    assert "4) Orders before trying again" in output.err
    assert "Quantity updated." not in output.out
    assert "Order ID:" not in output.out and "Dish name:" not in output.out
    assert len(patch_requests(send)) == 1 and send.call_count == 3
    assert_clean(send, output)


@pytest.mark.parametrize("data", [
    None, [], {}, "private-token", True, 81,
    item_data(quantity=2) | {"id": 82},
    item_data(quantity=3),
    item_data(quantity="2"),
    item_data(quantity=2) | {"id": "81"},
    item_data(quantity=2) | {"order": "91"},
    item_data(quantity=2) | {"dish": "62"},
])
def test_incompatible_or_mismatched_response_is_unconfirmed(io, capsys, data):
    reader, _, send = io
    reader.side_effect = ["user", "7", "81", "2", "1"]
    send.side_effect = [response(), resource_response(data), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "Quantity updated." not in output.out
    assert len(patch_requests(send)) == 1
    assert_clean(send, output)


@pytest.mark.parametrize("quantity, status", [
    (2, 201), (2, 202), (2, 204), (2, 301), (2, 307),
    (0, 200), (0, 201), (0, 202), (0, 302), (0, 308),
])
def test_unexpected_status_never_confirms(io, capsys, quantity, status):
    reader, _, send = io
    reader.side_effect = ["user", "7", "81", str(quantity)] + (
        ["1"] if quantity == 0 else []
    ) + ["1"]
    reply = resource_response(item_data(quantity=quantity), status)
    reply.json = Mock(side_effect=AssertionError("Unexpected body parsing"))
    send.side_effect = [response(), reply, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "4) Orders before trying again" in output.err
    assert "Quantity updated." not in output.out
    assert "Item ID 81 removed." not in output.out
    assert len(patch_requests(send)) == 1 and send.call_count == 3
    assert_clean(send, output)


def test_invalid_update_json_does_not_confirm(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "7", "81", "2", "1"]
    reply = resource_response(None)
    reply._content = b"private-token <html>private-password</html>"
    send.side_effect = [response(), reply, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "Quantity updated." not in output.out
    assert len(patch_requests(send)) == 1
    assert_clean(send, output)


def test_name_controls_are_escaped_and_extra_fields_omitted(io, capsys):
    controls = "".join(map(chr, [*range(32), *range(127, 160),
                                0x2028, 0x2029, 0x202e, 0x2066, 0xfeff]))
    reader, _, send = io
    reader.side_effect = ["user", "7", "81", "2", "1"]
    send.side_effect = [response(), resource_response(
        item_data(quantity=2) | {"dish_name": controls,
                                 "extra": "private-password private-token"},
    ), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    unwrapped = "".join(
        line[2:-2].rstrip() for line in output.out.splitlines()
        if line.startswith("| ")
    )
    assert "".join(ascii(char)[1:-1] for char in controls) in unwrapped
    assert all(char.isprintable() or char == "\n" for char in output.out)
    assert "Quantity updated." in output.out and output.err == ""
    assert_clean(send, output)


@pytest.mark.parametrize("decision", ["0", "1"])
def test_repeated_invalid_confirmation_has_no_network(io, capsys, decision):
    reader, _, send = io
    invalid = ["invalid", "", "-1", "2", "1.5"]
    answers = iter([
        *((answer, 0) for answer in
          ["user", "7", "81", "0", *invalid, decision]),
        ("1", int(decision == "1")),
    ])

    def read(prompt):
        answer, expected_patches = next(answers)
        if prompt == "Choice: ":
            assert len(patch_requests(send)) == expected_patches
            assert send.call_count == 1 + expected_patches
        return answer

    reader.side_effect = read
    send.side_effect = [response()] + (
        [resource_response(None, 204)] if decision == "1" else []
    ) + [response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err.count("Invalid choice. Enter 0 or 1.") == len(invalid)
    assert output.out.count("0) Cancel") == len(invalid) + 1
    assert output.out.count("Item ID: 81") == len(invalid) + 1
    assert len(patch_requests(send)) == int(decision == "1")
    assert ("Item ID 81 removed." in output.out) == (decision == "1")
    assert ("Quantity change cancelled." in output.out) == (decision == "0")
    assert_clean(send, output)


@pytest.mark.parametrize("failure", [400, 403, 404, 503, "bad response",
                                    requests.Timeout("private-token")])
@pytest.mark.parametrize("quantity", [2, 0])
def test_failure_then_explicit_attempt_uses_new_inputs(
    io, capsys, failure, quantity,
):
    reader, password, send = io
    reader.side_effect = ["user", "7", "81", str(quantity)] + (
        ["1"] if quantity == 0 else []
    ) + ["4", "7", "19", "3", "1"]
    failed = resource_response({
        "quantity": ["private-password", "private-token", "\x1b[31m"],
        "detail": "private-token", "private-token": ["reflected token"],
    }, failure) if isinstance(failure, int) else failure
    if failure == "bad response":
        failed = resource_response(item_data(quantity=quantity))
        if quantity:
            failed = resource_response(item_data(quantity=quantity + 1))
    send.side_effect = [response(), failed, resource_response([]),
                        resource_response(item_data(quantity=3) | {"id": 19}),
                        response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.out.count("Quantity updated.") == 1
    assert "Item ID: 19" in output.out and "Quantity: 3" in output.out
    assert "Item ID 81 removed." not in output.out
    patches = patch_requests(send)
    assert [json.loads(request.body) for request in patches] == [
        {"quantity": quantity}, {"quantity": 3},
    ]
    assert [request.url.rsplit("/", 2)[-2] for request in patches] == [
        "81", "19",
    ]
    assert [call.args[0].method for call in send.call_args_list] == [
        "POST", "PATCH", "GET", "PATCH", "POST",
    ]
    assert "No orders available." in output.out
    assert password.call_count == 1 and output.err
    assert_clean(send, output)


def test_unavailable_dish_does_not_block_quantity_change(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "2", "7", "81", "1", "7", "", "1"]
    send.side_effect = [response(), resource_response([
        {"id": 62, "name": "Soup", "category": "Starter", "price": 10,
         "available": False},
    ]), resource_response(item_data(quantity=1)), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "available: False" in output.out
    assert "Quantity updated." in output.out
    assert "Quantity change cancelled." in output.out
    assert [call.args[0].method for call in send.call_args_list] == [
        "POST", "GET", "PATCH", "POST",
    ]
    assert [call.args[0] for call in reader.call_args_list].count(
        "Item ID: ",
    ) == 2
    assert output.err == ""
    assert_clean(send, output)


@pytest.mark.parametrize("item_id, field, value", [
    (1, "id", True), (0, "id", False), (81, "quantity", True),
])
def test_booleans_cannot_match_expected_integers(
    transport, item_id, field, value,
):
    client, send = transport
    send.return_value = resource_response(
        item_data(quantity=1) | {"id": item_id, field: value},
    )
    with pytest.raises(InvalidResponseError):
        client.update_order_item_quantity(item_id, 1)
    send.assert_called_once()


@pytest.mark.parametrize("quantity", [2, 0])
def test_logout_does_not_retain_item_selection(io, capsys, quantity):
    reader, password, send = io
    reader.side_effect = ["user", "7", "81", str(quantity)] + (
        ["1"] if quantity == 0 else []
    ) + ["0", "user", "7", "", "1"]
    send.side_effect = [response(), resource_response(
        item_data(quantity=quantity), 200 if quantity else 204,
    ), response(), response(), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert password.call_count == 2
    assert [call.args[0] for call in reader.call_args_list].count(
        "Item ID: ",
    ) == 2
    assert len(patch_requests(send)) == 1
    assert "Quantity change cancelled." in output.out
    assert output.err == ""
    assert_clean(send, output)
