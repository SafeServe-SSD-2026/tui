"""Terminal input and output without domain validation."""

import getpass
import sys
import warnings
from collections.abc import Iterable
from shutil import get_terminal_size
from textwrap import TextWrapper


class InputCancelled(Exception):
    """The user ended or interrupted terminal input."""


class PasswordInputUnavailable(Exception):
    """The terminal cannot hide password input."""


def read_text(prompt: str = "") -> str:
    """Read text exactly as entered."""
    try:
        return input(prompt)
    except (EOFError, KeyboardInterrupt) as error:
        raise InputCancelled("Input cancelled.") from error


def read_password(prompt: str = "Password: ") -> str:
    """Read a password only when hidden input is available."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return getpass.getpass(prompt)
    except getpass.GetPassWarning as error:
        raise PasswordInputUnavailable(
            "Hidden password input unavailable.",
        ) from error
    except (EOFError, KeyboardInterrupt) as error:
        raise InputCancelled("Input cancelled.") from error


def show_items(
    items: Iterable[object], empty_message: object = "No items available.",
) -> None:
    """Print each item in its original order."""
    shown = False
    for item in items:
        print(item)
        shown = True
    if not shown:
        print(empty_message)


def show_error(message: object) -> None:
    """Write an error message to stderr."""
    print(f"Error: {message}", file=sys.stderr)


def safe_text(value: object) -> str:
    """Escape nonprintable characters before displaying untrusted values."""
    return "".join(
        char if char.isprintable() else ascii(char)[1:-1]
        for char in str(value)
    )


def show_panel(title: str, lines: Iterable[str]) -> None:
    """Display a plain-text panel, wrapping content without truncation."""
    width = max(1, min(76, get_terminal_size((80, 24)).columns))
    framed = width >= 6
    inner = width - 4 if framed else width
    wrapper = TextWrapper(
        width=inner, replace_whitespace=False, drop_whitespace=False,
        break_on_hyphens=False,
    )
    border = "+" + "-" * (width - 2) + "+"
    if framed:
        print(border)
    for line in [title, "", *lines]:
        for part in wrapper.wrap(safe_text(line)) or [""]:
            print(f"| {part:<{inner}} |" if framed else part)
    if framed:
        print(border)


def show_records(
    title: str, records: list[list[str]], empty_message: str,
) -> None:
    """Show ordered resource cards and an explicit empty state."""
    lines = [f"Records: {len(records)} | Read-only", ""]
    for index, record in enumerate(records, 1):
        lines.extend([f"[{index}]", *record, ""])
    if not records:
        lines.extend([empty_message, ""])
    lines.append("Select this screen again to refresh.")
    print()
    show_panel(title.upper(), lines)


def show_workspace(role: str, choices: Iterable[str]) -> None:
    """Print the workspace using the current terminal dimensions."""
    from safeserve_tui.workspace import render_workspace

    size = get_terminal_size((80, 24))
    print(render_workspace(role, choices, size.columns, size.lines), end="")
