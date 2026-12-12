"""Aggregated node edit tool (``node_patch``) - PLAN R6 / D16.

The Python side only choreographs a list of patch operations into ONE RPC call.
It deliberately contains no undo logic: the Godot side wraps the whole batch in
a single ``create_action`` / ``commit_action`` so one Ctrl+Z reverts every patch.
"""

from typing import Any, Dict, List, Optional

from ..bridge import rpc
from ..registry import tool

# Patch operations forwarded verbatim to editor_ops.gd ``node_patch``.
SUPPORTED_OPS = (
    "add_node",
    "remove_node",
    "rename_node",
    "move_node",
    "duplicate_node",
    "set_property",
    "set_properties",
)


def normalize_patches(patches: Any) -> List[Dict[str, Any]]:
    """Validate and shallow-copy the patch list, raising ValueError on bad input.

    Each patch must be a dict with a supported ``op``. Unknown keys are kept so
    the editor side stays the single source of truth for per-op parameters.
    """
    if not isinstance(patches, (list, tuple)):
        raise ValueError("'patches' must be a list of patch objects")
    if not patches:
        raise ValueError("'patches' must contain at least one operation")
    normalized: List[Dict[str, Any]] = []
    for index, patch in enumerate(patches):
        if not isinstance(patch, dict):
            raise ValueError(f"patches[{index}] must be an object")
        op = patch.get("op")
        if op not in SUPPORTED_OPS:
            raise ValueError(
                f"patches[{index}].op '{op}' is not supported; "
                f"expected one of {', '.join(SUPPORTED_OPS)}"
            )
        normalized.append(dict(patch))
    return normalized


def register(server: Any) -> None:
    """Register the node_patch aggregate tool (edit toolset)."""

    @tool(server, "node_patch", read_only=False, destructive=False, toolset="edit")
    async def node_patch(
        patches: List[Dict[str, Any]],
        action_name: str = "MCP: node_patch",
    ) -> Dict[str, Any]:
        """Apply several node edits in one RPC, reversible with a single undo.

        All patches share one editor undo action on the Godot side. If any patch
        fails validation the whole batch is rejected before any write occurs.

        Args:
            patches: Ordered list of operations. Each item has an ``op`` field:
                ``add_node`` (parent_path/type/name/properties),
                ``remove_node`` (path), ``rename_node`` (path/name),
                ``move_node`` (path/new_parent/index),
                ``duplicate_node`` (path/name),
                ``set_property`` (path/property/value), or
                ``set_properties`` (path/values).
            action_name: Optional label for the editor undo history entry.
        Returns:
            dict: ``{"applied": int, "count": int, "results": [...]}`` plus the
            shared envelope fields.
        """
        clean = normalize_patches(patches)
        return await rpc(
            "node_patch",
            {"patches": clean, "action_name": str(action_name)},
        )


__all__ = ["SUPPORTED_OPS", "normalize_patches", "register"]
