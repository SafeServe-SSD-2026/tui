"""Table updates through real client/menu and simulated terminal/network."""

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
from tests.test_app import io, resource_response, response
from tests.test_create_order import assert_clean
from tests.test_read_resources import transport


def table_patches(send):
    return [call.args[0] for call in send.call_args_list
            if call.args[0].method == "PATCH"
            and "/restaurant/tables/" in call.args[0].url]


@pytest.mark.parametrize("table_id, number", [(91, 7)])
def test_client_sends_one_patch_with_only_number(transport, table_id, number):
    client, send = transport
    data = {"id": table_id, "number": number}
    send.return_value = resource_response(data)
    client._session.cookies.set("sessionid", "private-cookie")
    assert client.update_table(table_id, number) == data
    send.assert_called_once()
    request = send.call_args.args[0]
    assert request.method == "PATCH"
    assert request.url == (
        f"https://backend.example/api/v1/restaurant/tables/{table_id}/"
    )
    assert json.loads(request.body) == {"number": number}
    assert request.headers["Authorization"] == "Token test-token"
    assert request.headers["Content-Type"] == "application/json"
    assert send.call_args.kwargs["timeout"] == 10
    assert send.call_args.kwargs["allow_redirects"] is False
    assert "Cookie" not in request.headers
    assert not client._session.cookies


def test_no_authentication_prevents_network(monkeypatch):
    send = Mock()
    monkeypatch.setattr(requests.Session, "send", send)
    with pytest.raises(AuthenticationError):
        ApiClient("https://backend.example").update_table(91, 7)
    send.assert_not_called()


@pytest.mark.parametrize("data", [
    {"id": 7, "number": 7}, {"id": 91, "number": 91},
])
def test_client_requires_requested_identity_and_number(transport, data):
    client, send = transport
    send.return_value = resource_response(data)
    with pytest.raises(InvalidResponseError):
        client.update_table(91, 7)
    send.assert_called_once()


@pytest.mark.parametrize("table_id, number", [(91, 7)])
def test_shell_updates_returns_and_reloads(io, capsys, table_id, number):
    from safeserve_tui.__main__ import main

    reader, _, send = io
    reader.side_effect = ["user", "12", str(table_id), str(number),
                          "1", "3", "1"]
    data = {"id": table_id, "number": number}
    send.side_effect = [response(), resource_response(data),
                        resource_response([data]), response()]
    assert main(["--server", "https://backend.example"]) == 0
    output = capsys.readouterr()
    for label in ("12) Update table", "UPDATE TABLE", "manager", "managers",
                  "New table number", "identity", "0) Cancel",
                  "1) Apply changes", "Table updated.",
                  f"Table ID: {table_id}", f"Table number: {number}",
                  "3) Tables to consult tables"):
        assert label in output.out
    assert output.out.count("0) Logout") == 3
    assert output.out.count("Table updated.") == 1
    assert output.err == ""
    assert len(table_patches(send)) == 1
    assert [call.args[0].method for call in send.call_args_list] == [
        "POST", "PATCH", "GET", "POST",
    ]
    assert json.loads(table_patches(send)[0].body) == {"number": number}
    assert_clean(send, output)


@pytest.mark.parametrize("inputs", [[""], ["91", "7", "0"]])
def test_cancel_each_field_or_confirmation_without_patch(io, capsys, inputs):
    reader, _, send = io
    reader.side_effect = ["user", "12", *inputs, "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Table update cancelled." in output.out
    assert "Table updated." not in output.out
    assert output.out.count("0) Logout") == 2
    assert not table_patches(send) and send.call_count == 2
    assert "Outcome unconfirmed" not in output.err
    assert_clean(send, output)










# Adversarial cases added after the initial end-to-end implementation passed.

@pytest.mark.parametrize("table_id, number, data", [
    (1, 7, {"id": True, "number": 7}),
])
def test_equal_values_with_wrong_types_cannot_confirm(
    transport, table_id, number, data,
):
    client, send = transport
    send.return_value = resource_response(data)
    with pytest.raises(InvalidResponseError):
        client.update_table(table_id, number)
    send.assert_called_once()






@pytest.mark.parametrize("table_id, number", [(7, 7)])
def test_mismatched_values_never_confirm(io, capsys, table_id, number):
    reader, _, send = io
    reader.side_effect = ["user", "12", "91", "7", "1", "1"]
    send.side_effect = [response(), resource_response({
        "id": table_id, "number": number,
    }), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "3) Tables before trying again" in output.err
    assert "TABLE UPDATED" not in output.out
    assert "Table number:" not in output.out
    assert len(table_patches(send)) == 1
    assert_clean(send, output)














def test_uncertain_flows_keep_their_resource_guidance(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "12", "91", "7", "1",
                          "8", "Soup", "APP", "0,10", "1",
                          "5", "37", "4", "1"]
    send.side_effect = [response(), requests.Timeout("private-token"),
                        requests.Timeout("private-password"),
                        requests.Timeout("private-token"), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    for resource in ("2) Dishes", "3) Tables", "4) Orders"):
        assert output.err.count(resource + " before trying again") == 1
    assert output.err.count("Outcome unconfirmed") == 3
    assert "Table updated." not in output.out
    assert "Dish created." not in output.out
    assert "Order opened." not in output.out
    assert len(table_patches(send)) == 1 and send.call_count == 5
    assert_clean(send, output)


