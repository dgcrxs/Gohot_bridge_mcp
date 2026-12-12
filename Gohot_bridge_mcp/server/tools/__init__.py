"""MCP tool modules for the Godot Bridge server.

Each submodule exposes ``register(server)`` which attaches its tools to the MCP
server instance. The 74 original ``godot_*`` tools live in MODULES and keep their
unconditional mapping for backward compatibility; toolset gating happens inside
the :func:`server.registry.tool` decorator, so a disabled tool is simply never
registered while the module mapping itself stays intact (D11).

Optional modules (``node_patch`` / ``blender`` / ``pipeline``) are added in later
tasks and are imported defensively: a missing module never prevents the core
server from starting.
"""

import logging
from typing import Any, Dict, List, Optional, Sequence, Set, Union

from .. import toolsets
from . import (
    docs,
    legacy,
    node,
    property as property_module,
    resource,
    runtime,
    scene,
    script,
    signal as signal_module,
    system,
)

logger = logging.getLogger("godot_bridge.tools")

# Original ten modules - full mapping preserved verbatim (T04 compatibility).
MODULES: List[Any] = [
    system,
    scene,
    node,
    property_module,
    signal_module,
    script,
    resource,
    runtime,
    docs,
    legacy,
]

# Optional modules registered only when their toolset is enabled / available.
# Import errors are tolerated because these modules land in later batches.
_OPTIONAL_MODULES: List[Dict[str, str]] = [
    {"name": "node_patch", "module": "server.tools.node_patch", "toolset": "edit"},
    {"name": "blender", "module": "server.tools.blender", "toolset": "blender"},
    {"name": "pipeline", "module": "server.tools.pipeline", "toolset": "blender"},
]


def _import_optional(module_path: str) -> Optional[Any]:
    """Import an optional tool module, returning None when not present yet."""
    import importlib

    try:
        return importlib.import_module(module_path)
    except ImportError as exc:
        logger.debug("optional tool module %s unavailable: %s", module_path, exc)
        return None


def register_all(
    server: Any,
    enabled_toolsets: Union[str, Sequence[str], Set[str], Dict[str, bool], None] = None,
) -> int:
    """Install toolset gating, register every tool module, return module count.

    Args:
        server: MCP server instance (v1 ``FastMCP`` or v2 ``MCPServer``).
        enabled_toolsets: Optional group selection. Accepts a comma string,
            a sequence of group names, a ``{group: bool}`` map, or ``None`` to
            use the compatibility defaults (all Godot groups on, Blender off).
    Returns:
        int: number of tool modules whose registration was attempted.
    """
    # Install the active toolset registry before any @tool decorator runs.
    if enabled_toolsets is None:
        toolsets.configure()
    elif isinstance(enabled_toolsets, dict):
        toolsets.configure(registry=toolsets.ToolsetRegistry(enabled_toolsets))
    else:
        toolsets.configure(cli=enabled_toolsets)

    registered = 0
    for module in MODULES:
        module.register(server)
        registered += 1

    # Deferred modules: register only when their owning toolset is enabled.
    active = toolsets.active_registry()
    for spec in _OPTIONAL_MODULES:
        if not active.is_group_enabled(spec["toolset"]):
            continue
        module = _import_optional(spec["module"])
        if module is None or not hasattr(module, "register"):
            continue
        module.register(server)
        registered += 1
        logger.debug("registered optional tool module %s", spec["name"])

    return registered


__all__ = ["MODULES", "register_all"]
