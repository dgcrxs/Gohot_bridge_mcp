"""Controlled blender_run_python (PLAN §3.3 / D07-B7 / T12, P1 default off).

Safety contract:
    * TWO independent gates must both be open: addon preference
      ``enable_run_python`` AND env ``GODOT_MCP_BLENDER_PYTHON=1``.
    * Executes on the Blender MAIN thread only (never in the socket thread).
    * Pushes one undo step after execution (write discipline, D21).
    *       Truncates stdout capture to a bounded size; enforces a soft timeout via a
      deadline check (cooperative, since bpy has no thread preemption).
    * Every invocation writes an audit line to stderr (never stdout).
"""

from __future__ import annotations

import contextlib
import io
import os
import sys
import time
from typing import Any, Dict

from . import compat, protocol

ENV_OPTIN = "GODOT_MCP_BLENDER_PYTHON"
MAX_OUTPUT_BYTES = 64 * 1024
DEFAULT_TIMEOUT = 10.0
AUDIT_TAG = "[MCP-BLENDER-AUDIT]"


def is_enabled() -> bool:
    """True only when BOTH the addon preference and the env opt-in are set."""
    pref = False
    prefs = None
    bpy = compat.bpy_module()
    if bpy is not None:
        addons = getattr(getattr(bpy.context, "preferences", None), "addons", None)
        if addons is not None:
            entry = addons.get("godot_mcp_bridge")
            if entry is not None:
                prefs = getattr(entry, "preferences", None)
                pref = bool(getattr(prefs, "enable_run_python", False)) if prefs is not None else False
    env = os.environ.get(ENV_OPTIN, "").strip() in {"1", "true", "TRUE", "yes"}
    return pref and env


def _audit(code: str, length: int, elapsed_ms: int) -> None:
    """Write one audit line to stderr (强制 stderr, §9.3)."""
    print(
        f"{AUDIT_TAG} code={code} chars={length} elapsed_ms={elapsed_ms} env={ENV_OPTIN}",
        file=sys.stderr,
        flush=True,
    )


def run_python(params: Dict[str, Any]) -> Dict[str, Any]:
    """Execute a controlled Python snippet in the Blender main thread."""
    if not is_enabled():
        _audit("gate-denied", 0, 0)
        raise protocol.WireError(
            protocol.make_error(
                protocol.ERR_INVALID_PARAMS,
                "blender_run_python is disabled",
                "Set the addon preference enable_run_python AND GODOT_MCP_BLENDER_PYTHON=1.",
                {"stage": "gate"},
            )
        )
    code = str(params.get("code", ""))
    if not code.strip():
        raise protocol.WireError(
            protocol.make_error(protocol.ERR_INVALID_PARAMS, "'code' must not be empty", "Send a Python snippet.", {"param": "code"})
        )
    timeout = max(0.1, float(params.get("timeout", DEFAULT_TIMEOUT)))
    started = time.monotonic()

    stdout = io.StringIO()
    stderr = io.StringIO()
    result: Any = None
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            namespace: Dict[str, Any] = {"__name__": "__mcp_run__", "bpy": compat.bpy_module()}
            exec(compile(code, "<mcp-blender-python>", "exec"), namespace, namespace)  # noqa: S102 - gated opt-in
            result = namespace.get("result")
            elapsed = time.monotonic() - started
            if elapsed > timeout:
                raise TimeoutError(f"execution exceeded soft timeout {timeout:g}s")
    except TimeoutError as exc:
        out = _truncate(stdout.getvalue())
        _audit("timeout", len(out), int((time.monotonic() - started) * 1000))
        raise protocol.WireError(
            protocol.make_error(
                protocol.ERR_TIMEOUT,
                str(exc),
                "Reduce the snippet workload or raise the timeout.",
                {"stage": "python", "stdout": out},
            )
        ) from exc
    except Exception as exc:  # noqa: BLE001 - operation failure
        out = _truncate(stdout.getvalue() + stderr.getvalue())
        _audit("error", len(out), int((time.monotonic() - started) * 1000))
        raise protocol.WireError(
            protocol.make_error(
                protocol.ERR_BPY_FAILED,
                f"run_python failed: {exc}",
                "Check the Blender console; audit details were written to stderr.",
                {"stage": "python", "stdout": out},
            )
        ) from exc

    # Write discipline: one undo step after a successful write-capable snippet.
    compat.undo_push("MCP: blender_run_python")
    out = _truncate(stdout.getvalue())
    _audit("ok", len(out), int((time.monotonic() - started) * 1000))
    return {"ok": True, "stdout": out, "result": _safe_repr(result)}


def _truncate(text: str) -> str:
    """Truncate captured output to MAX_OUTPUT_BYTES with a marker."""
    encoded = text.encode("utf-8", errors="replace")
    if len(encoded) <= MAX_OUTPUT_BYTES:
        return text
    return encoded[:MAX_OUTPUT_BYTES].decode("utf-8", errors="ignore") + "\n...[truncated]"


def _safe_repr(value: Any) -> str:
    """Bounded repr of the snippet's ``result`` variable."""
    text = repr(value)
    return _truncate(text)


__all__ = ["DEFAULT_TIMEOUT", "ENV_OPTIN", "MAX_OUTPUT_BYTES", "is_enabled", "run_python"]
