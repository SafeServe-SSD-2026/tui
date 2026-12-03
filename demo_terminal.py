"""Small interactive demo of the terminal helpers."""

from safeserve_tui.terminal import (
    InputCancelled,
    PasswordInputUnavailable,
    read_password,
    read_text,
    show_error,
    show_items,
)


def main():
    try:
        name = read_text("Your name: ")
        read_password()
    except (InputCancelled, PasswordInputUnavailable) as error:
        show_error(str(error))
        return

    show_items([f"Hello, {name}!", "Password received securely."])
    show_items([])


if __name__ == "__main__":
    main()
