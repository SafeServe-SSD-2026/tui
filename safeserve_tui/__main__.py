"""Command-line entry point for SafeServe."""

import argparse
from collections.abc import Sequence

from safeserve_tui.app import run


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SafeServe terminal client")
    parser.add_argument(
        "--server", required=True, help="Backend HTTP(S) address",
    )
    arguments = parser.parse_args(argv)
    try:
        return run(arguments.server)
    except ValueError:
        parser.error("Invalid backend address.")


if __name__ == "__main__":
    raise SystemExit(main())
