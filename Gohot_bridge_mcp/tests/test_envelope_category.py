"""Envelope + error.category contract tests (D13/D14/Q7).

Pins the shared ``{ok, data, error}`` envelope, the backward-compatible
top-level fields, the 17-code -> four-category mapping and the 5 public exit
codes -> four-category mapping. Code values never change; only categories are
derived.
"""

import pytest

from server import errors as E
from server.errors import GodotError
from server.registry import build_annotations, normalize_result

# The documented stable protocol codes (values must not change).
DOCUMENTED_CODES = {
    -32700, -32600, -32601, -32602, -32603,
    1001, 1002, 1003, 1004, 1005, 1006, 1007,
    1008, 1009, 1010, 1011, 1012, 1013, 1014,
}

FOUR_CATEGORIES = {"environment", "version", "operation", "parse"}


# ------------------------------------------------------------------ envelope


def test_normalise_dict_preserves_top_level_fields_and_adds_data() -> None:
    """Success adds ``data`` as an alias while every original field survives."""
    result = normalize_result({"pong": True, "protocol": "2.0"})
    assert result["ok"] is True
    assert result["pong"] is True
    assert result["protocol"] == "2.0"
    assert result["error"] is None
    assert result["data"] == {"pong": True, "protocol": "2.0"}


def test_normalise_dict_keeps_supplied_envelope_keys() -> None:
    """When a tool already supplies data/error those values are not overwritten."""
    result = normalize_result({"ok": True, "data": {"x": 1}, "error": None, "extra": 2})
    assert result["data"] == {"x": 1}
    assert result["extra"] == 2


def test_normalise_list_and_scalar_and_none() -> None:
    """Non-dict results are wrapped without dropping the original."""
    listed = normalize_result([1, 2, 3])
    assert listed["ok"] is True and listed["items"] == [1, 2, 3]
    scalar = normalize_result("hello")
    assert scalar["data"] == "hello" and scalar["result"] == "hello"
    empty = normalize_result(None)
    assert empty == {"ok": True, "data": None, "error": None}


def test_error_to_dict_is_a_failure_envelope() -> None:
    """GodotError.to_dict() yields ok:false, data:null and a categorised error."""
    payload = GodotError(E.NODE_NOT_FOUND, "missing", "check path", {"path": "Ghost"}).to_dict()
    assert set(payload) >= {"ok", "data", "error"}
    assert payload["ok"] is False
    assert payload["data"] is None
    error = payload["error"]
    assert error["code"] == 1002
    assert error["category"] == "operation"
    assert error["context"] == {"path": "Ghost"}


def test_every_envelope_has_the_three_keys() -> None:
    """Both success and failure envelopes carry ok/data/error."""
    for payload in (normalize_result({"x": 1}), GodotError(1010, "t").to_dict()):
        assert "ok" in payload and "data" in payload and "error" in payload


# ------------------------------------------------------------------ category


def test_all_documented_codes_have_a_category() -> None:
    """Every one of the stable codes maps to one of the four categories."""
    missing = DOCUMENTED_CODES - set(E.CODE_CATEGORY)
    assert not missing, f"codes without a category: {sorted(missing)}"
    for code in DOCUMENTED_CODES:
        assert E.category_for_code(code) in FOUR_CATEGORIES


def test_specific_category_mappings() -> None:
    """Pin the semantically important code -> category decisions (Q7 included)."""
    assert E.category_for_code(-32700) == "parse"
    assert E.category_for_code(-32602) == "parse"
    assert E.category_for_code(1005) == "parse"
    assert E.category_for_code(1014) == "version"
    assert E.category_for_code(1002) == "operation"
    assert E.category_for_code(1009) == "operation"
    assert E.category_for_code(1010) == "environment"  # 124 / timeout -> environment
    assert E.category_for_code(1011) == "environment"
    assert E.category_for_code(1006) == "environment"


def test_unknown_code_defaults_to_operation() -> None:
    """Unlisted codes never crash; they fall back to operation."""
    assert E.category_for_code(999999) == "operation"


def test_error_category_override_is_respected() -> None:
    """A connector may pass an explicit category for an addon-local code."""
    err = GodotError(14, "bpy failed", category="operation")
    assert err.category == "operation"
    bad = GodotError(14, "x", category="not-a-category")
    assert bad.category == E.category_for_code(14)  # invalid override ignored


def test_only_four_categories_exist() -> None:
    """The category vocabulary is fixed; no fifth category may appear."""
    assert E.VALID_CATEGORIES == FOUR_CATEGORIES
    assert set(E.CODE_CATEGORY.values()) <= FOUR_CATEGORIES
    assert set(E.EXIT_CODE_CATEGORY.values()) <= FOUR_CATEGORIES


# ---------------------------------------------------------------- exit codes


def test_exit_code_mapping() -> None:
    """The five public process exit codes map to the four categories."""
    assert E.category_for_exit_code(127) == "environment"
    assert E.category_for_exit_code(124) == "environment"
    assert E.category_for_exit_code(3) == "version"
    assert E.category_for_exit_code(4) == "operation"
    assert E.category_for_exit_code(5) == "parse"
    assert E.category_for_exit_code(999) == "operation"  # default


def test_exit_code_constants_are_stable() -> None:
    """Symbolic exit-code aliases keep their documented numeric values."""
    assert (E.EXIT_ENVIRONMENT, E.EXIT_TIMEOUT, E.EXIT_VERSION, E.EXIT_OPERATION, E.EXIT_PARSE) == (
        127, 124, 3, 4, 5,
    )


def test_annotations_are_closed_world() -> None:
    """Tool annotations always set open_world_hint=False (contract parity)."""
    ann = build_annotations(read_only=True, destructive=False, idempotent=True)
    assert getattr(ann, "open_world_hint", None) is False
