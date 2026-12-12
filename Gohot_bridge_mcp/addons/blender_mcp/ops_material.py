"""Material assign / batch edit ops (PLAN §3.3 / D21 / T12, P1).

Undo discipline: a whole work unit (one object's material assignment, or one
batch sweep) is wrapped in exactly ONE ``undo_push`` after all mutations, so a
single Ctrl+Z reverts the entire unit. Read paths never push.
"""

from __future__ import annotations

from typing import Any, Dict, List

from . import compat, protocol

MAX_BATCH = 200


def _bpy() -> Any:
    module = compat.bpy_module()
    if module is None:
        raise protocol.WireError(
            protocol.make_error(protocol.ERR_BPY_FAILED, "bpy is not available", "Enable the addon inside Blender.", {"stage": "bpy"})
        )
    return module


def _find_object(bpy: Any, name: str) -> Any:
    obj = bpy.data.objects.get(name)
    if obj is None:
        raise protocol.WireError(
            protocol.make_error(
                1002,
                f"object not found: '{name}'",
                "Call blender_get_scene to list object names.",
                {"object": name},
            )
        )
    return obj


def _ensure_material(bpy: Any, name: str) -> Any:
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name=name)
        mat.use_nodes = True
    return mat


def _set_diffuse(mat: Any, color: Any) -> None:
    if not isinstance(color, (list, tuple)) or len(color) < 3:
        return
    rgba = tuple(float(c) for c in color[:3]) + (1.0,)
    if hasattr(mat, "diffuse_color"):
        mat.diffuse_color = rgba
    # Principled BSDF base color when nodes are enabled.
    if getattr(mat, "use_nodes", False) and getattr(mat, "node_tree", None) is not None:
        for node in mat.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED" and "Base Color" in node.inputs:
                node.inputs["Base Color"].default_value = rgba
                break


def assign_material(params: Dict[str, Any]) -> Dict[str, Any]:
    """Assign a material to one object, then push one undo step."""
    bpy = _bpy()
    object_name = str(params.get("object", ""))
    material_name = str(params.get("material", ""))
    if not material_name:
        raise protocol.WireError(
            protocol.make_error(protocol.ERR_INVALID_PARAMS, "missing 'material'", "Send a material name.", {"param": "material"})
        )
    obj = _find_object(bpy, object_name)
    mat = _ensure_material(bpy, material_name)
    _set_diffuse(mat, params.get("color"))

    try:
        slots = obj.material_slots
        if len(slots) == 0:
            obj.data.materials.append(mat)
            slot_index = 0
        else:
            index = int(params.get("slot", 0))
            index = max(0, min(index, len(slots) - 1))
            slots[index].material = mat
            slot_index = index
    except Exception as exc:  # noqa: BLE001
        raise protocol.WireError(
            protocol.make_error(protocol.ERR_BPY_FAILED, f"assign_material failed: {exc}", "Check the object supports materials.", {"stage": "bpy"}),
        ) from exc

    compat.undo_push(f"MCP: assign_material {object_name}")
    return {"object": object_name, "material": mat.name, "slot": slot_index, "assigned": True}


def set_materials(params: Dict[str, Any]) -> Dict[str, Any]:
    """Assign a material to many objects in ONE undo work unit."""
    bpy = _bpy()
    names = params.get("objects", [])
    if not isinstance(names, (list, tuple)) or not names:
        raise protocol.WireError(
            protocol.make_error(protocol.ERR_INVALID_PARAMS, "'objects' must be a non-empty list", "Send object names.", {"param": "objects"})
        )
    material_name = str(params.get("material", ""))
    if not material_name:
        raise protocol.WireError(
            protocol.make_error(protocol.ERR_INVALID_PARAMS, "missing 'material'", "Send a material name.", {"param": "material"})
        )
    mat = _ensure_material(bpy, material_name)
    _set_diffuse(mat, params.get("color"))

    applied: List[str] = []
    try:
        for raw in names[:MAX_BATCH]:
            obj = _find_object(bpy, str(raw))
            if len(obj.material_slots) == 0:
                obj.data.materials.append(mat)
            else:
                obj.material_slots[0].material = mat
            applied.append(obj.name)
    except protocol.WireError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise protocol.WireError(
            protocol.make_error(protocol.ERR_BPY_FAILED, f"set_materials failed: {exc}", "Check the Blender console.", {"stage": "bpy"}),
        ) from exc

    # One work unit -> one undo step.
    compat.undo_push(f"MCP: set_materials ({len(applied)} objects)")
    return {"objects": applied, "count": len(applied), "material": mat.name, "assigned": True}


__all__ = ["MAX_BATCH", "assign_material", "set_materials"]
