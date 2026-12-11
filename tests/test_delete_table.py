"""Table deletion through the real client/menu with simulated I/O."""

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
            assert "/restaurant/tables/" in request.url
            assert request.body is None
        assert "/restaurant/orders/" not in request.url
        assert "/restaurant/order-items/" not in request.url


def table_deletes(send):
    return [call.args[0] for call in send.call_args_list
            if call.args[0].method == "DELETE"]


def no_content():
    reply = response(204)
    reply._content = b""
    reply.json = Mock(side_effect=AssertionError("Unexpected body parsing"))
    return reply


@pytest.mark.parametrize("table_id", [91])
def test_client_deletes_once_without_payload_or_json(transport, table_id):
    client, send = transport
    reply = no_content()

    def transmit(request, **kwargs):
        assert "Cookie" not in request.headers
        client._session.cookies.set("sessionid", "private-cookie")
        return reply

    client._session.cookies.set("sessionid", "private-cookie")
    send.side_effect = transmit
    assert client.delete_table(table_id) is None
    send.assert_called_once()
    request = send.call_args.args[0]
    assert request.method == "DELETE"
    assert request.url == (
        f"https://backend.example/api/v1/restaurant/tables/{table_id}/"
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
        ApiClient("https://backend.example").delete_table(91)
    send.assert_not_called()


@pytest.mark.parametrize("table_id", ["91"])
def test_shell_confirms_requested_id_then_reloads_tables(io, capsys, table_id):
    from safeserve_tui.__main__ import main

    reader, _, send = io
    reader.side_effect = ["user", "13", table_id, "1", "3", "1"]
    reply = no_content()
    send.side_effect = [response(), reply, resource_response([]), response()]
    assert main(["--server", "https://backend.example"]) == 0
    output = capsys.readouterr()
    for label in ("13) Delete table", "DELETE TABLE", "manager",
                  "0) Cancel", "1) Delete table", "not the table number",
                  f"Table ID: {table_id}", f"Table ID {table_id} deleted.",
                  "No tables available."):
        assert label in output.out
    assert [call.args[0].method for call in send.call_args_list] == [
        "POST", "DELETE", "GET", "POST",
    ]
    assert table_deletes(send)[0].url.endswith(f"/tables/{table_id}/")
    assert send.call_args_list[2].args[0].url.endswith("/tables/")
    assert output.out.count("0) Logout") == 3
    assert output.err == ""
    reply.json.assert_not_called()
    assert_clean(send, output)


@pytest.mark.parametrize("fields", [[""], ["91", "0"]])
def test_cancellation_returns_to_workspace_without_delete(io, capsys, fields):
    reader, _, send = io
    reader.side_effect = ["user", "13", *fields, "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Table deletion cancelled." in output.out
    assert "TABLE DELETED" not in output.out
    assert not table_deletes(send) and send.call_count == 2
    assert output.out.count("0) Logout") == 2
    assert "Outcome unconfirmed" not in output.err
    assert_clean(send, output)






@pytest.mark.parametrize("status", [201])
def test_unexpected_status_never_parses_or_confirms(io, capsys, status):
    reader, _, send = io
    reader.side_effect = ["user", "13", "91", "1", "1"]
    reply = response(status)
    reply.headers["Location"] = "https://other.example/"
    reply.json = Mock(side_effect=AssertionError("Unexpected body parsing"))
    send.side_effect = [response(), reply, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "3) Tables before trying again" in output.err
    assert "TABLE DELETED" not in output.out
    assert len(table_deletes(send)) == 1 and send.call_count == 3
    reply.json.assert_not_called()
    assert send.call_args_list[1].kwargs["allow_redirects"] is False
    assert_clean(send, output)




@pytest.mark.parametrize("failure", [KeyboardInterrupt])
def test_failed_delete_warns_without_retry_and_cleans(io, capsys, failure):
    reader, _, send = io
    reader.side_effect = ["user", "13", "91", "1"] + (
        [] if failure is KeyboardInterrupt else ["3", "1"]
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
    assert "3) Tables before trying again" in output.err
    assert "TABLE DELETED" not in output.out
    assert len(table_deletes(send)) == 1
    assert ("Session ended" in output.out) == (failure is KeyboardInterrupt)
    assert ("No tables available." in output.out) == (
        failure is not KeyboardInterrupt
    )
    assert send.call_args.args[0].url.endswith("/auth/logout/")
    assert_clean(send, output)


# Adversarial cases added after the initial end-to-end implementation passed.





















