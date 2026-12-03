"""Demo flow checks without a running backend."""

import importlib
from unittest.mock import Mock

import pytest
import requests

from safeserve_tui.api import ApiError


def test_demo_logs_in_checks_access_and_logs_out(monkeypatch, capsys):
    demo = importlib.import_module("auth_demo")
    monkeypatch.setattr(demo, "read_text", Mock(return_value=" demo "))
    monkeypatch.setattr(demo, "read_password", Mock(return_value="private-password"))
    request = Mock()
    response = request.return_value
    response.status_code = 200
    response.json.side_effect = [{"key": "private-token"}, {}, [], {}]
    monkeypatch.setattr(requests.Session, "request", request)
    assert demo.main() == 0
    assert [call.args[0] for call in request.call_args_list] == [
        "POST", "GET", "GET", "POST",
    ]
    assert request.call_args_list[0].kwargs["json"] == {
        "username": " demo ", "password": "private-password",
    }
    output = capsys.readouterr()
    assert "private-password" not in output.out + output.err
    assert "private-token" not in output.out + output.err
    assert "Local authentication after logout: False" in output.out
    assert "+------------------------------------------+" in output.out
    assert "SAFESERVE | Authentication demo" in output.out
    assert output.out.index("[1/3] Sign in") < output.out.index("[2/3] Check access")
    assert output.out.index("[2/3] Check access") < output.out.index("[3/3] Sign out")


# Stress tests: interruption and remote failures must still attempt logout.

@pytest.mark.parametrize("problem", [ApiError("Request rejected."), KeyboardInterrupt()])
def test_demo_cleans_up_after_protected_request_failure(monkeypatch, problem):
    demo = importlib.import_module("auth_demo")
    monkeypatch.setattr(demo, "read_text", Mock(return_value="demo"))
    monkeypatch.setattr(demo, "read_password", Mock(return_value="private-password"))
    request = Mock()
    response = Mock(status_code=200)
    response.json.return_value = {"key": "private-token"}
    request.side_effect = [response, problem, response]
    monkeypatch.setattr(requests.Session, "request", request)
    assert demo.main() == 1
    assert request.call_args.args[1].endswith("/api/v1/auth/logout/")


def test_demo_reports_logout_failure_without_showing_secrets(monkeypatch, capsys):
    demo = importlib.import_module("auth_demo")
    monkeypatch.setattr(demo, "read_text", Mock(return_value="demo"))
    monkeypatch.setattr(demo, "read_password", Mock(return_value="private-password"))
    response = Mock(status_code=200)
    response.json.return_value = {"key": "private-token"}
    request = Mock(side_effect=[
        response, response, response,
        requests.ConnectionError("private-token private-password"),
    ])
    monkeypatch.setattr(requests.Session, "request", request)
    assert demo.main() == 1
    output = capsys.readouterr()
    assert "Remote logout failed" in output.err
    assert "Local authentication after logout: False" in output.out
    assert "private-token" not in output.out + output.err
    assert "private-password" not in output.out + output.err


def test_demo_import_has_no_interaction(monkeypatch, capsys):
    request = Mock(side_effect=AssertionError("Unexpected HTTP call"))
    monkeypatch.setattr(requests.Session, "request", request)
    reader = Mock(side_effect=AssertionError("Unexpected input"))
    monkeypatch.setattr("builtins.input", reader)
    monkeypatch.setattr("getpass.getpass", reader)
    importlib.reload(importlib.import_module("auth_demo"))
    request.assert_not_called()
    reader.assert_not_called()
    output = capsys.readouterr()
    assert output.out == output.err == ""


def test_ascii_layout_and_cancellation_before_password(monkeypatch, capsys):
    demo = importlib.import_module("auth_demo")
    monkeypatch.setattr(demo, "read_text", Mock(side_effect=demo.InputCancelled()))
    password = Mock()
    monkeypatch.setattr(demo, "read_password", password)
    request = Mock()
    monkeypatch.setattr(requests.Session, "request", request)
    assert demo.main() == 1
    request.assert_not_called()
    password.assert_not_called()
    output = capsys.readouterr()
    assert output.out.isascii()
    assert "\x1b" not in output.out + output.err
    assert [len(line) for line in output.out.splitlines()[:3]] == [44, 44, 44]
    assert "Local authentication after logout: False" in output.out
