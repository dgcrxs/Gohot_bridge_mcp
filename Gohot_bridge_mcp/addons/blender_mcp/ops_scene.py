"""Scene read / object create ops (PLAN §3.3 / T12 / D21).

Undo discipline: ``get_scene`` is read-only and NEVER pushes undo.
``create_object`` is a write and MUST push one ``bpy.ops.ed.undo_push()``.
Both run on the Blender main thread only (via the command queue timer pump).
"""

from __future__ import annotations

from typing import Any, Dict, List

from . import compat, protocol

MAX_OBJECTS = 200


def _bpy() -> Any:
    module = compat.bpy_module()
    if module is None:
        raise protocol.WireError(
            protocol.make_error(
                protocol.ERR_BPY_FAILED,
                "bpy is not available (addon not running inside Blender)",
                "Enable the addon inside Blender.",
                {"stage": "bpy"},
            )
        )
    return module


def get_scene(params: Dict[str, Any]) -> Dict[str, Any]:
    """Read-only snapshot of the current scene. No undo_push (D21)."""
    bpy = _bpy()
    scene = getattr(getattr(bpy.context, "scene", None), "name", "")
    view_layer = getattr(bpy.context, "view_layer", None)
    objects: List[Dict[str, Any]] = []
    if view_layer is not None:
        for obj in list(getattr(view_layer, "objects", []))[:MAX_OBJECTS]:
            objects.append(
                {
                    "name": getattr(obj, "name", ""),
                    "type": getattr(obj, "type", ""),
                    "location": [float(v) for v in getattr(obj, "location", (0, 0, 0))],
                    "visible": bool(getattr(obj, "visible_get", lambda: True)()),
                }
            )
    active = getattr(view_layer, "active_object", None) if view_layer is not None else None
    return {
        "scene": str(scene),
        "engine": str(getattr(getattr(bpy.context, "scene", None), "render", None).engine)
        if getattr(bpy.context, "scene", None) is not None
        else "",
        "object_count": len(objects),
        "objects": objects,
        "active": str(getattr(active, "name", "")) if active is not None else "",
        "blender_version": compat.version_string(),
        "headless": compat.is_headless(),
    }


def create_object(params: Dict[str, Any]) -> Dict[str, Any]:
    """Create one object from a primitive type, then push one undo step (D21)."""
    bpy = _bpy()
    name = str(params.get("name", "")).strip()
    object_type = str(params.get("type", "MESH")).upper()
    if not name:
        raise protocol.WireError(
            protocol.make_error(
                protocol.ERR_INVALID_PARAMS,
                "missing required param 'name'",
                "Send {\"name\": \"Cube_A\", \"type\": \"MESH\"}.",
                {"param": "name"},
            )
        )

    # Map protocol types to bpy primitive operators (3.x/4.x/5.x compatible).
    primitive = {
        "MESH": "primitive_cube_add",
        "CUBE": "primitive_cube_add",
        "SPHERE": "primitive_uv_sphere_add",
        "PLANE": "primitive_plane_add",
        "CYLINDER": "primitive_cylinder_add",
        "EMPTY": None,
    }.get(object_type, "primitive_cube_add")

    try:
        if primitive is None:
            data = None
            bpy.ops.object.empty_add(type="PLAIN_AXES")
        else:
            data = getattr(bpy.ops.mesh, primitive, None)
            if data is None:
                raise AttributeError(f"primitive operator '{primitive}' is unavailable")
            data()
        obj = getattr(bpy.context, "object", None)
        if obj is None:
            raise RuntimeError("no active object after creation")
        obj.name = name
        location = params.get("location")
        if isinstance(location, (list, tuple)) and len(location) == 3:
            obj.location = tuple(float(v) for v in location)
    except Exception as exc:  # noqa: BLE001 - bpy failure -> operation
        raise protocol.WireError(
            protocol.make_error(
                protocol.ERR_BPY_FAILED,
                f"create_object failed: {exc}",
                "Check the Blender console for the operator error.",
                {"stage": "bpy", "name": name},
            )
        ) from exc

    # Write discipline: exactly one undo step per work unit.
    compat.undo_push(f"MCP: create_object {name}")
    return {"object": obj.name, "type": getattr(obj, "type", object_type), "created": True}


__all__ = ["create_object", "get_scene"]
