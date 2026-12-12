"""Blender version / capability gating (PLAN §8.3 / Q9-A).

Supports Blender 3.x / 4.x / 5.x via ``hasattr`` and version checks. Blender
2.79 and older are deliberately unsupported (no ``bpy.app.timers``, different
operator API) and are detected with a clear, categorical failure.

This module never imports bpy at module scope: the real ``bpy`` is injected via
:func:`bind_bpy` by the addon entry point, so the pure helpers can be unit-tested
outside Blender (e.g. by the fake_blender fixture in a later batch).
"""

from __future__ import annotations

from typing import Any, Optional, Tuple

# Lowest supported line. 2.79 is explicitly abandoned (Q9-A).
MIN_MAJOR = 3
MAX_MAJOR = 5

_bpy: Any = None


def bind_bpy(module: Any) -> None:
    """Inject the real ``bpy`` module (called from addon ``register()``)."""
    global _bpy
    _bpy = module


def bpy_module() -> Any:
    """Return the bound bpy module, or None outside Blender."""
    return _bpy


def version_tuple() -> Tuple[int, int, int]:
    """Return the running Blender version as ``(major, minor, patch)``.

    Falls back to ``(0, 0, 0)`` outside Blender so callers can gate safely.
    """
    if _bpy is None:
        return (0, 0, 0)
    info = getattr(_bpy.app, "version", (0, 0, 0))
    return (int(info[0]), int(info[1]), int(info[2]))


def version_string() -> str:
    """Dotted Blender version string, e.g. ``4.2.1``."""
    return ".".join(str(part) for part in version_tuple())


def is_supported() -> bool:
    """True for Blender 3.x/4.x/5.x; 2.79 and unknown builds are rejected."""
    major = version_tuple()[0]
    return MIN_MAJOR <= major <= MAX_MAJOR


def require_supported() -> None:
    """Raise ``RuntimeError`` (version category) when Blender is unsupported."""
    if not is_supported():
        raise RuntimeError(
            f"Blender {version_string()} is not supported; requirement is 3.x/4.x/5.x "
            "(2.79 has been dropped)."
        )


def has_timers() -> bool:
    """True when ``bpy.app.timers`` is available for the main-thread pump."""
    return _bpy is not None and hasattr(getattr(_bpy.app, "timers", None), "register")


def has_undo_push() -> bool:
    """True when ``bpy.ops.ed.undo_push`` exists (3.x+)."""
    return _bpy is not None and hasattr(getattr(getattr(_bpy.ops, "ed", None), "undo_push", None), "__call__")


def has_gpu_offscreen() -> bool:
    """True when ``gpu.types.GPUOffScreen`` is available (P1 screenshot)."""
    if _bpy is None:
        return False
    gpu = getattr(_bpy, "gpu", None)
    types_mod = getattr(gpu, "types", None)
    return hasattr(types_mod, "GPUOffScreen")


def is_headless() -> bool:
    """True for background / no-window Blender sessions."""
    if _bpy is None:
        return True
    return bool(getattr(_bpy.app, "background", False))


def undo_push(message: str = "MCP Bridge") -> bool:
    """Push one undo step on the *main thread*; no-op if unavailable.

    Returns True when a step was pushed. Callers must invoke this from the
    timer-pumped main thread, never from the socket thread.
    """
    if not has_timers() or not has_undo_push():
        return False
    _bpy.ops.ed.undo_push(message=message)
    return True


__all__ = [
    "MAX_MAJOR",
    "MIN_MAJOR",
    "bind_bpy",
    "bpy_module",
    "has_gpu_offscreen",
    "has_timers",
    "has_undo_push",
    "is_headless",
    "is_supported",
    "require_supported",
    "undo_push",
    "version_string",
    "version_tuple",
]
