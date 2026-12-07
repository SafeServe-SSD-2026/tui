"""Order creation with real client/menu and simulated terminal/network I/O."""

import json
from unittest.mock import Mock

import pytest
import requests

from safeserve_tui import app
from safeserve_tui.api import ApiClient, AuthenticationError
from tests.test_app import io, resource_response, response
from tests.test_read_resources import transport


def order_requests(send):
    return [call.args[0] for call in send.call_args_list
            if call.args[0].url.endswith("/restaurant/orders/")]


def assert_clean(send, output):
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies
    for secret in ("private-password", "private-token", "private-cookie",
                   "\x1b", "internal host", "Traceback"):
        assert secret not in output.out + output.err


def test_create_order_posts_exact_json_with_token(transport):
    client, send = transport
    data = {"id": 91, "table": 37, "seats": 4}
    send.return_value = resource_response(data, 201)
    assert client.create_order(37, 4) == data
    send.assert_called_once()
    request = send.call_args.args[0]
    assert request.method == "POST"
    assert request.url == "https://backend.example/api/v1/restaurant/orders/"
    assert request.headers["Authorization"] == "Token test-token"
    assert request.headers["Content-Type"] == "application/json"
    assert json.loads(request.body) == {"table": 37, "seats": 4}
    assert send.call_args.kwargs["allow_redirects"] is False


def test_create_order_without_authentication_never_sends(monkeypatch):
    send = Mock()
    monkeypatch.setattr(requests.Session, "send", send)
    with pytest.raises(AuthenticationError):
        ApiClient("https://backend.example").create_order(37, 4)
    send.assert_not_called()


def test_shell_creates_then_preserves_resource_reads(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "5", "37", "4", "0", "2", "3", "4", "1"]
    send.side_effect = [response(), resource_response({
        "id": 91, "table": 37, "seats": 4,
    }, 201), resource_response([]), resource_response([]),
        resource_response([]), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err == ""
    assert "5) Open order" in output.out
    assert "Read-only restaurant screens" not in output.out
    assert "Order opened" in output.out
    assert "Table ID: 37" in output.out and "Seats: 4" in output.out
    assert "4) Orders to consult orders" in output.out
    assert "Order ID: 91" in output.out
    assert output.out.count("0) Logout") == 5
    assert "No dishes available." in output.out
    assert "No tables available." in output.out
    assert "No orders available." in output.out
    requests_sent = [call.args[0] for call in send.call_args_list]
    assert [request.method for request in requests_sent] == [
        "POST", "POST", "GET", "GET", "GET", "POST",
    ]
    assert json.loads(requests_sent[1].body) == {"table": 37, "seats": 4}
    assert_clean(send, output)


@pytest.mark.parametrize("answers, prompts", [
    ([""], ["Table ID: "]),
    (["37", ""], ["Table ID: ", "Seats: "]),
])
def test_blank_field_cancels_without_post(io, capsys, answers, prompts):
    reader, _, send = io
    reader.side_effect = ["user", "5", *answers, "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Leave either field empty to cancel" in output.out
    assert "Order opening cancelled" in output.out
    assert [call.args[0] for call in reader.call_args_list[2:-1]] == prompts
    assert not order_requests(send)
    assert output.out.count("0) Logout") == 2
    assert_clean(send, output)


@pytest.mark.parametrize("table, seats", [(0, -1), (-5, 999), (100000, 0)])
def test_syntax_retries_same_field_without_local_ranges(
    io, capsys, table, seats,
):
    reader, _, send = io
    reader.side_effect = [
        "user", "5", "x", str(table), "1.5", str(seats), "0", "1",
    ]
    send.side_effect = [response(), resource_response({
        "id": 91, "table": table, "seats": seats,
    }, 201), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err.count("Enter an integer") == 2
    assert [call.args[0] for call in reader.call_args_list[2:-2]] == [
        "Table ID: ", "Table ID: ", "Seats: ", "Seats: ",
    ]
    requests_sent = order_requests(send)
    assert len(requests_sent) == 1
    assert json.loads(requests_sent[0].body) == {
        "table": table, "seats": seats,
    }
    assert "Order opened" in output.out
    assert_clean(send, output)


@pytest.mark.parametrize("status, message", [
    (400, "Request rejected"), (401, "Authentication required"),
    (403, "Access denied"), (503, "Service unavailable"),
    (201, "Incompatible server response"),
])
def test_creation_errors_preserve_session_contract(
    io, capsys, status, message,
):
    reader, password, send = io
    reader.side_effect = ["user", "5", "37", "4"] + (
        ["user", "1"] if status == 401 else ["1"]
    )
    send.side_effect = [response(), resource_response({
        "detail": "private-password private-token\x1b[31m internal host",
    }, status)] + ([response(), response()] if status == 401
                  else [response()])
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert message in output.err
    assert order_requests(send)[0].method == "POST"
    assert "Order opened" not in output.out
    assert password.call_count == (2 if status == 401 else 1)
    next_request = send.call_args_list[2].args[0]
    assert ("Authorization" in next_request.headers) == (status != 401)
    assert len(order_requests(send)) == 1
    if status in (503, 201):
        assert "Outcome unconfirmed" in output.err
        assert "4) Orders before trying again" in output.err
    assert_clean(send, output)


# Adversarial cases added after the initial end-to-end implementation passed.

@pytest.mark.parametrize("data", [
    None, [], [37, 4], "private-token", True, 37, {},
])
def test_adversarial_creation_requires_an_object(io, capsys, data):
    reader, _, send = io
    reader.side_effect = ["user", "5", "37", "4", "1"]
    send.side_effect = [response(), resource_response(data, 201), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "4) Orders before trying again" in output.err
    assert "Order opened" not in output.out
    assert "Order ID:" not in output.out
    assert len(order_requests(send)) == 1
    assert_clean(send, output)


@pytest.mark.parametrize("field", ["table", "seats"])
@pytest.mark.parametrize("defect", [
    "missing", None, "4", 4.0, False, True, [], {},
])
def test_adversarial_confirmation_requires_exact_integers(
    io, capsys, field, defect,
):
    data = {"id": 91, "table": 37, "seats": 4}
    if defect == "missing":
        del data[field]
    else:
        data[field] = defect
    reader, _, send = io
    reader.side_effect = ["user", "5", "37", "4", "1"]
    send.side_effect = [response(), resource_response(data, 201), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Incompatible server response" in output.err
    assert "Outcome unconfirmed" in output.err
    assert "Order opened" not in output.out
    assert "Table ID:" not in output.out and "Seats:" not in output.out
    assert len(order_requests(send)) == 1
    assert_clean(send, output)


@pytest.mark.parametrize("data", [
    None, [], {}, {"id": 91, "table": True, "seats": 4},
    {"id": 91, "table": 37, "seats": False},
])
def test_adversarial_client_rejects_bad_confirmation(transport, data):
    from safeserve_tui.api import InvalidResponseError

    client, send = transport
    send.return_value = resource_response(data, 201)
    with pytest.raises(InvalidResponseError):
        client.create_order(37, 4)
    send.assert_called_once()
    assert client.authenticated
    assert not client._session.cookies


@pytest.mark.parametrize("failure", [
    requests.Timeout, requests.ConnectionError,
    requests.exceptions.ChunkedEncodingError,
])
def test_adversarial_failure_after_send_is_not_retried(
    io, capsys, failure,
):
    reader, _, send = io
    reader.side_effect = ["user", "5", "37", "4", "4", "1"]
    posts = []

    def transmit(request, **kwargs):
        assert "Cookie" not in request.headers
        if request.url.endswith("/orders/"):
            if request.method == "POST":
                posts.append(request)
                assert json.loads(request.body) == {"table": 37, "seats": 4}
                send.sessions[-1].cookies.set("sessionid", "private-cookie")
                raise failure(
                    "private-password private-token\x1b internal host",
                )
            return resource_response([])
        return response()

    send.side_effect = transmit
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert len(posts) == 1
    assert [request.method for request in order_requests(send)] == [
        "POST", "GET",
    ]
    assert "Outcome unconfirmed" in output.err
    assert "4) Orders before trying again" in output.err
    assert "Order opened" not in output.out
    assert "No orders available." in output.out
    assert output.out.count("0) Logout") == 3
    assert_clean(send, output)


@pytest.mark.parametrize("status", [200, 202, 204, 301, 302, 307])
def test_adversarial_unexpected_status_never_confirms(io, capsys, status):
    reader, _, send = io
    reader.side_effect = ["user", "5", "37", "4", "1"]
    send.side_effect = [response(), resource_response({
        "table": 37, "seats": 4,
    }, status), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "Order opened" not in output.out
    assert len(order_requests(send)) == 1
    assert_clean(send, output)


def test_adversarial_invalid_json_never_confirms(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "5", "37", "4", "1"]
    malformed = resource_response(None, 201)
    malformed._content = b"private-token <html>private-password</html>"
    send.side_effect = [response(), malformed, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "Order opened" not in output.out
    assert len(order_requests(send)) == 1
    assert_clean(send, output)


@pytest.mark.parametrize("status", [400, 403, 422])
def test_adversarial_rejection_then_explicit_success(io, capsys, status):
    reader, password, send = io
    reader.side_effect = ["user", "5", "37", "4", "5", "37", "2", "0", "1"]
    send.side_effect = [response(), resource_response({
        "seats": ["private-password", "private-token", "\x1b[31m"],
    }, status), resource_response({
        "id": 91, "table": 37, "seats": 2,
    }, 201), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.out.count("Order opened.") == 1
    assert "Table ID: 37" in output.out and "Seats: 2" in output.out
    expected = "Access denied" if status == 403 else "Request rejected"
    assert expected in output.err
    assert "Outcome unconfirmed" not in output.err
    posts = order_requests(send)
    assert [json.loads(request.body) for request in posts] == [
        {"table": 37, "seats": 4}, {"table": 37, "seats": 2},
    ]
    assert all(request.method == "POST" for request in posts)
    assert password.call_count == 1
    assert_clean(send, output)


@pytest.mark.parametrize("status", [400, 401, 403, 500, 201])
def test_adversarial_untrusted_fields_never_reach_output(io, capsys, status):
    reader, _, send = io
    after_response = ["0", EOFError()]
    if status == 401:
        after_response = ["user", "1"]
    elif status == 201:
        after_response = ["0", "0", EOFError()]
    reader.side_effect = ["user", "5", "37", "4", *after_response]
    send.side_effect = [response(), resource_response({
        "table": 37, "seats": 4,
        "id": 91, "items": ["private-password"],
        "total": "\x1b[31m", "detail": "private-cookie internal host",
    }, status)] + ([response(), response()] if status == 401
                  else [response()])
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert ("Order opened" in output.out) == (status == 201)
    assert ("Order ID: 91" in output.out) == (status == 201)
    assert "Total:" not in output.out
    assert len(order_requests(send)) == 1
    assert_clean(send, output)


@pytest.mark.parametrize("stage", ["table", "seats"])
@pytest.mark.parametrize("problem", [EOFError, KeyboardInterrupt])
def test_adversarial_interrupted_input_does_not_post(
    io, capsys, stage, problem,
):
    reader, _, send = io
    reader.side_effect = ["user", "5"] + (
        ["37"] if stage == "seats" else []
    ) + [problem("private-token private-password")]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Session ended" in output.out
    assert not order_requests(send)
    assert send.call_count == 2
    assert_clean(send, output)


def test_adversarial_interrupted_post_warns_and_cleans_session(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "5", "37", "4"]

    def transmit(request, **kwargs):
        assert "Cookie" not in request.headers
        if request.url.endswith("/orders/"):
            send.sessions[-1].cookies.set("sessionid", "private-cookie")
            raise KeyboardInterrupt("private-password private-token")
        return response()

    send.side_effect = transmit
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "4) Orders before trying again" in output.err
    assert "Session ended" in output.out
    assert "Order opened" not in output.out
    assert len(order_requests(send)) == 1
    assert send.call_args.args[0].url.endswith("/auth/logout/")
    assert_clean(send, output)


def test_cli_entry_point_opens_order(io, capsys):
    from safeserve_tui.__main__ import main

    reader, _, send = io
    reader.side_effect = ["user", "5", "37", "4", "0", "1"]
    send.side_effect = [response(), resource_response({
        "id": 91, "table": 37, "seats": 4,
    }, 201), response()]
    assert main(["--server", "https://backend.example"]) == 0
    output = capsys.readouterr()
    assert "Order opened" in output.out and output.err == ""
    assert len(order_requests(send)) == 1
    assert order_requests(send)[0].method == "POST"
    assert_clean(send, output)


@pytest.mark.parametrize("changed", [
    {"table": 38}, {"seats": 5}, {"table": 38, "seats": 5},
])
def test_client_rejects_mismatched_order_confirmation(transport, changed):
    from safeserve_tui.api import InvalidResponseError

    client, send = transport
    data = {"id": 91, "table": 37, "seats": 4} | changed
    send.return_value = resource_response(data, 201)
    with pytest.raises(InvalidResponseError, match="Invalid server response"):
        client.create_order(37, 4)
    send.assert_called_once()
    assert client.authenticated
    assert not client._session.cookies


@pytest.mark.parametrize("changed", [
    {"table": 38}, {"seats": 5}, {"table": 38, "seats": 5},
])
def test_shell_rejects_mismatched_order_confirmation(io, capsys, changed):
    reader, password, send = io
    reader.side_effect = ["user", "5", "37", "4", "1", "62", "2", "0", "1"]

    def transmit(request, **kwargs):
        assert "Cookie" not in request.headers
        if request.url.endswith("/restaurant/orders/"):
            send.sessions[-1].cookies.set("sessionid", "private-cookie")
            return resource_response(
                {"id": 91, "table": 37, "seats": 4,
                 "detail": "private-password private-token\x1b internal host"}
                | changed, 201,
            )
        if request.url.endswith("/order-items/"):
            return resource_response({
                "id": 81, "order": 91, "dish": 62,
                "dish_name": "Soup", "quantity": 2,
            }, 201)
        return response()

    send.side_effect = transmit
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "4) Orders before trying again" in output.err
    assert "Order opened" not in output.out
    assert "ORDER ACTIONS" not in output.out
    assert "1) Add dish to this order" not in output.out
    assert not any(call.args[0].url.endswith("/order-items/")
                   for call in send.call_args_list)
    assert len(order_requests(send)) == 1
    assert reader.call_count == 5
    assert password.call_count == 1
    assert send.call_count == 3
    assert send.call_args.args[0].url.endswith("/auth/logout/")
    assert (send.call_args.args[0].headers["Authorization"]
            == "Token private-token")
    assert_clean(send, output)


@pytest.mark.parametrize("changed", [
    {"table": 38}, {"seats": 5}, {"table": 38, "seats": 5},
])
def test_mismatched_creation_then_explicit_valid_attempt(io, capsys, changed):
    reader, password, send = io
    reader.side_effect = [
        "user", "5", "37", "4", "5", "37", "2", "1", "62", "2", "0", "1",
    ]
    send.side_effect = [
        response(),
        resource_response({"id": 91, "table": 37, "seats": 4} | changed,
                          201),
        resource_response({"id": 192, "table": 37, "seats": 2}, 201),
        resource_response({
            "id": 81, "order": 192, "dish": 62,
            "dish_name": "Soup", "quantity": 2,
        }, 201),
        response(),
    ]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err.count("Outcome unconfirmed") == 1
    assert "4) Orders before trying again" in output.err
    assert output.out.count("Order opened.") == 1
    assert "Order ID: 91" not in output.out
    assert "Order ID: 192" in output.out
    assert "Table ID: 37" in output.out and "Seats: 2" in output.out
    assert "Dish added." in output.out
    assert [json.loads(request.body) for request in order_requests(send)] == [
        {"table": 37, "seats": 4}, {"table": 37, "seats": 2},
    ]
    item_posts = [call.args[0] for call in send.call_args_list
                  if call.args[0].url.endswith("/order-items/")]
    assert len(item_posts) == 1
    assert json.loads(item_posts[0].body) == {
        "order": 192, "dish": 62, "quantity": 2,
    }
    assert send.call_count == 5
    assert all(call.args[0].method == "POST" for call in send.call_args_list)
    assert password.call_count == 1
    assert_clean(send, output)
