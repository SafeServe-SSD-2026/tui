"""Pure rendering for the authenticated SafeServe workspace."""

from collections.abc import Iterable

from safeserve_tui.terminal import safe_text


MIN_WIDTH = 80
MIN_HEIGHT = 24


def _role_label(role: str) -> str:
    return {
        "manager": "Manager",
        "waiter": "Waiter",
        "none": "No operational role",
        "unavailable": "Roles unavailable",
    }.get(role, "Authenticated")


def _section(label: str, entries: list[str]) -> list[str]:
    return [label, *[f"  {entry}" for entry in entries]]


def render_workspace(
    role: str, choices: Iterable[str], width: int, height: int,
) -> str:
    """Return a workspace frame from presentation data only."""
    width = max(1, width)
    height = max(1, height)
    choices = tuple(safe_text(choice) for choice in choices)
    groups = {"BROWSE": choices[2:5], "OPERATE": choices[5:8]}
    if len(choices) > 8:
        groups["ADMINISTRATION"] = choices[8:]
    lines = [
        "SAFESERVE / WORKSPACE",
        "=" * min(width, 31),
        f"ROLE      {_role_label(role)}",
    ]
    if role in ("none", "unavailable"):
        lines.append("No operational actions are available.")
    else:
        for label, entries in groups.items():
            if entries:
                lines.extend(_section(label, list(entries)))
    lines.extend(["SESSION", f"  {choices[0]}", f"  {choices[1]}"])
    lines.extend([
        "Enter a number. Ctrl+C or EOF exits.",
    ])
    if width < MIN_WIDTH or height < MIN_HEIGHT:
        lines.insert(4, f"Minimum terminal size: {MIN_WIDTH}x{MIN_HEIGHT}")
    return "\n".join(lines) + "\n"
