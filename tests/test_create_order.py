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


@pytest.mark.parametrize("answers, prompts", [([""], ["Table ID: "])])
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






# Adversarial cases added after the initial end-to-end implementation passed.



@pytest.mark.parametrize("field", ["table", "seats"])
@pytest.mark.parametrize("defect", [False])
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






@pytest.mark.parametrize("changed", [{"table": 38}, {"seats": 5}])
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


