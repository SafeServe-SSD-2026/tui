"""Deterministic workspace rendering tests."""

from safeserve_tui.workspace import render_workspace


MANAGER = tuple([
    "0) Logout", "1) Exit", "2) Dishes", "3) Tables", "4) Orders",
    "5) Open order", "6) Add dish to order", "7) Update item quantity",
    "8) Create dish", "9) Update dish", "10) Delete dish",
    "11) Create table", "12) Update table", "13) Delete table",
    "14) Delete order",
])
WAITER = MANAGER[:8]
SESSION = ("0) Logout", "1) Exit")


def test_manager_workspace_is_grouped_and_fits_80x24():
    rendered = render_workspace("manager", MANAGER, 80, 24)
    lines = rendered.splitlines()
    assert len(lines) <= 24
    assert all(len(line) <= 80 for line in lines)
    assert "SAFESERVE / WORKSPACE" in rendered
    assert "ROLE      Manager" in rendered
    assert "BROWSE" in rendered and "OPERATE" in rendered
    assert "ADMINISTRATION" in rendered
    assert "0) Logout" in rendered and "14) Delete order" in rendered
    assert "Enter a number" in rendered


def test_waiter_workspace_keeps_zero_to_seven_and_role():
    rendered = render_workspace("waiter", WAITER, 120, 40)
    assert "ROLE      Waiter" in rendered
    assert "7) Update item quantity" in rendered
    assert "8) Create dish" not in rendered
    assert "ADMINISTRATION" not in rendered


def test_empty_and_unavailable_roles_show_only_session_actions():
    empty = render_workspace("none", SESSION, 80, 24)
    unavailable = render_workspace("unavailable", SESSION, 80, 24)
    assert "No operational role" in empty
    assert "Roles unavailable" in unavailable
    for rendered in (empty, unavailable):
        assert "0) Logout" in rendered and "1) Exit" in rendered
        assert "2) Dishes" not in rendered


def test_small_workspace_declares_minimum_without_dropping_actions():
    rendered = render_workspace("waiter", WAITER, 40, 10)
    assert "Minimum terminal size: 80x24" in rendered
    assert "7) Update item quantity" in rendered


def test_workspace_preserves_unicode_and_control_safe_text():
    rendered = render_workspace("waiter", ("0) Logout", "1) Exit", "2) Café مرحبا"),
                                80, 24)
    assert "Café مرحبا" in rendered
    assert "\x1b" not in rendered
