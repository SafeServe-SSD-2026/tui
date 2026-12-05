"""Application flows with only terminal input and network I/O simulated."""

import json
from unittest.mock import Mock

import pytest
import requests

from safeserve_tui import app


def response(status=200):
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps({"key": "private-token"}).encode()
    return result


@pytest.fixture
def io(monkeypatch):
    reader = Mock(side_effect=["user", "1"])
    password = Mock(return_value="private-password")
    send = Mock(return_value=response())
    send.sessions = []

    def transmit(session, request, **kwargs):
        send.sessions.append(session)
        return send(request, **kwargs)

    monkeypatch.setattr("builtins.input", reader)
    monkeypatch.setattr("getpass.getpass", password)
    monkeypatch.setattr(requests.Session, "send", transmit)
    return reader, password, send


def test_login_and_exit_use_real_client_and_menu(io, capsys):
    _, password, send = io
    assert app.run("https://backend.example") == 0
    assert [call.args[0].url.rsplit("/", 2)[-2] for call in send.call_args_list] == [
        "login", "logout",
    ]
    assert send.call_args.args[0].headers["Authorization"] == "Token private-token"
    password.assert_called_once_with("Password: ")
    output = capsys.readouterr()
    assert "0) Logout" in output.out and "1) Exit" in output.out
    assert "private-password" not in output.out + output.err
    assert "private-token" not in output.out + output.err


def test_failed_login_can_retry(io, capsys):
    reader, _, send = io
    reader.side_effect = ["wrong", "user", "1"]
    send.side_effect = [response(400), response(), response()]
    assert app.run("https://backend.example") == 0
    assert send.call_count == 3
    assert "Login failed" in capsys.readouterr().err


def test_logout_returns_to_login(io):
    reader, password, send = io
    reader.side_effect = ["user", "0", "user", "1"]
    assert app.run("https://backend.example") == 0
    assert password.call_count == 2 and send.call_count == 4


def test_invalid_choice_repeats_menu(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", "invalid", "-1", "1"]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.out.count("0) Logout") == 3
    assert output.err.count("Invalid choice") == 2
    assert send.call_count == 2


@pytest.mark.parametrize("problem", [EOFError, KeyboardInterrupt])
def test_input_interruption_attempts_logout(io, problem):
    reader, _, send = io
    reader.side_effect = ["user", problem()]
    assert app.run("https://backend.example") == 0
    assert send.call_count == 2


def test_unavailable_password_input_terminates(io, capsys):
    import getpass
    import warnings

    def unavailable(*args, **kwargs):
        warnings.warn("Cannot hide input", getpass.GetPassWarning)

    _, password, send = io
    password.side_effect = unavailable
    assert app.run("https://backend.example") == 1
    send.assert_not_called()
    assert "Hidden password input unavailable" in capsys.readouterr().err


@pytest.mark.parametrize("arguments", [[], ["--server"], ["--server", "ftp://bad"],
                                       ["--unknown"]])
def test_invalid_cli_arguments_terminate_without_traceback(arguments):
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, "-m", "safeserve_tui", *arguments],
        input="", text=True, capture_output=True, timeout=10,
    )
    assert result.returncode == 2
    assert result.stderr and "Traceback" not in result.stderr


def test_cli_server_argument_runs_application(io):
    from safeserve_tui.__main__ import main

    assert main(["--server", "https://backend.example"]) == 0
    assert io[2].call_count == 2


@pytest.mark.parametrize("status, message", [
    (503, "Service unavailable"),
    (400, "Request rejected"),
    (401, "Request rejected"),
    (403, "Request rejected"),
])
def test_login_failure_distinguishes_service_from_rejection(
    io, capsys, status, message,
):
    reader, _, send = io
    reader.side_effect = ["user", "user", "1"]
    send.side_effect = [response(status), response(), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert message in output.err
    assert "credentials" not in output.err.lower()
    assert output.out.count("0) Logout") == 1
    assert "Authorization" not in send.call_args_list[1].args[0].headers
    assert send.call_args.args[0].headers["Authorization"] == "Token private-token"


# Stress tests: repeated failures, interrupted input, and cleanup errors.

def test_repeated_login_and_navigation_errors_do_not_expose_secrets(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user"] * 4 + ["x", "999", "", "1"]
    send.side_effect = [response(400)] * 3 + [response(), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert output.err.count("Login failed") == 3
    assert output.err.count("Invalid choice") == 3
    assert "private-password" not in output.out + output.err
    assert "private-token" not in output.out + output.err


@pytest.mark.parametrize("stage", ["username", "password"])
@pytest.mark.parametrize("problem", [EOFError, KeyboardInterrupt])
def test_stress_interrupted_credentials_never_contact_network(io, stage, problem):
    reader, password, send = io
    if stage == "username":
        reader.side_effect = problem()
    else:
        password.side_effect = problem()
    assert app.run("https://backend.example") == 0
    send.assert_not_called()


def test_unreachable_server_allows_cancellation(io, capsys):
    reader, _, send = io
    reader.side_effect = ["user", EOFError()]
    send.side_effect = requests.ConnectionError("private-password private-token")
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Login failed" in output.err
    assert "private-password" not in output.err and "private-token" not in output.err


@pytest.mark.parametrize("choice", ["0", "1"])
@pytest.mark.parametrize("problem", [requests.Timeout("private-token"), KeyboardInterrupt()])
def test_stress_logout_failure_never_restores_token(io, capsys, choice, problem):
    reader, _, send = io
    reader.side_effect = ["user", choice, EOFError()]
    send.side_effect = [response(), problem]
    result = app.run("https://backend.example")
    assert result in (0, 1)
    assert send.call_count == 2
    output = capsys.readouterr()
    assert "private-token" not in output.out + output.err
    assert "Traceback" not in output.err
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies


@pytest.mark.parametrize("failure", [
    requests.Timeout("private-password private-token\x1b[31m"),
    requests.ConnectionError("private-password private-token\ninternal host"),
    400, 401, 403, 503,
])
def test_stress_hostile_login_failure_then_success(io, capsys, failure):
    reader, _, send = io
    reader.side_effect = ["user", "user", "0", EOFError()]
    if isinstance(failure, int):
        failed = response(failure)
        failed._content = json.dumps({
            "detail": "private-password private-token\x1b[31m\ninternal host",
        }).encode()
    else:
        failed = failure
    send.side_effect = [failed, response(), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    unavailable = not isinstance(failure, int) or failure == 503
    expected = "Service unavailable" if unavailable else "Request rejected"
    assert expected in output.err
    assert output.out.count("0) Logout") == 1
    assert "Session ended" in output.out
    for forbidden in ("private-password", "private-token", "\x1b", "internal host"):
        assert forbidden not in output.out + output.err
    assert "Authorization" not in send.call_args_list[1].args[0].headers
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies


def test_stress_interrupted_login_request_clears_cookies(io, capsys):
    _, _, send = io

    def interrupted(*args, **kwargs):
        send.sessions[-1].cookies.set("sessionid", "private-cookie")
        raise KeyboardInterrupt

    send.side_effect = interrupted
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    assert "Session ended" in output.out
    assert "private-cookie" not in output.out + output.err
    assert not send.sessions[-1].headers.get("Authorization")
    assert not send.sessions[-1].cookies
