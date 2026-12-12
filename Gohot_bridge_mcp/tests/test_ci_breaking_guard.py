"""CI breaking-change guard (PLAN §5.5 / §10 / §9.11).

Freezes the ten Godot 4.8 breaking APIs plus the two forbidden dock idioms as
zero-hit assertions over THIS repository's ``addons/**/*.gd``. Any future code
that reintroduces one of them fails CI immediately. The Godot 4.6+ dock path
must use ``EditorDock`` via ``ClassDB`` + ``call()`` behind a hex version guard.
"""

from pathlib import Path
from typing import List

import pytest

# tests/ lives at <repo>/tests, so parents[1] is the plugin root.
REPO_ROOT = Path(__file__).resolve().parents[1]
ADDONS_DIR = REPO_ROOT / "addons"

# The ten Godot 4.8 breaking APIs from the confirmed change plan.
BREAKING_APIS = [
    "codeLens",
    "colorPresentation",
    "foldingRange",
    "Dictionary[",
    "astc_format",
    "compress_from_channels",
    "orientation_changed",
    "GDScriptTextDocument",
    "_has_main_screen",
    "get_editor_main_screen",
]

# Forbidden dock idioms: no enum hardcoding, no legacy dock helper.
FORBIDDEN_DOCK = [
    "EditorDock.DOCK_SLOT_",
    "add_control_to_dock",
]


def _gd_files() -> List[Path]:
    """Every GDScript file under this repository's addons directory."""
    return sorted(ADDONS_DIR.rglob("*.gd"))


def _hits(token: str) -> List[str]:
    """Return ``file:line`` locations where *token* appears in addon GDScript."""
    found: List[str] = []
    for path in _gd_files():
        text = path.read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            if token in line:
                found.append(f"{path.relative_to(REPO_ROOT)}:{lineno}")
    return found


def test_addons_directory_exists() -> None:
    """The scan target must exist, otherwise zero hits would be meaningless."""
    assert ADDONS_DIR.is_dir(), f"addons directory missing at {ADDONS_DIR}"
    assert _gd_files(), "no .gd files found under addons/"


@pytest.mark.parametrize("token", BREAKING_APIS)
def test_godot_48_breaking_api_zero_hits(token: str) -> None:
    """Each of the ten breaking APIs must have zero occurrences in addons."""
    hits = _hits(token)
    assert not hits, f"breaking API {token!r} must not appear in addon GDScript: {hits}"


@pytest.mark.parametrize("token", FORBIDDEN_DOCK)
def test_forbidden_dock_idiom_zero_hits(token: str) -> None:
    """No hardcoded dock slot enum and no legacy add_control_to_dock call."""
    hits = _hits(token)
    assert not hits, f"forbidden dock idiom {token!r} must not appear: {hits}"


def test_editor_dock_adapter_uses_version_guard() -> None:
    """The 4.6+ dock path uses a hex guard + ClassDB, never a typed parse."""
    adapter = ADDONS_DIR / "godot_mcp" / "ui" / "editor_dock_adapter.gd"
    assert adapter.is_file(), f"missing {adapter}"
    text = adapter.read_text(encoding="utf-8")
    assert "0x040600" in text, "missing 4.6 hex version guard"
    assert 'Engine.get_version_info()' in text, "missing Engine.get_version_info()"
    assert 'ClassDB.instantiate("EditorDock")' in text, "must instantiate EditorDock via ClassDB"
    assert 'call("add_dock"' in text, "must register the dock via call()"
    assert 'call("remove_dock"' in text, "must remove the dock via call()"
    assert "default_slot" in text and "8" in text, "must configure default_slot=8"
    assert "available_layouts" in text and "5" in text, "must configure available_layouts=5"


def test_bottom_panel_fallback_is_present() -> None:
    """Below 4.6 the addon falls back to the bottom-panel API."""
    text = (ADDONS_DIR / "godot_mcp" / "ui" / "editor_dock_adapter.gd").read_text(encoding="utf-8")
    assert "add_control_to_bottom_panel" in text, "missing <4.6 bottom panel fallback"
