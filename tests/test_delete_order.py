"""Order deletion through the real client/menu with simulated I/O."""

from unittest.mock import Mock

import pytest
import requests

from safeserve_tui import app
from safeserve_tui.api import ApiClient, AuthenticationError
from tests.test_app import io, resource_response, response
from tests.test_create_order import assert_clean as session_clean
from tests.test_read_resources import transport


def assert_clean(send, output):
    session_clean(send, output)
    for call in send.call_args_list:
        request = call.args[0]
        if request.method == "DELETE":
            assert "/restaurant/orders/" in request.url
            assert request.body is None
        assert "/restaurant/tables/" not in request.url
        assert "/restaurant/order-items/" not in request.url


def order_deletes(send):
    return [call.args[0] for call in send.call_args_list
            if call.args[0].method == "DELETE"]


def no_content():
    reply = response(204)
    reply._content = b""
    reply.json = Mock(side_effect=AssertionError("Unexpected body parsing"))
    return reply


@pytest.mark.parametrize("order_id", [91, 0, -7, 100000000000000000000])
def test_client_deletes_once_without_payload_or_json(transport, order_id):
    client, send = transport
    reply = no_content()

    def transmit(request, **kwargs):
        assert "Cookie" not in request.headers
        client._session.cookies.set("sessionid", "private-cookie")
        return reply

    client._session.cookies.set("sessionid", "private-cookie")
    send.side_effect = transmit
    assert client.delete_order(order_id) is None
    send.assert_called_once()
    request = send.call_args.args[0]
    assert request.method == "DELETE"
    assert request.url == (
        f"https://backend.example/api/v1/restaurant/orders/{order_id}/"
    )
    assert request.headers["Authorization"] == "Token test-token"
    assert request.body is None
    assert "Content-Type" not in request.headers
    assert send.call_args.kwargs["timeout"] == 10
    assert send.call_args.kwargs["allow_redirects"] is False
    assert client.authenticated and not client._session.cookies
    reply.json.assert_not_called()


def test_missing_authentication_never_contacts_network(monkeypatch):
    send = Mock()
    monkeypatch.setattr(requests.Session, "send", send)
    with pytest.raises(AuthenticationError):
        ApiClient("https://backend.example").delete_order(91)
    send.assert_not_called()


@pytest.mark.parametrize("order_id", ["91", "0", "-7", "100000000000000"])
def test_shell_confirms_requested_id_then_reloads_orders(io, capsys, order_id):
    from safeserve_tui.__main__ import main

    reader, _, send = io
    reader.side_effect = ["user", "14", order_id, "1", "4", "1"]
    reply = no_content()
    send.side_effect = [response(), reply, resource_response([]), response()]
    assert main(["--server", "https://backend.example"]) == 0
    output = capsys.readouterr()
    for label in ("14) Delete order", "DELETE ORDER", "manager",
                  "0) Cancel", "1) Delete order",
                  "not Item ID, Table ID or table number",
                  f"Order ID: {order_id}", f"Order ID {order_id} deleted.",
                  "No orders available."):
        assert label in output.out
    assert [call.args[0].method for call in send.call_args_list] == [
        "POST", "DELETE", "GET", "POST",
    ]
    assert order_deletes(send)[0].url.endswith(f"/orders/{order_id}/")
    assert send.call_args_list[2].args[0].url.endswith("/orders/")
    assert output.out.count("0) Logout") == 3
    assert output.err == ""
    reply.json.assert_not_called()
    assert_clean(send, output)


@pytest.mark.parametrize("fields", [[""], ["91", "0"]])
def test_cancellation_returns_to_workspace_without_delete(io, capsys, fields):
    reader, _, send = io
    reader.side_effect = ["user", "14", *fields, "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Order deletion cancelled." in output.out
    assert "ORDER DELETED" not in output.out
    assert not order_deletes(send) and send.call_count == 2
    assert output.out.count("0) Logout") == 2
    assert "Outcome unconfirmed" not in output.err
    assert_clean(send, output)


def test_invalid_syntax_and_confirmation_repeat_without_network(io, capsys):
    reader, _, send = io
    answers = iter(["user", "14", "bad", "1.5", " ", "-7",
                    "bad", "4", "-1", "1", "1"])

    def read(prompt):
        if prompt != "Username: " and send.call_count < 2:
            assert send.call_count == 1 and not order_deletes(send)
        return next(answers)

    reader.side_effect = read
    send.side_effect = [response(), no_content(), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err.count("Enter an integer") == 3
    assert output.err.count("Invalid choice. Enter 0 or 1.") == 3
    assert output.out.count("CONFIRM ORDER DELETION") == 4
    assert "Order ID -7 deleted." in output.out
    assert len(order_deletes(send)) == 1 and send.call_count == 3
    assert_clean(send, output)


@pytest.mark.parametrize("status, message", [
    (400, "Request rejected"), (401, "Authentication required"),
    (403, "Access denied"), (404, "Request rejected"),
    (409, "Request rejected"), (500, "Outcome unconfirmed"),
    (503, "Outcome unconfirmed"),
])
def test_refusals_never_confirm_and_preserve_session_contract(
    io, capsys, status, message,
):
    reader, password, send = io
    reader.side_effect = ["user", "14", "91", "1"] + (
        ["user", "1"] if status == 401 else ["1"]
    )
    send.side_effect = [response(), resource_response({
        "detail": "Request rejected",
    }, status)] + ([response(), response()] if status == 401
                  else [response()])
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert message in output.err
    assert "ORDER DELETED" not in output.out
    assert "Order ID 91 deleted." not in output.out
    assert len(order_deletes(send)) == 1
    assert password.call_count == (2 if status == 401 else 1)
    assert ("Authorization" in send.call_args_list[2].args[0].headers) == (
        status != 401
    )
    assert ("Outcome unconfirmed" in output.err) == (status >= 500)
    if status >= 500:
        assert "4) Orders before trying again" in output.err
    assert_clean(send, output)


@pytest.mark.parametrize("status", [201, 206, 301, 302, 307, 308])
def test_unexpected_status_never_parses_or_confirms(io, capsys, status):
    reader, _, send = io
    reader.side_effect = ["user", "14", "91", "1", "1"]
    reply = response(status)
    reply.headers["Location"] = "https://other.example/"
    reply.json = Mock(side_effect=AssertionError("Unexpected body parsing"))
    send.side_effect = [response(), reply, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "4) Orders before trying again" in output.err
    assert "ORDER DELETED" not in output.out
    assert len(order_deletes(send)) == 1 and send.call_count == 3
    reply.json.assert_not_called()
    assert send.call_args_list[1].kwargs["allow_redirects"] is False
    assert_clean(send, output)


@pytest.mark.parametrize("fields", [[], ["91"]])
@pytest.mark.parametrize("problem", [EOFError, KeyboardInterrupt])
def test_interrupted_input_cleans_without_delete_or_uncertainty(
    io, capsys, fields, problem,
):
    reader, _, send = io
    reader.side_effect = ["user", "14", *fields, problem("private-token")]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Session ended" in output.out
    assert "Outcome unconfirmed" not in output.err
    assert not order_deletes(send) and send.call_count == 2
    assert_clean(send, output)


@pytest.mark.parametrize("failure", [
    requests.Timeout, requests.ConnectionError, requests.RequestException,
    KeyboardInterrupt,
])
def test_failed_delete_warns_without_retry_and_cleans(io, capsys, failure):
    reader, _, send = io
    reader.side_effect = ["user", "14", "91", "1"] + (
        [] if failure is KeyboardInterrupt else ["4", "1"]
    )

    def transmit(request, **kwargs):
        assert "Cookie" not in request.headers
        if request.method == "DELETE":
            send.sessions[-1].cookies.set("sessionid", "private-cookie")
            raise failure("private-token private-password internal host")
        if request.method == "GET":
            return resource_response([])
        return response()

    send.side_effect = transmit
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "4) Orders before trying again" in output.err
    assert "ORDER DELETED" not in output.out
    assert len(order_deletes(send)) == 1
    assert ("Session ended" in output.out) == (failure is KeyboardInterrupt)
    assert ("No orders available." in output.out) == (
        failure is not KeyboardInterrupt
    )
    assert send.call_args.args[0].url.endswith("/auth/logout/")
    assert_clean(send, output)


# Adversarial cases added after the initial end-to-end implementation passed.

@pytest.mark.parametrize("status", [200, 202])
def test_other_success_statuses_leave_deletion_unconfirmed(io, capsys, status):
    reader, _, send = io
    reader.side_effect = ["user", "14", "91", "1", "1"]
    reply = resource_response({"detail": "already deleted"}, status)
    reply.json = Mock(side_effect=AssertionError("Unexpected body parsing"))
    send.side_effect = [response(), reply, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "4) Orders before trying again" in output.err
    assert "ORDER DELETED" not in output.out
    assert "already deleted" not in output.out + output.err
    assert len(order_deletes(send)) == 1 and send.call_count == 3
    reply.json.assert_not_called()
    assert_clean(send, output)


def test_not_found_with_already_deleted_text_is_still_refusal(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "14", "91", "1", "1"]
    reply = resource_response({"detail": "already deleted"}, 404)
    reply.json = Mock(side_effect=AssertionError("Unexpected body parsing"))
    send.side_effect = [response(), reply, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Request rejected" in output.err
    assert "Outcome unconfirmed" not in output.err
    assert "already deleted" not in output.out + output.err
    assert "ORDER DELETED" not in output.out
    assert len(order_deletes(send)) == 1 and send.call_count == 3
    reply.json.assert_not_called()
    assert_clean(send, output)


@pytest.mark.parametrize("confirmation", ["0", "1"])
def test_repeated_invalid_confirmations_never_send_until_explicit_choice(
    io, capsys, confirmation,
):
    reader, _, send = io
    invalid = ["", " ", " 1 ", "01", "true", "-1", "4",
               "private-token\x1b[31m"] * 3
    answers = iter(["user", "14", "91", *invalid, confirmation, "1"])

    def read(prompt):
        if prompt != "Username: " and send.call_count == 1:
            assert not order_deletes(send)
        return next(answers)

    reader.side_effect = read
    send.side_effect = ([response(), no_content(), response()]
                        if confirmation == "1" else [response(), response()])
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err.count("Invalid choice. Enter 0 or 1.") == len(invalid)
    assert output.out.count("CONFIRM ORDER DELETION") == len(invalid) + 1
    assert ("Order ID 91 deleted." in output.out) == (confirmation == "1")
    assert len(order_deletes(send)) == int(confirmation)
    prompts = [call.args[0] for call in reader.call_args_list]
    assert prompts.count("Order ID: ") == 1
    assert_clean(send, output)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 500])
def test_hostile_error_bodies_never_reach_terminal(io, capsys, status):
    controls = "".join(map(chr, [*range(32), *range(127, 160),
                                0x2028, 0x202e, 0x2066, 0xfeff]))
    reader, _, send = io
    reader.side_effect = ["user", "14", "91", "1"] + (
        ["user", "1"] if status == 401 else ["1"]
    )
    send.side_effect = [response(), resource_response({
        "detail": "private-password private-token internal host" + controls,
        "private-token": ["reflected token", controls],
        "order": ["private-password", "private-token", "internal host"],
    }, status)] + ([response(), response()] if status == 401
                  else [response()])
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "ORDER DELETED" not in output.out
    assert all(char.isprintable() or char == "\n"
               for char in output.out + output.err)
    assert len(order_deletes(send)) == 1
    assert_clean(send, output)


def test_timeout_after_send_requires_read_before_explicit_retry(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "14", "91", "1", "4", "1"]
    transmitted = []

    def transmit(request, **kwargs):
        transmitted.append(request.method)
        if request.method == "DELETE":
            assert transmitted == ["POST", "DELETE"]
            raise requests.Timeout("private-token private-password")
        if request.method == "GET":
            return resource_response([])
        return response()

    send.side_effect = transmit
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "4) Orders before trying again" in output.err
    assert "No orders available." in output.out
    assert "ORDER DELETED" not in output.out
    assert transmitted == ["POST", "DELETE", "GET", "POST"]
    assert_clean(send, output)


@pytest.mark.parametrize("status", [400, 403, 404])
def test_refusal_then_explicit_attempt_on_different_id(io, capsys, status):
    reader, password, send = io
    reader.side_effect = ["user", "14", "91", "1", "14", "99", "1", "1"]
    send.side_effect = [response(), resource_response({
        "detail": "Request rejected",
    }, status), no_content(), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Order ID 91 deleted." not in output.out
    assert output.out.count("Order ID 99 deleted.") == 1
    assert "Outcome unconfirmed" not in output.err
    assert [request.url.rsplit("/", 2)[-2]
            for request in order_deletes(send)] == ["91", "99"]
    assert all(request.body is None for request in order_deletes(send))
    assert [call.args[0].method for call in send.call_args_list] == [
        "POST", "DELETE", "DELETE", "POST",
    ]
    assert password.call_count == 1
    assert_clean(send, output)


def test_request_options_omit_json_entirely(transport, monkeypatch):
    client, send = transport
    send.return_value = no_content()
    request = Mock(wraps=client._session.request)
    monkeypatch.setattr(client._session, "request", request)
    client.delete_order(91)
    request.assert_called_once_with(
        "DELETE", "https://backend.example/api/v1/restaurant/orders/91/",
        timeout=10, allow_redirects=False,
    )


@pytest.mark.parametrize("failure", [requests.Timeout, KeyboardInterrupt])
def test_logout_failure_after_delete_clears_session(io, capsys, failure):
    reader, _, send = io
    reader.side_effect = ["user", "14", "91", "1", "1"]

    def transmit(request, **kwargs):
        if request.url.endswith("/logout/"):
            send.sessions[-1].cookies.set("sessionid", "private-cookie")
            raise failure("private-password private-token internal host")
        return no_content() if request.method == "DELETE" else response()

    send.side_effect = transmit
    assert app.run("https://backend.example") == 1
    output = capsys.readouterr()
    assert output.out.count("Order ID 91 deleted.") == 1
    assert "Remote logout failed" in output.err
    assert len(order_deletes(send)) == 1 and send.call_count == 3
    assert_clean(send, output)


def test_new_session_asks_for_id_again_and_can_cancel(io, capsys):
    reader, password, send = io
    reader.side_effect = ["user", "14", "91", "1", "0",
                          "user", "14", "", "1"]
    send.side_effect = [response(), no_content(), response(),
                        response(), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert password.call_count == 2
    assert "Order deletion cancelled." in output.out
    assert output.out.count("Order ID 91 deleted.") == 1
    prompts = [call.args[0] for call in reader.call_args_list]
    assert prompts.count("Order ID: ") == 2
    assert len(order_deletes(send)) == 1
    assert_clean(send, output)


@pytest.mark.parametrize("status", [100, 203, 205, 304])
def test_other_incompatible_statuses_do_not_parse_or_confirm(
    io, capsys, status,
):
    reader, _, send = io
    reader.side_effect = ["user", "14", "91", "1", "1"]
    reply = response(status)
    reply.json = Mock(side_effect=AssertionError("Unexpected body parsing"))
    send.side_effect = [response(), reply, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "ORDER DELETED" not in output.out
    assert "4) Orders before trying again" in output.err
    assert len(order_deletes(send)) == 1 and send.call_count == 3
    reply.json.assert_not_called()
    assert_clean(send, output)


def test_confirmation_explains_effects_before_network(io, capsys):
    reader, _, send = io
    answers = iter(["user", "14", "91", "0", "1"])

    def read(prompt):
        if prompt == "Choice: " and reader.call_count == 4:
            output = capsys.readouterr().out
            assert "Order ID: 91" in output
            assert "The order and its rows will be deleted." in output
            assert "The table and dishes remain." in output
            assert "This is not a payment; no history is retained." in output
            assert send.call_count == 1
        return next(answers)

    reader.side_effect = read
    assert app.run("https://backend.example") == 0
    assert not order_deletes(send)
    assert_clean(send, capsys.readouterr())


def test_order_identity_is_distinct_from_nested_resource_ids(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "4", "14", "91", "1", "4", "1"]
    send.side_effect = [response(), resource_response([{
        "id": 91, "table": 37, "seats": 2, "total": 50,
        "items": [{"id": 62, "order": 91, "dish": 8,
                   "dish_name": "Pasta", "quantity": 1}],
    }]), no_content(), resource_response([]), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    for label in ("Order ID:  91", "Table ID:  37", "Item ID:   62",
                  "Dish ID:   8", "Order ID 91 deleted.",
                  "visible in 4) Orders", "No orders available."):
        assert label in output.out
    assert [call.args[0].method for call in send.call_args_list] == [
        "POST", "GET", "DELETE", "GET", "POST",
    ]
    assert order_deletes(send)[0].url.endswith("/orders/91/")
    assert output.err == ""
    assert_clean(send, output)


def test_workspace_preserves_choices_zero_through_thirteen(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    for index, label in enumerate([
        "Logout", "Exit", "Dishes", "Tables", "Orders", "Open order",
        "Add dish to order", "Update item quantity", "Create dish",
        "Update dish", "Delete dish", "Create table", "Update table",
        "Delete table", "Delete order",
    ]):
        assert f"{index}) {label}" in output.out
    assert_clean(send, output)
