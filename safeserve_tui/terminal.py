"""Terminal input and output without domain validation."""

import getpass
import sys
import warnings
from collections.abc import Iterable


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
