"""Resource reads through the real request preparation and mocked network."""

import json
from unittest.mock import Mock

import pytest
import requests

from safeserve_tui.api import ApiClient, ApiError


def response(data, status=200):
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps(data).encode()
    return result


@pytest.fixture
def transport(monkeypatch):
    send = Mock(return_value=response({"key": "test-token"}))
    monkeypatch.setattr(requests.Session, "send", send)
    client = ApiClient("https://backend.example/")
    client.login("user", "secret")
    send.reset_mock()
    return client, send


def test_list_dishes_preserves_data_and_sends_token_without_payload(transport):
    client, send = transport
    data = [
        {"id": 1, "name": "  Caffè  ", "price": -1,
         "category": "future", "available": False},
        {"id": 2, "name": "", "price": "001", "available": True},
    ]
    send.return_value = response(data)
    assert client.list_dishes() == data
    send.assert_called_once()
    request = send.call_args.args[0]
    assert request.method == "GET"
    assert request.url == "https://backend.example/api/v1/restaurant/dishes/"
    assert request.headers["Authorization"] == "Token test-token"
    assert request.body is None


def test_list_tables_preserves_data_and_sends_token_without_payload(transport):
    client, send = transport
    data = [{"id": 1, "number": " 01 "}, {"id": 2, "number": 0}]
    send.return_value = response(data)
    assert client.list_tables() == data
    send.assert_called_once()
    request = send.call_args.args[0]
    assert request.method == "GET"
    assert request.url == "https://backend.example/api/v1/restaurant/tables/"
    assert request.headers["Authorization"] == "Token test-token"
    assert request.body is None


def test_list_orders_preserves_data_and_sends_token_without_payload(transport):
    client, send = transport
    data = [
        {"id": 9, "table": -2, "seats": 0, "total": -3, "items": [
            {"id": 8, "order": 77, "dish": 6, "dish_name": "  Caffè  ",
             "quantity": -4, "extra": "preserved"},
            {"id": 1, "order": 0, "dish": 2, "dish_name": "",
             "quantity": 0},
        ], "extra": {"unchanged": True}},
        {"id": 0, "table": 3, "seats": 1, "items": [], "total": 0},
    ]
    send.return_value = response(data)
    assert client.list_orders() == data
    send.assert_called_once()
    request = send.call_args.args[0]
    assert request.method == "GET"
    assert request.url == "https://backend.example/api/v1/restaurant/orders/"
    assert request.headers["Authorization"] == "Token test-token"
    assert request.body is None








# Stress tests: untrusted response shapes and transport failures.

@pytest.mark.parametrize("method", ["list_dishes"])
@pytest.mark.parametrize("data", [[{"id": 1}, "private-value"]])
def test_stress_incompatible_resource_shapes_are_generic(
    transport, method, data,
):
    client, send = transport
    send.return_value = response(data)
    with pytest.raises(ApiError, match="Invalid server response") as caught:
        getattr(client, method)()
    assert "private-value" not in str(caught.value)






