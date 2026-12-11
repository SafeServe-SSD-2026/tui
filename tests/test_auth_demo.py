"""Demo flow checks without a running backend."""

import importlib
from unittest.mock import Mock

import requests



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







