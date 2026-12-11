"""Table creation through real client/menu and simulated terminal/network."""

import json
from unittest.mock import Mock

import pytest
import requests

from safeserve_tui import app
from safeserve_tui.api import ApiClient, AuthenticationError
from tests.test_app import io, resource_response, response
from tests.test_create_order import assert_clean
from tests.test_read_resources import transport


def table_posts(send):
    return [call.args[0] for call in send.call_args_list
            if call.args[0].method == "POST"
            and call.args[0].url.endswith("/restaurant/tables/")]


@pytest.mark.parametrize("number", [0])
def test_client_posts_only_number_once_with_token(transport, number):
    client, send = transport
    data = {"id": 91, "number": number, "extra": "preserved"}
    send.return_value = resource_response(data, 201)
    client._session.cookies.set("sessionid", "private-cookie")
    assert client.create_table(number) == data
    send.assert_called_once()
    request = send.call_args.args[0]
    assert request.method == "POST"
    assert request.url == "https://backend.example/api/v1/restaurant/tables/"
    assert request.headers["Authorization"] == "Token test-token"
    assert request.headers["Content-Type"] == "application/json"
    assert json.loads(request.body) == {"number": number}
    assert send.call_args.kwargs["allow_redirects"] is False
    assert send.call_args.kwargs["timeout"] == 10
    assert "Cookie" not in request.headers
    assert not client._session.cookies


def test_without_authentication_never_sends(monkeypatch):
    send = Mock()
    monkeypatch.setattr(requests.Session, "send", send)
    with pytest.raises(AuthenticationError):
        ApiClient("https://backend.example").create_table(7)
    send.assert_not_called()


@pytest.mark.parametrize("number", ["0"])
def test_shell_creates_then_returns_and_reloads_tables(io, capsys, number):
    from safeserve_tui.__main__ import main

    reader, _, send = io
    reader.side_effect = ["user", "11", number, "3", "1"]
    data = {"id": 91, "number": 7}
    send.side_effect = [response(), resource_response(data, 201),
                        resource_response([data]), response()]
    assert main(["--server", "https://backend.example"]) == 0
    output = capsys.readouterr()
    for label in ("11) Create table", "CREATE TABLE", "manager", "managers",
                  "Table created.", "Table ID: 91", "Table number: 7",
                  "3) Tables to consult tables"):
        assert label in output.out
    assert output.out.count("0) Logout") == 3
    assert json.loads(table_posts(send)[0].body) == {"number": int(number)}
    assert len(table_posts(send)) == 1
    assert [call.args[0].method for call in send.call_args_list] == [
        "POST", "POST", "GET", "POST",
    ]
    assert output.err == ""
    assert_clean(send, output)


def test_empty_input_cancels_without_post(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "11", "", "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Table creation cancelled." in output.out
    assert "Table created." not in output.out
    assert output.out.count("0) Logout") == 2
    assert "leave empty to cancel" in output.out
    assert not table_posts(send) and send.call_count == 2
    assert output.err == ""
    assert_clean(send, output)










# Adversarial cases added after the initial end-to-end implementation passed.

@pytest.mark.parametrize("field", ["id", "number"])
@pytest.mark.parametrize("defect", ["missing"])
def test_invalid_confirmation_fields_never_confirm(io, capsys, field, defect):
    data = {"id": 91, "number": 7}
    if defect == "missing":
        del data[field]
    else:
        data[field] = defect
    reader, _, send = io
    reader.side_effect = ["user", "11", "7", "1"]
    send.side_effect = [response(), resource_response(data, 201), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Incompatible server response" in output.err
    assert "Outcome unconfirmed" in output.err
    assert "3) Tables before trying again" in output.err
    assert "4) Orders" not in output.err
    assert "Table created." not in output.out
    assert "Table ID:" not in output.out
    assert "Table number:" not in output.out
    assert len(table_posts(send)) == 1 and send.call_count == 3
    assert_clean(send, output)



















