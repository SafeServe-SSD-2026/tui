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


@pytest.mark.parametrize("table_id, number", [
    (91, 7), (0, 0), (-1, -2), (10**30, 10**31),
])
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


@pytest.mark.parametrize("table_id, number", [
    (91, 7), (0, 0), (-1, -2), (10**20, 10**21),
])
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


@pytest.mark.parametrize("inputs", [[""], ["91", ""], ["91", "7", "0"]])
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


def test_invalid_input_repeats_same_field_or_confirmation(io, capsys):
    reader, _, send = io
    answers = iter(["user", "12", "bad", "1.5", "91", " ", "x", "0",
                    "", "2", "bad", "1", "1"])

    def read(prompt):
        if prompt in ("Table ID: ", "New table number: "):
            assert send.call_count == 1
        return next(answers)

    reader.side_effect = read
    send.side_effect = [response(), resource_response({
        "id": 91, "number": 0,
    }), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    prompts = [call.args[0] for call in reader.call_args_list]
    assert prompts.count("Table ID: ") == 3
    assert prompts.count("New table number: ") == 3
    assert output.err.count("Enter an integer") == 4
    assert output.err.count("Invalid choice") == 3
    assert output.out.count("1) Apply changes") == 4
    assert len(table_patches(send)) == 1 and send.call_count == 3
    assert json.loads(table_patches(send)[0].body) == {"number": 0}
    assert "Table updated." in output.out
    assert_clean(send, output)


@pytest.mark.parametrize("status, message", [
    (400, "Request rejected"), (401, "Authentication required"),
    (403, "Access denied"), (404, "Request rejected"),
    (500, "Outcome unconfirmed"), (503, "Outcome unconfirmed"),
])
def test_rejections_preserve_session_contract(io, capsys, status, message):
    reader, password, send = io
    reader.side_effect = ["user", "12", "91", "7", "1"] + (
        ["user", "1"] if status == 401 else ["1"]
    )
    send.side_effect = [response(), resource_response({
        "number": ["A table with this number already exists."],
        "detail": "private-password private-token\x1b internal host",
    }, status)] + ([response(), response()] if status == 401
                  else [response()])
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert message in output.err
    assert "Table updated." not in output.out
    assert len(table_patches(send)) == 1
    assert password.call_count == (2 if status == 401 else 1)
    assert ("Authorization" in send.call_args_list[2].args[0].headers) == (
        status != 401
    )
    assert ("Outcome unconfirmed" in output.err) == (status >= 500)
    if status >= 500:
        assert "3) Tables before trying again" in output.err
    assert_clean(send, output)


@pytest.mark.parametrize("stage", [0, 1, 2])
@pytest.mark.parametrize("problem", [EOFError, KeyboardInterrupt])
def test_interrupted_input_does_not_send_or_warn(io, capsys, stage, problem):
    reader, _, send = io
    reader.side_effect = ["user", "12", *["91", "7"][:stage],
                          problem("private-token")]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Session ended" in output.out
    assert "Outcome unconfirmed" not in output.err
    assert not table_patches(send) and send.call_count == 2
    assert_clean(send, output)


@pytest.mark.parametrize("failure", [
    requests.Timeout, requests.ConnectionError, KeyboardInterrupt,
])
def test_interrupted_or_failed_patch_warns_without_retry(io, capsys, failure):
    reader, _, send = io
    reader.side_effect = ["user", "12", "91", "7", "1"] + (
        [] if failure is KeyboardInterrupt else ["3", "1"]
    )

    def transmit(request, **kwargs):
        assert "Cookie" not in request.headers
        if request.method == "PATCH":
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
    assert "Table updated." not in output.out
    assert len(table_patches(send)) == 1
    assert ("Session ended" in output.out) == (failure is KeyboardInterrupt)
    assert ("No tables available." in output.out) == (
        failure is not KeyboardInterrupt
    )
    assert send.call_args.args[0].url.endswith("/auth/logout/")
    assert_clean(send, output)


# Adversarial cases added after the initial end-to-end implementation passed.

@pytest.mark.parametrize("table_id, number, data", [
    (1, 7, {"id": True, "number": 7}),
    (0, 7, {"id": False, "number": 7}),
    (91, 1, {"id": 91, "number": True}),
    (91, 0, {"id": 91, "number": False}),
    (91, 7, {"id": 91.0, "number": 7}),
    (91, 7, {"id": 91, "number": 7.0}),
])
def test_equal_values_with_wrong_types_cannot_confirm(
    transport, table_id, number, data,
):
    client, send = transport
    send.return_value = resource_response(data)
    with pytest.raises(InvalidResponseError):
        client.update_table(table_id, number)
    send.assert_called_once()


@pytest.mark.parametrize("field", ["id", "number"])
@pytest.mark.parametrize("defect", [
    "missing", None, False, True, 2.0, "2", [], {}, "private-token\x1b",
])
def test_invalid_fields_never_confirm(io, capsys, field, defect):
    data = {"id": 91, "number": 7}
    if defect == "missing":
        del data[field]
    else:
        data[field] = defect
    reader, _, send = io
    reader.side_effect = ["user", "12", "91", "7", "1", "1"]
    send.side_effect = [response(), resource_response(data), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Incompatible server response" in output.err
    assert "Outcome unconfirmed" in output.err
    assert "3) Tables before trying again" in output.err
    assert "Table updated." not in output.out
    assert "TABLE UPDATED" not in output.out
    assert "Table number:" not in output.out
    assert len(table_patches(send)) == 1 and send.call_count == 3
    assert output.out.count("0) Logout") == 2
    assert_clean(send, output)


@pytest.mark.parametrize("data", [
    None, [], {}, "private-token\x1b", True, 91,
    {"id": 91}, {"number": 7}, {"id": False, "number": 7},
    {"id": 91, "number": True},
])
def test_invalid_objects_raise_specific_error(transport, data):
    client, send = transport
    send.return_value = resource_response(data)
    with pytest.raises(InvalidResponseError):
        client.update_table(91, 7)
    send.assert_called_once()


@pytest.mark.parametrize("table_id, number", [
    (7, 7), (91, 91), (7, 91),
])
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


@pytest.mark.parametrize("status", [
    100, 201, 202, 204, 206, 301, 302, 307, 308,
])
def test_unexpected_status_never_parses_or_confirms(io, capsys, status):
    reader, _, send = io
    reader.side_effect = ["user", "12", "91", "7", "1", "1"]
    reply = resource_response({"id": 91, "number": 7}, status)
    reply.json = Mock(side_effect=AssertionError("Unexpected body parsing"))
    send.side_effect = [response(), reply, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "3) Tables before trying again" in output.err
    assert "Table updated." not in output.out
    assert len(table_patches(send)) == 1 and send.call_count == 3
    reply.json.assert_not_called()
    assert_clean(send, output)


def test_invalid_json_never_confirms(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "12", "91", "7", "1", "1"]
    reply = resource_response(None)
    reply._content = b"private-token <html>private-password</html>"
    send.side_effect = [response(), reply, response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Outcome unconfirmed" in output.err
    assert "3) Tables before trying again" in output.err
    assert "Table updated." not in output.out
    assert len(table_patches(send)) == 1
    assert_clean(send, output)


def test_extra_fields_and_controls_are_not_displayed(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "12", "91", "7", "1", "1"]
    controls = "".join(map(chr, [*range(32), *range(127, 160),
                                0x2028, 0x2029, 0x202e, 0x2066, 0xfeff]))
    send.side_effect = [response(), resource_response({
        "id": 91, "number": 7, "seats": "unexpected-capacity",
        "extra": "private-password private-token" + controls,
    }), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Table ID: 91" in output.out
    assert "Table number: 7" in output.out
    assert "Table ID: 7" not in output.out
    assert "Table number: 91" not in output.out
    assert "unexpected-capacity" not in output.out
    assert "extra:" not in output.out
    assert all(char.isprintable() or char == "\n" for char in output.out)
    assert output.err == ""
    assert len(table_patches(send)) == 1
    assert_clean(send, output)


@pytest.mark.parametrize("failure", ["duplicate", "out of range", 403, 404,
                                    422, 503, "bad response", "timeout"])
def test_refusal_then_explicit_attempt_keeps_requested_number(
    io, capsys, failure,
):
    reader, password, send = io
    reader.side_effect = ["user", "12", "91", "7", "1", "3",
                          "12", "91", "7", "1", "1"]
    if failure in ("duplicate", "out of range"):
        failed = resource_response({"number": [failure]}, 400)
    elif failure == "bad response":
        failed = resource_response({"id": 91, "number": 8})
    elif failure == "timeout":
        failed = requests.Timeout("private-token private-password")
    else:
        failed = resource_response({}, failure)
    send.side_effect = [response(), failed, resource_response([]),
                        resource_response({"id": 91, "number": 7}),
                        response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.out.count("Table updated.") == 1
    assert "Table ID: 91" in output.out and "Table number: 7" in output.out
    assert [json.loads(request.body) for request in table_patches(send)] == [
        {"number": 7}, {"number": 7},
    ]
    assert all(request.url.endswith("/tables/91/")
               for request in table_patches(send))
    assert [call.args[0].method for call in send.call_args_list] == [
        "POST", "PATCH", "GET", "PATCH", "POST",
    ]
    assert "No tables available." in output.out
    assert password.call_count == 1 and output.err
    assert "alternative" not in output.out.lower()
    assert "try table" not in output.out.lower()
    assert_clean(send, output)


def test_rejection_hides_secrets_and_terminal_controls(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "12", "91", "7", "1", "1"]
    send.side_effect = [response(), resource_response({
        "number": ["duplicate", "private-password", "private-token",
                   "\x1b[31m", "bad\nline", "\u202e"],
        "private-token": ["reflected token"],
        "detail": "private-token internal host",
    }, 400), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Request rejected" in output.err
    assert "Table updated." not in output.out
    assert "duplicate" not in output.out + output.err
    assert all(char.isprintable() or char == "\n"
               for char in output.out + output.err)
    assert len(table_patches(send)) == 1
    assert_clean(send, output)


def test_timeout_after_acceptance_requires_reload_without_second_patch(
    io, capsys,
):
    reader, _, send = io
    reader.side_effect = ["user", "12", "91", "7", "1", "3", "1"]
    accepted = []

    def transmit(request, **kwargs):
        if request.method == "PATCH":
            assert not accepted
            accepted.append({"id": 91, **json.loads(request.body)})
            raise requests.Timeout("private-token private-password")
        if request.method == "GET":
            assert len(accepted) == 1
            return resource_response(accepted)
        return response()

    send.side_effect = transmit
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert accepted == [{"id": 91, "number": 7}]
    assert "Table updated." not in output.out
    assert "3) Tables before trying again" in output.err
    assert "id:        91" in output.out
    assert "number:    7" in output.out
    assert [call.args[0].method for call in send.call_args_list] == [
        "POST", "PATCH", "GET", "POST",
    ]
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


def test_logout_does_not_retain_table_update_inputs(io, capsys):
    reader, password, send = io
    reader.side_effect = ["user", "12", "91", "7", "1", "0", "user",
                          "12", "", "1"]
    send.side_effect = [response(), resource_response({
        "id": 91, "number": 7,
    }), response(), response(), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert password.call_count == 2
    assert [call.args[0] for call in reader.call_args_list].count(
        "Table ID: ",
    ) == 2
    assert len(table_patches(send)) == 1
    assert "Table update cancelled." in output.out
    assert output.err == ""
    assert_clean(send, output)
