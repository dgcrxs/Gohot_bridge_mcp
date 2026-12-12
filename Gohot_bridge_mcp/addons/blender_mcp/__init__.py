"""Godot Bridge MCP - Blender addon entry point (PLAN §3.3 / T11).

The addon listens ONLY while enabled: ``register()`` binds bpy, installs the
preferences/operators and starts the loopback server; ``unregister()`` tears
everything down. This is the Blender analogue of the Godot editor-only guard.
"""

bl_info = {
    "name": "Godot Bridge MCP",
    "author": "dgcrxs",
    "version": (2, 1, 0),
    "blender": (3, 0, 0),
    "location": "Preferences > Add-ons > Godot Bridge MCP",
    "description": "MCP bridge for Blender: scene read, object create, GLB export, viewport and controlled Python. Loopback + token only.",
    "warning": "blender_run_python is disabled by default; enable it only in a trusted local session.",
    "category": "Import-Export",
}

import logging
import os

from . import addon, compat

logger = logging.getLogger("blender_mcp")

# bpy is only available inside Blender. Guard the import so this module can be
# statically checked and unit-tested outside Blender.
try:
    import bpy
    from bpy.props import BoolProperty, IntProperty, StringProperty

    _HAS_BPY = True
except ImportError:  # pragma: no cover - outside Blender
    bpy = None  # type: ignore
    _HAS_BPY = False

    def StringProperty(**kwargs):  # type: ignore
        return None

    def IntProperty(**kwargs):  # type: ignore
        return None

    def BoolProperty(**kwargs):  # type: ignore
        return None


_BasePreferences = bpy.types.AddonPreferences if _HAS_BPY else object  # type: ignore


class GodotMcpPreferences(_BasePreferences):  # type: ignore[misc,valid-type]
    """Addon preferences: port / token / run_python opt-in."""

    bl_idname = addon.PREFERENCES_KEY

    port: IntProperty(  # type: ignore[valid-type]
        name="Port",
        description="Loopback TCP port for the MCP bridge",
        default=9876,
        min=1024,
        max=65535,
    )
    token: StringProperty(  # type: ignore[valid-type]
        name="Auth token",
        description="Shared token clients must send in the first frame (env GODOT_MCP_BLENDER_TOKEN)",
        default="",
    )
    enable_run_python: BoolProperty(  # type: ignore[valid-type]
        name="Enable blender_run_python",
        description="Dangerous: also requires env GODOT_MCP_BLENDER_PYTHON=1",
        default=False,
    )

    def draw(self, context):  # pragma: no cover - UI only
        layout = self.layout
        layout.prop(self, "port")
        layout.prop(self, "token")
        layout.prop(self, "enable_run_python")


if _HAS_BPY:
    from bpy.types import Operator

    class BLENDER_MCP_OT_start(Operator):  # type: ignore[misc,valid-type]
        """Start the MCP loopback listener."""

        bl_idname = "blender_mcp.start"
        bl_label = "Start MCP Bridge"

        def execute(self, context):  # pragma: no cover - UI only
            return {"FINISHED"} if addon.get_runtime().start() else {"CANCELLED"}

    class BLENDER_MCP_OT_stop(Operator):  # type: ignore[misc,valid-type]
        """Stop the MCP loopback listener."""

        bl_idname = "blender_mcp.stop"
        bl_label = "Stop MCP Bridge"

        def execute(self, context):  # pragma: no cover - UI only
            addon.get_runtime().stop()
            return {"FINISHED"}

    _OPERATORS = (BLENDER_MCP_OT_start, BLENDER_MCP_OT_stop)
else:  # pragma: no cover
    _OPERATORS = ()


def register() -> None:
    """Enable the addon: bind bpy, register UI classes and start listening."""
    if _HAS_BPY:
        compat.bind_bpy(bpy)
        bpy.utils.register_class(GodotMcpPreferences)
        for operator in _OPERATORS:
            bpy.utils.register_class(operator)
    try:
        addon.get_runtime().start()
        logger.info("Godot Bridge MCP addon registered")
    except Exception as exc:  # noqa: BLE001 - never break Blender startup
        import sys

        print(f"[MCP-BLENDER] addon start failed: {exc}", file=sys.stderr)


def unregister() -> None:
    """Disable the addon: stop listening and unregister UI classes."""
    addon.get_runtime().stop()
    if _HAS_BPY:
        for operator in reversed(_OPERATORS):
            try:
                bpy.utils.unregister_class(operator)
            except Exception:  # noqa: BLE001
                pass
        try:
            bpy.utils.unregister_class(GodotMcpPreferences)
        except Exception:  # noqa: BLE001
            pass
    logger.info("Godot Bridge MCP addon unregistered")


__all__ = ["bl_info", "register", "unregister"]
