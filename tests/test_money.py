"""Exact euro presentation with integer-cent transport and simulated I/O."""

import json

import pytest

from safeserve_tui import app
from tests.test_app import io, resource_response, response
from tests.test_create_dish import dish_data, dish_posts
from tests.test_create_order import assert_clean
from tests.test_update_dish import dish_patches


INVALID = [
    "12", "12,5", "12.500", ".50", ",50", "12,", "12.",
    "1,234.50", "1.234,50", "1,234,50", "1.234.50", "1_000.00",
    "1 000,00", " 12,50", "12,50 ", "12,50€", "€12,50", "EUR12.50",
    "1e2", "1e2.00", "NaN", "Infinity", "+Infinity", "--1,00",
    "+-1.00", "١٢,٥٠", "１２.５０", "12.50\n", "\t12.50", "\x1b[31m",
    "12\x00.50", "12\u202e.50", "12.50\r", "private-token",
]


@pytest.mark.parametrize("text, cents, rendered", [
    ("12,50", 1250, "12,50 €"),
    ("12.50", 1250, "12,50 €"),
    ("-0,05", -5, "-0,05 €"),
    ("0,00", 0, "0,00 €"),
])
def test_exact_helpers(text, cents, rendered):
    assert app.parse_euros(text) == cents
    assert type(app.parse_euros(text)) is int
    assert app.format_cents(cents) == rendered




@pytest.mark.parametrize("value", [True])
def test_formatter_requires_exact_integer(value):
    with pytest.raises(TypeError):
        app.format_cents(value)


@pytest.mark.parametrize("action", ["9"])
@pytest.mark.parametrize("text, cents, rendered", [("0,00", 0, "0,00 €")])
def test_shell_euros_keep_integer_json(io, capsys, action, text,
                                       cents, rendered):
    reader, _, send = io
    fields = ["Soup", "APP"] if action == "8" else ["62", "", ""]
    tail = ["1", "1"] if action == "8" else ["", "1", "1"]
    reader.side_effect = ["user", action, *fields, text, *tail, EOFError]
    data = dish_data(price=cents)
    send.side_effect = [response(), resource_response(
        data, 201 if action == "8" else 200,
    ), response()]
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    requests = dish_posts(send) if action == "8" else dish_patches(send)
    assert len(requests) == 1
    request = requests[0]
    assert request.method == ("POST" if action == "8" else "PATCH")
    assert request.url == (
        "https://backend.example/api/v1/restaurant/dishes/"
        + ("" if action == "8" else "62/")
    )
    payload = json.loads(request.body)
    expected = {"name": "Soup", "category": "APP", "price": cents,
                "available": True} if action == "8" else {"price": cents}
    assert payload == expected and type(payload["price"]) is int
    assert output.out.count(rendered) == (1 if action == "8" else 2)
    assert "EUR" in reader.call_args_list[4 if action == "8" else 5].args[0]
    assert "12,50" in reader.call_args_list[
        4 if action == "8" else 5
    ].args[0]
    assert send.call_count == 3 and output.err == ""
    assert_clean(send, output)


@pytest.mark.parametrize("action", ["8"])
@pytest.mark.parametrize("ending", [""])
def test_invalid_prices_only_repeat_price_without_writes(
    io, capsys, action, ending,
):
    reader, _, send = io
    fields = ["Soup", "APP"] if action == "8" else ["62", "", ""]
    tail = ["1"] if action == "8" else ["", "1"]
    stop = ending if ending == "" else ending("private-token")
    answers = iter(["user", action, *fields, *INVALID, stop, *tail])

    def read(prompt):
        if prompt.startswith("Price"):
            assert send.call_count == 1
        value = next(answers)
        if isinstance(value, BaseException):
            raise value
        return value

    reader.side_effect = read
    assert app.run("https://backend.example") == 0
    output = capsys.readouterr()
    prompts = [call.args[0] for call in reader.call_args_list]
    assert sum(p.startswith("Price") for p in prompts) == len(INVALID) + 1
    assert prompts.count("Name: ") == 1
    assert prompts.count("Category code: ") == 1
    assert output.err.count("Enter EUR") == len(INVALID)
    assert send.call_count == 2
    assert not dish_posts(send) and not dish_patches(send)
    assert_clean(send, output)






