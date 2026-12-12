"""Blender addon preferences, operators and socket lifecycle (PLAN §3.3 / T11).

The addon only listens while it is enabled (the Blender analogue of Godot's
editor-only guard). Enabling registers the timer pump and starts the loopback
socket; disabling stops both. All real bpy operations live in ``ops_*`` modules
and are reached through the queue dispatcher installed here.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional

from . import compat, ops_export, ops_material, ops_python, ops_scene, ops_viewport, protocol
from .command_queue import CommandQueue, get_queue, reset_queue
from .socket_server import DEFAULT_PORT, LoopbackSocketServer

logger = logging.getLogger("blender_mcp.addon")

PREFERENCES_KEY = "godot_mcp_bridge"
ENV_TOKEN = "GODOT_MCP_BLENDER_TOKEN"
ENV_PORT = "GODOT_MCP_BLENDER_PORT"

# method -> (handler, is_write). The dispatcher uses this table for audit and
# to assert undo discipline at a single point (§9.8).
HANDLERS: Dict[str, Any] = {
    "get_scene": ops_scene.get_scene,
    "create_object": ops_scene.create_object,
    "export_glb": ops_export.export_glb,
    "export_gltf": ops_export.export_gltf,
    "viewport_screenshot": ops_viewport.viewport_screenshot,
    "assign_material": ops_material.assign_material,
    "set_materials": ops_material.set_materials,
    "run_python": ops_python.run_python,
}

WRITE_METHODS = frozenset(
    {
        "create_object",
        "export_glb",
        "export_gltf",
        "assign_material",
        "set_materials",
        "run_python",
    }
)


def _preferences() -> Any:
    """Return this addon's preferences, or None outside Blender."""
    bpy = compat.bpy_module()
    if bpy is None:
        return None
    addons = getattr(getattr(bpy.context, "preferences", None), "addons", None)
    if addons is None:
        return None
    entry = addons.get(PREFERENCES_KEY)
    if entry is None:
        return None
    return getattr(entry, "preferences", None)


def _setting(name: str, default: Any) -> Any:
    """Read one preference value, falling back to env then *default*."""
    prefs = _preferences()
    value = getattr(prefs, name, None) if prefs is not None else None
    if value in (None, ""):
        env_name = ENV_TOKEN if name == "token" else ENV_PORT if name == "port" else ""
        value = os.environ.get(env_name, "") if env_name else ""
    if value in (None, ""):
        return default
    return value


def make_dispatcher(queue: CommandQueue) -> Any:
    """Build the main-thread dispatcher installed on the queue.

    The dispatcher maps wire method names to ops handlers, enforces version /
    run_python gating and records a short audit line on stderr for every call.
    It runs exclusively on the Blender main thread (timer pump).
    """

    def dispatch(method: str, params: Dict[str, Any]) -> Any:
        compat.require_supported()
        handler = HANDLERS.get(method)
        if handler is None:
            raise protocol.WireError(
                protocol.make_error(
                    protocol.ERR_METHOD_NOT_FOUND,
                    f"method '{method}' is not supported by this addon",
                    "Call blender_get_scene / capabilities to list methods.",
                    {"method": method},
                )
            )
        if method == "run_python" and not ops_python.is_enabled():
            raise protocol.WireError(
                protocol.make_error(
                    protocol.ERR_INVALID_PARAMS,
                    "blender_run_python is disabled",
                    "Set addon preference enable_run_python AND env GODOT_MCP_BLENDER_PYTHON=1.",
                    {"stage": "gate", "method": method},
                )
            )
        import sys

        audit = f"[MCP-BLENDER] method={method} write={method in WRITE_METHODS}"
        print(audit, file=sys.stderr)
        return handler(params)

    return dispatch


class AddonRuntime:
    """Owns the queue + socket server lifecycle for the addon."""

    def __init__(self) -> None:
        self.queue: Optional[CommandQueue] = None
        self.server: Optional[LoopbackSocketServer] = None

    def start(self) -> bool:
        """Install dispatcher and start pump + loopback listener."""
        compat.require_supported()
        if self.server is not None and self.server.is_running:
            return True
        queue = get_queue()
        queue.set_dispatcher(make_dispatcher(queue))
        if compat.has_timers():
            queue.set_timer_driver(
                compat.bpy_module().app.timers.register,
                compat.bpy_module().app.timers.unregister,
            )
            queue.start()
        else:  # pragma: no cover - timers are required on supported versions
            raise RuntimeError("bpy.app.timers is unavailable; cannot pump commands")
        port = int(_setting("port", DEFAULT_PORT))
        token = str(_setting("token", ""))
        server = LoopbackSocketServer(port=port, token=token, queue=queue)
        if not server.start():
            queue.stop()
            return False
        self.queue = queue
        self.server = server
        logger.info("Blender MCP addon started on %s:%d", server.host, server.bound_port)
        return True

    def stop(self) -> None:
        """Stop listener and pump, dropping pending commands."""
        if self.server is not None:
            self.server.stop()
        self.server = None
        if self.queue is not None:
            self.queue.stop()
        reset_queue()
        self.queue = None


_runtime: Optional[AddonRuntime] = None


def get_runtime() -> AddonRuntime:
    """Return the process-wide addon runtime."""
    global _runtime
    if _runtime is None:
        _runtime = AddonRuntime()
    return _runtime


__all__ = ["ENV_PORT", "ENV_TOKEN", "PREFERENCES_KEY", "AddonRuntime", "HANDLERS", "WRITE_METHODS", "get_runtime", "make_dispatcher"]
