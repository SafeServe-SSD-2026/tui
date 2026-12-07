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


@pytest.mark.parametrize("number", [0, -1, 100, 10**30])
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


@pytest.mark.parametrize("number", ["0", "-1", "100", "100000000000000"])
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


def test_invalid_syntax_repeats_only_table_number_without_network(io, capsys):
    reader, _, send = io
    answers = iter(["user", "11", "1.5", " ", "wrong", "0", "1"])

    def read(prompt):
        if prompt == "Table number: ":
            assert send.call_count == 1 and not table_posts(send)
        return next(answers)

    reader.side_effect = read
    send.side_effect = [response(), resource_response({
        "id": 91, "number": 0,
    }, 201), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err.count("Enter an integer") == 3
    assert [call.args[0] for call in reader.call_args_list].count(
        "Table number: ",
    ) == 4
    assert json.loads(table_posts(send)[0].body) == {"number": 0}
    assert len(table_posts(send)) == 1 and send.call_count == 3
    assert "Table created." in output.out
    assert_clean(send, output)


@pytest.mark.parametrize("status, message", [
    (400, "Request rejected"), (401, "Authentication required"),
    (403, "Access denied"), (404, "Request rejected"),
    (500, "Outcome unconfirmed"), (503, "Outcome unconfirmed"),
])
def test_errors_preserve_session_contract(io, capsys, status, message):
    reader, password, send = io
    reader.side_effect = ["user", "11", "7"] + (
        ["user", "1"] if status == 401 else ["1"]
    )
    send.side_effect = [response(), resource_response({
        "detail": "private-password private-token\x1b internal host",
    }, status)] + ([response(), response()] if status == 401
                  else [response()])
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert message in output.err
    assert "Table created." not in output.out
    assert len(table_posts(send)) == 1
    assert password.call_count == (2 if status == 401 else 1)
    assert ("Authorization" in send.call_args_list[2].args[0].headers) == (
        status != 401
    )
    assert ("Outcome unconfirmed" in output.err) == (status >= 500)
    if status >= 500:
        assert "3) Tables before trying again" in output.err
        assert "4) Orders" not in output.err
    assert_clean(send, output)


@pytest.mark.parametrize("problem", [EOFError, KeyboardInterrupt])
def test_input_interruption_does_not_send_or_warn_of_uncertainty(
    io, capsys, problem,
):
    reader, _, send = io
    reader.side_effect = ["user", "11", problem("private-token")]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Session ended" in output.out
    assert "Outcome unconfirmed" not in output.err
    assert not table_posts(send) and send.call_count == 2
    assert_clean(send, output)


@pytest.mark.parametrize("failure", [
    requests.Timeout, requests.ConnectionError, KeyboardInterrupt,
])
def test_failed_post_warns_once_and_cleans_without_retry(io, capsys, failure):
    reader, _, send = io
    reader.side_effect = ["user", "11", "7"] + (
        [] if failure is KeyboardInterrupt else ["3", "1"]
    )

    def transmit(request, **kwargs):
        assert "Cookie" not in request.headers
        if request.method == "POST" and request.url.endswith("/tables/"):
            send.sessions[-1].cookies.set("sessionid", "private-cookie")
            raise failure("private-token private-password internal host")
        if request.method == "GET":
            return resource_response([])
        return response()

    send.side_effect = transmit
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err.count("Outcome unconfirmed") == 1
    assert "3) Tables before trying again" in output.err
    assert "4) Orders" not in output.err
    assert "Table created." not in output.out
    assert len(table_posts(send)) == 1
    assert ("Session ended" in output.out) == (failure is KeyboardInterrupt)
    assert ("No tables available." in output.out) == (
        failure is not KeyboardInterrupt
    )
    assert send.call_args.args[0].url.endswith("/auth/logout/")
    assert_clean(send, output)


# Adversarial cases added after the initial end-to-end implementation passed.

@pytest.mark.parametrize("field", ["id", "number"])
@pytest.mark.parametrize("defect", [
    "missing", None, False, True, 2.0, "2", [], {}, "private-token\x1b",
])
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


@pytest.mark.parametrize("data", [
    None, [], {}, "private-token\x1b", True, 91,
    {"id": 91}, {"number": 7}, {"id": False, "number": 7},
    {"id": 91, "number": True},
])
def test_incompatible_response_raises_specific_error(transport, data):
    from safeserve_tui.api import InvalidResponseError

    client, send = transport
    send.return_value = resource_response(data, 201)
    with pytest.raises(InvalidResponseError):
        client.create_table(7)
    send.assert_called_once()


@pytest.mark.parametrize("status", [100, 200, 202, 204, 301, 302, 307, 308])
def test_unexpected_status_never_parses_or_confirms(io, capsys, status):
    reader, _, send = io
    reader.side_effect = ["user", "11", "7", "1"]
    reply = resource_response({"id": 91, "number": 7}, status)
    reply.json = Mock(side_effect=AssertionError("Unexpected body parsing"))
    send.side_effect = [response(), reply, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "3) Tables before trying again" in output.err
    assert "Table created." not in output.out
    assert len(table_posts(send)) == 1 and send.call_count == 3
    reply.json.assert_not_called()
    assert_clean(send, output)


def test_invalid_json_does_not_confirm(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "11", "7", "1"]
    reply = resource_response(None, 201)
    reply._content = b"private-token <html>private-password</html>"
    send.side_effect = [response(), reply, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "3) Tables before trying again" in output.err
    assert "Table created." not in output.out
    assert len(table_posts(send)) == 1
    assert_clean(send, output)


def test_returned_values_are_distinct_and_extra_fields_omitted(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "11", "7", "1"]
    controls = "".join(map(chr, [*range(32), *range(127, 160),
                                0x2028, 0x2029, 0x202e, 0x2066, 0xfeff]))
    send.side_effect = [response(), resource_response({
        "id": 91, "number": 12, "seats": "unexpected-capacity",
        "extra": "private-password private-token" + controls,
    }, 201), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Table ID: 91" in output.out
    assert "Table number: 12" in output.out
    assert "Table number: 7" not in output.out
    assert "Table ID: 12" not in output.out
    assert "unexpected-capacity" not in output.out
    assert "extra:" not in output.out
    assert all(char.isprintable() or char == "\n" for char in output.out)
    assert output.err == ""
    assert_clean(send, output)


@pytest.mark.parametrize("failure", ["duplicate", "out of range", 403, 503,
                                    "bad response", "timeout"])
def test_refusal_then_explicit_attempt_does_not_suggest_a_number(
    io, capsys, failure,
):
    reader, password, send = io
    reader.side_effect = ["user", "11", "7", "3", "11", "7", "1"]
    if failure in ("duplicate", "out of range"):
        failed = resource_response({"number": [failure]}, 400)
    elif failure == "bad response":
        failed = resource_response({"id": True, "number": 7}, 201)
    elif failure == "timeout":
        failed = requests.Timeout("private-token private-password")
    else:
        failed = resource_response({}, failure)
    send.side_effect = [response(), failed, resource_response([]),
                        resource_response({"id": 99, "number": 7}, 201),
                        response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.out.count("Table created.") == 1
    assert "Table ID: 99" in output.out and "Table number: 7" in output.out
    assert [json.loads(request.body) for request in table_posts(send)] == [
        {"number": 7}, {"number": 7},
    ]
    assert [call.args[0].method for call in send.call_args_list] == [
        "POST", "POST", "GET", "POST", "POST",
    ]
    assert [call.args[0] for call in reader.call_args_list].count(
        "Table number: ",
    ) == 2
    assert "No tables available." in output.out
    assert password.call_count == 1 and output.err
    assert "alternative" not in output.out.lower()
    assert "try table" not in output.out.lower()
    assert_clean(send, output)


def test_rejection_messages_hide_secrets_and_terminal_controls(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "11", "7", "1"]
    send.side_effect = [response(), resource_response({
        "number": ["duplicate", "private-password", "private-token",
                   "\x1b[31m", "bad\nline", "\u202e"],
        "private-token": ["reflected token"],
        "detail": "private-token internal host",
    }, 400), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Request rejected" in output.err
    assert "Table created." not in output.out
    assert "duplicate" not in output.out + output.err
    assert all(char.isprintable() or char == "\n"
               for char in output.out + output.err)
    assert len(table_posts(send)) == 1
    assert_clean(send, output)


def test_all_uncertain_flows_keep_their_resource_guidance(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "11", "7", "8", "Soup", "APP", "0,10",
                          "1", "5", "37", "4", "1"]
    send.side_effect = [response(), requests.Timeout("private-token"),
                        requests.Timeout("private-password"),
                        requests.Timeout("private-token"), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    for resource in ("2) Dishes", "3) Tables", "4) Orders"):
        assert output.err.count(resource + " before trying again") == 1
    assert output.err.count("Outcome unconfirmed") == 3
    assert "Table created." not in output.out
    assert "Dish created." not in output.out
    assert "Order opened." not in output.out
    assert len(table_posts(send)) == 1 and send.call_count == 5
    assert_clean(send, output)


def test_logout_does_not_retain_table_inputs(io, capsys):
    reader, password, send = io
    reader.side_effect = ["user", "11", "7", "0", "user", "11", "", "1"]
    send.side_effect = [response(), resource_response({
        "id": 91, "number": 7,
    }, 201), response(), response(), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert password.call_count == 2
    assert [call.args[0] for call in reader.call_args_list].count(
        "Table number: ",
    ) == 2
    assert len(table_posts(send)) == 1
    assert "Table creation cancelled." in output.out
    assert output.err == ""
    assert_clean(send, output)



def test_timeout_after_acceptance_requires_reload_without_second_post(io,
                                                                   capsys):
    reader, _, send = io
    reader.side_effect = ["user", "11", "7", "3", "1"]
    accepted = []

    def transmit(request, **kwargs):
        if request.url.endswith("/restaurant/tables/"):
            if request.method == "POST":
                assert not accepted
                accepted.append({"id": 91, **json.loads(request.body)})
                raise requests.Timeout("private-token private-password")
            assert request.method == "GET" and len(accepted) == 1
            return resource_response(accepted)
        return response()

    send.side_effect = transmit
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert accepted == [{"id": 91, "number": 7}]
    assert "Table created." not in output.out
    assert "3) Tables before trying again" in output.err
    assert "id:        91" in output.out
    assert "number:    7" in output.out
    assert [call.args[0].method for call in send.call_args_list] == [
        "POST", "POST", "GET", "POST",
    ]
    assert len(table_posts(send)) == 1
    assert_clean(send, output)
