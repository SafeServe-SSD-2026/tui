"""Terminal input is collected without business validation."""

import getpass
from unittest.mock import Mock

import pytest

from safeserve_tui.terminal import InputCancelled, read_password, read_text, show_items


@pytest.mark.parametrize("value", [" caffè "])
def test_text_is_returned_unchanged(value, scripted_input):
    reader = scripted_input([value])
    assert read_text("Value: ") == value
    reader.assert_called_once_with("Value: ")


def test_password_uses_hidden_input_without_normalizing(monkeypatch, capsys):
    hidden = Mock(return_value=" secret ")
    monkeypatch.setattr(getpass, "getpass", hidden)
    assert read_password() == " secret "
    hidden.assert_called_once_with("Password: ")
    output = capsys.readouterr()
    assert output.out == output.err == ""




@pytest.mark.parametrize("interruption", [EOFError])
@pytest.mark.parametrize("reader", [read_text, read_password])
def test_interruption_cancels_input(interruption, reader, monkeypatch):
    interrupted = Mock(side_effect=interruption)
    monkeypatch.setattr("builtins.input", interrupted)
    monkeypatch.setattr(getpass, "getpass", interrupted)
    with pytest.raises(InputCancelled):
        reader()


@pytest.mark.parametrize("items, expected", [
    ([], "No items available.\n"),
    (["Table 1", "Table 2"], "Table 1\nTable 2\n"),
])
def test_items_are_displayed(items, expected, capsys):
    show_items(items)
    assert capsys.readouterr().out == expected













def test_resource_cards_include_count_and_empty_state(capsys):
    from safeserve_tui import terminal

    terminal.show_records("Tables", [["id:        9", "number:    7"],
                                    ["id:        0", "number:    2"]],
                          "No tables available.")
    output = capsys.readouterr().out
    assert "TABLES" in output and "Records: 2" in output
    assert output.index("id:        9") < output.index("id:        0")
    assert "Select this screen again to refresh." in output
    terminal.show_records("Tables", [], "No tables available.")
    output = capsys.readouterr().out
    assert "Records: 0" in output and "No tables available." in output



@pytest.mark.parametrize("columns", [1, 6])
def test_tiny_panels_escape_controls_without_losing_text(
    monkeypatch, capsys, columns,
):
    import os
    from safeserve_tui import terminal

    monkeypatch.setattr(terminal, "get_terminal_size",
                        Mock(return_value=os.terminal_size((columns, 24))))
    terminal.show_panel("T", iter(["\x1b[31m\r\n\u202e", "", "x" * 80]))
    lines = capsys.readouterr().out.splitlines()
    assert all(len(line) <= max(1, columns) for line in lines)
    assert sum(line.count("x") for line in lines) == 81
    assert all(char.isprintable() or char == "\n"
               for char in "\n".join(lines))


def test_panel_preserves_spaces_in_values(monkeypatch, capsys):
    import os
    from safeserve_tui import terminal

    monkeypatch.setattr(terminal, "get_terminal_size",
                        Mock(return_value=os.terminal_size((20, 24))))
    value = "  A  " * 20
    terminal.show_panel("T", [value])
    lines = capsys.readouterr().out.splitlines()[3:-1]
    assert sum(line.count("A") for line in lines) == 20
    assert lines[0].startswith("|   A    A")
