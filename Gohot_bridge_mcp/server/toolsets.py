"""Toolset grouping and gating (PLAN §5.6 / D11 / D12 / D18 / V6).

Four toolsets exist: ``core`` / ``edit`` / ``runtime`` / ``blender``.

* Godot groups (``core``, ``edit``, ``runtime``) default **on** so every existing
  client keeps all 74 ``godot_*`` tools.
* ``blender`` defaults **off**; ``blender_run_python`` needs a second opt-in via
  ``GODOT_MCP_BLENDER_PYTHON=1`` (double opt-in).

Single source of truth for the switch, highest precedence first::

    CLI --toolset > env GODOT_MCP_TOOLSETS > mcp.json > manifest default

The module keeps a process-wide "active" registry. ``register_all()`` installs it
before importing tool modules, and the ``tool()`` decorator consults
``is_enabled(name)`` at decoration time so disabled tools are never registered.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Union

logger = logging.getLogger("godot_bridge.toolsets")

# --------------------------------------------------------------------- groups

GROUPS: Dict[str, Dict[str, Any]] = {
    "core": {
        "risk": "read",
        "default_enabled": True,
        "description": "Read-only inspection, diagnostics and docs for the Godot editor.",
    },
    "edit": {
        "risk": "write",
        "default_enabled": True,
        "description": "Scene / node / property / script / resource mutations and node_patch.",
    },
    "runtime": {
        "risk": "write",
        "default_enabled": True,
        "description": "Game-process bridge: run/stop, logs, screenshot, input, eval.",
    },
    "blender": {
        "risk": "write",
        "default_enabled": False,
        "description": "Blender DCC bridge and cross-app pipeline (opt-in).",
    },
}

GROUP_ORDER: List[str] = ["core", "edit", "runtime", "blender"]

# Double opt-in for the highest-risk tool even when the blender group is on.
BLENDER_PYTHON_TOOL = "blender_run_python"
BLENDER_PYTHON_ENV = "GODOT_MCP_BLENDER_PYTHON"
TOOLSETS_ENV = "GODOT_MCP_TOOLSETS"

# ------------------------------------------------------------- tool -> group

_CORE_TOOLS: List[str] = [
    "godot_ping",
    "godot_get_capabilities",
    "get_capabilities",  # neutral alias (T10)
    "godot_get_config",
    "godot_server_info",
    "godot_list_methods",
    "godot_get_selection",
    "godot_get_undo_history",
    "godot_get_project_settings",
    "godot_get_class_info",
    "godot_search_classes",
    "godot_get_scene_tree",
    "godot_get_current_scene",
    "godot_list_open_scenes",
    "godot_get_node",
    "godot_find_nodes",
    "godot_list_properties",
    "godot_get_property",
    "godot_get_properties",
    "godot_list_signals",
    "godot_read_script",
    "godot_check_script",
    "godot_list_scripts",
    "godot_list_resources",
    "godot_get_resource_info",
    "godot_load_resource",
    "godot_get_resource_dependencies",
    "godot_read_file",
    "godot_search_files",
    "godot_list_directory",
    # legacy read aliases
    "get_scene_tree",
    "get_node_properties",
    "get_selected_nodes",
    "get_editor_info",
]

_EDIT_TOOLS: List[str] = [
    "godot_open_scene",
    "godot_save_scene",
    "godot_save_scene_as",
    "godot_create_scene",
    "godot_add_node",
    "godot_delete_node",
    "godot_rename_node",
    "godot_move_node",
    "godot_duplicate_node",
    "godot_call_node_method",
    "godot_set_property",
    "godot_set_properties",
    "godot_reset_property",
    "godot_connect_signal",
    "godot_disconnect_signal",
    "godot_write_script",
    "godot_create_script",
    "godot_delete_script",
    "godot_attach_script",
    "godot_detach_script",
    "godot_create_resource",
    "godot_delete_resource",
    "godot_reimport_files",
    "godot_write_file",
    "godot_set_selection",
    "godot_undo",
    "godot_redo",
    "godot_set_project_setting",
    "godot_execute_script",
    "node_patch",
    # legacy write aliases
    "add_node",
    "set_node_property",
    "execute_script",
]

_RUNTIME_TOOLS: List[str] = [
    "godot_run_scene",
    "godot_stop_scene",
    "godot_get_runtime_status",
    "godot_get_game_logs",
    "godot_take_screenshot",
    "godot_get_runtime_tree",
    "godot_get_runtime_node",
    "godot_send_input",
    "godot_run_gdscript_in_game",
]

_BLENDER_TOOLS: List[str] = [
    # P0 four-piece set (Q12).
    "blender_get_scene",
    "blender_create_object",
    "blender_export_gltf",
    "pipeline_import_asset",
    # P1 optional capabilities.
    "blender_viewport_screenshot",
    "blender_assign_material",
    "blender_set_materials",
    BLENDER_PYTHON_TOOL,  # double opt-in, default off
]

TOOL_GROUPS: Dict[str, str] = {}
for _tool in _CORE_TOOLS:
    TOOL_GROUPS[_tool] = "core"
for _tool in _EDIT_TOOLS:
    TOOL_GROUPS[_tool] = "edit"
for _tool in _RUNTIME_TOOLS:
    TOOL_GROUPS[_tool] = "runtime"
for _tool in _BLENDER_TOOLS:
    TOOL_GROUPS[_tool] = "blender"


def group_for_tool(name: str) -> str:
    """Return the owning toolset for *name* (unknown tools map to ``core``)."""
    return TOOL_GROUPS.get(name, "core")


# ------------------------------------------------------------------ parsing


def _parse_selection(value: Union[str, Sequence[str], Set[str], None]) -> Optional[Set[str]]:
    """Parse a CLI/env/mcp.json toolset selection into a set of group names.

    * ``None`` / empty -> no explicit selection (fall back to defaults).
    * ``"none"`` -> an explicit empty set (all tools off).
    * Comma / whitespace separated string or a sequence of names.
    * Unknown names are ignored with a warning.
    """
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.lower() == "none":
            return set()
        parts: Iterable[str] = text.replace(",", " ").split()
    elif isinstance(value, (list, tuple, set, frozenset)):
        parts = value
    else:
        logger.warning("unsupported toolset selection %r", value)
        return None
    selected: Set[str] = set()
    for part in parts:
        name = str(part).strip().lower()
        if not name:
            continue
        if name == "none":
            return set()
        if name in GROUPS:
            selected.add(name)
        else:
            logger.warning("unknown toolset '%s' ignored", name)
    return selected


def _selection_from_mcp_json(mcp_json: Optional[Dict[str, Any]]) -> Optional[Set[str]]:
    """Extract a toolset selection from an mcp.json-style dict, if present."""
    if not isinstance(mcp_json, dict):
        return None
    for key in ("toolsets", "GODOT_MCP_TOOLSETS", "tools"):
        if key in mcp_json:
            return _parse_selection(mcp_json[key])
    return None


def default_enabled_groups(manifest_defaults: Optional[Dict[str, bool]] = None) -> Set[str]:
    """Return the groups enabled by risk-derived / manifest defaults."""
    enabled: Set[str] = set()
    for name, meta in GROUPS.items():
        value = meta["default_enabled"]
        if manifest_defaults and name in manifest_defaults:
            value = bool(manifest_defaults[name])
        if value:
            enabled.add(name)
    return enabled


class ToolsetRegistry:
    """Resolved toolset state for one server instance.

    Attributes:
        groups: mapping of group name -> enabled bool.
    """

    def __init__(self, groups: Optional[Dict[str, bool]] = None) -> None:
        self.groups: Dict[str, bool] = {
            name: bool(groups[name]) if groups is not None else bool(meta["default_enabled"])
            for name, meta in GROUPS.items()
        }

    @classmethod
    def resolve(
        cls,
        cli: Union[str, Sequence[str], Set[str], None] = None,
        env: Union[str, Sequence[str], Set[str], None] = None,
        mcp_json: Optional[Dict[str, Any]] = None,
        manifest_defaults: Optional[Dict[str, bool]] = None,
    ) -> "ToolsetRegistry":
        """Resolve the enabled toolsets with precedence CLI > env > mcp.json > defaults."""
        selected = _parse_selection(cli)
        if selected is None:
            selected = _parse_selection(env)
        if selected is None:
            selected = _selection_from_mcp_json(mcp_json)
        if selected is None:
            defaults = default_enabled_groups(manifest_defaults)
            return cls({name: name in defaults for name in GROUPS})
        return cls({name: name in selected for name in GROUPS})

    def is_group_enabled(self, group: str) -> bool:
        """True when *group* is enabled."""
        return bool(self.groups.get(group, False))

    def is_enabled(self, tool_name: str) -> bool:
        """True when *tool_name* may be registered/called under this config."""
        if tool_name == BLENDER_PYTHON_TOOL:
            if not self.is_group_enabled("blender"):
                return False
            # Second, independent opt-in gate (B7).
            return os.environ.get(BLENDER_PYTHON_ENV, "").strip() in {"1", "true", "TRUE", "yes"}
        return self.is_group_enabled(group_for_tool(tool_name))

    def visible_tools(self) -> List[str]:
        """Names of all tools visible under this config (stable order)."""
        return [name for name in TOOL_GROUPS if self.is_enabled(name)]

    def as_dict(self) -> Dict[str, bool]:
        """Return a plain ``{group: enabled}`` mapping."""
        return dict(self.groups)

    def describe(self) -> List[Dict[str, Any]]:
        """Return capabilities-ready descriptions of each toolset."""
        return [
            {
                "name": name,
                "enabled": self.is_group_enabled(name),
                "risk": str(GROUPS[name]["risk"]),
                "tools": [tool for tool in TOOL_GROUPS if group_for_tool(tool) == name and self.is_enabled(tool)],
            }
            for name in GROUP_ORDER
        ]


# ------------------------------------------------------------- process-wide

_current: ToolsetRegistry = ToolsetRegistry()


def configure(
    cli: Union[str, Sequence[str], Set[str], None] = None,
    env: Union[str, Sequence[str], Set[str], None] = None,
    mcp_json: Optional[Dict[str, Any]] = None,
    registry: Optional[ToolsetRegistry] = None,
) -> ToolsetRegistry:
    """Install the active registry, returned for convenience.

    Calling with no arguments resets to the compatibility defaults (all Godot
    groups on, blender off), which is what existing clients and tests expect.
    """
    global _current
    if registry is not None:
        _current = registry
    else:
        if env is None and cli is None:
            env = os.environ.get(TOOLSETS_ENV)
        _current = ToolsetRegistry.resolve(cli=cli, env=env, mcp_json=mcp_json)
    logger.debug("active toolsets: %s", _current.as_dict())
    return _current


def current() -> ToolsetRegistry:
    """Return the active toolset registry."""
    return _current


def is_enabled(tool_name: str) -> bool:
    """True when *tool_name* is enabled in the active registry."""
    return _current.is_enabled(tool_name)


def is_group_enabled(group: str) -> bool:
    """True when *group* is enabled in the active registry."""
    return _current.is_group_enabled(group)


def is_tool_enabled(name: str) -> bool:
    """Alias of :func:`is_enabled` for readability at call sites."""
    return _current.is_enabled(name)


def visible_tools() -> List[str]:
    """Names of all visible tools under the active config."""
    return _current.visible_tools()


def describe() -> List[Dict[str, Any]]:
    """Capabilities-ready descriptions of the active toolsets."""
    return _current.describe()


def active_registry() -> ToolsetRegistry:
    """Return the active registry instance."""
    return _current


def reset() -> None:
    """Reset the active registry to defaults (tests)."""
    global _current
    _current = ToolsetRegistry()


def resolve(
    cli: Union[str, Sequence[str], Set[str], None] = None,
    env: Union[str, Sequence[str], Set[str], None] = None,
    mcp_json: Optional[Dict[str, Any]] = None,
    manifest_defaults: Optional[Dict[str, bool]] = None,
) -> ToolsetRegistry:
    """Resolve a registry without installing it (CLI > env > mcp.json > defaults)."""
    return ToolsetRegistry.resolve(cli, env, mcp_json, manifest_defaults)


__all__ = [
    "BLENDER_PYTHON_ENV",
    "BLENDER_PYTHON_TOOL",
    "GROUP_ORDER",
    "GROUPS",
    "TOOLSETS_ENV",
    "TOOL_GROUPS",
    "ToolsetRegistry",
    "active_registry",
    "configure",
    "default_enabled_groups",
    "describe",
    "group_for_tool",
    "is_enabled",
    "is_group_enabled",
    "is_tool_enabled",
    "reset",
    "resolve",
    "visible_tools",
]
