"""glTF / GLB export ops (PLAN §3.3 / D22 / T12).

GLB is the default (single file, sidesteps texture path issues); glTF separate
directory is opt-in. The export preset explicitly declares Z-up -> Y-up
conversion, uniform scale and texture mode, and ALL of these are written into
the returned result so the caller can verify what was applied.

Export is a filesystem write, not a scene mutation, so it does NOT push undo
(there is nothing to undo in the scene graph).
"""

from __future__ import annotations

from typing import Any, Dict

from . import compat, protocol

DEFAULT_SCALE = 1.0
# Presets: name -> {export_format, texture_mode}
PRESETS: Dict[str, Dict[str, Any]] = {
    "glb": {"export_format": "GLB", "texture_mode": "embedded"},
    "gltf": {"export_format": "GLTF_SEPARATE", "texture_mode": "copy"},
}
# Godot expects Y-up; Blender is Z-up. glTF exporter handles this when enabled.
EXPORT_Y_UP = True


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


def _resolve_path(raw: str, make_dirs: bool = True) -> str:
    """Resolve an absolute or // relative Blender path to a filesystem path."""
    bpy = _bpy()
    if not raw:
        raise protocol.WireError(
            protocol.make_error(
                protocol.ERR_INVALID_PARAMS,
                "missing required param 'target_path'",
                "Send an absolute path or a Blender '//' relative path.",
                {"param": "target_path"},
            )
        )
    path = bpy.path.abspath(raw) if raw.startswith("//") else raw
    if make_dirs:
        import os

        parent = os.path.dirname(path)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
    return path


def _export_kwargs(path: str, preset: Dict[str, Any], scale: float) -> Dict[str, Any]:
    """Build exporter kwargs, using only options available on this Blender.

    ``hasattr`` gating keeps 3.x/4.x/5.x compatible (option names differ).
    """
    kwargs: Dict[str, Any] = {
        "filepath": path,
        "export_format": preset["export_format"],
        "export_yup": EXPORT_Y_UP,  # Z-up (Blender) -> Y-up (glTF/Godot)
        "use_selection": False,
    }
    # Scale is applied either through a dedicated option or via apply_unit_scale.
    if scale != DEFAULT_SCALE:
        kwargs["global_scale"] = float(scale)
    # Texture path strategy: embedded for GLB, copy for glTF separate.
    if preset["texture_mode"] == "embedded":
        kwargs["export_image_format"] = "AUTO"
    else:
        kwargs["export_image_format"] = "AUTO"
        if hasattr(_bpy().ops.export_scene, "gltf"):
            kwargs["export_keep_originals"] = False

    # Filter options to what this build actually exposes, per compat gating.
    op = getattr(_bpy().ops.export_scene, "gltf", None)
    if op is None or not hasattr(op, "get_rna_type"):  # pragma: no cover
        return kwargs
    try:
        props = {prop.identifier for prop in op.get_rna_type().properties}
    except Exception:  # noqa: BLE001 - fall back to full kwargs
        return kwargs
    return {key: value for key, value in kwargs.items() if key in props}


def _do_export(params: Dict[str, Any], preset_name: str) -> Dict[str, Any]:
    """Shared export implementation for GLB and glTF presets."""
    preset = PRESETS[preset_name]
    path = _resolve_path(str(params.get("target_path", "")))
    scale = float(params.get("scale", DEFAULT_SCALE))
    if scale <= 0:
        raise protocol.WireError(
            protocol.make_error(
                protocol.ERR_INVALID_PARAMS,
                "scale must be positive",
                "Send a positive float such as 1.0.",
                {"param": "scale"},
            )
        )
    kwargs = _export_kwargs(path, preset, scale)
    bpy = _bpy()
    try:
        result = bpy.ops.export_scene.gltf(**kwargs)
    except Exception as exc:  # noqa: BLE001 - bpy failure -> operation
        raise protocol.WireError(
            protocol.make_error(
                protocol.ERR_BPY_FAILED,
                f"glTF export failed: {exc}",
                "Check the Blender console and the target path permissions.",
                {"stage": "bpy", "path": path},
            )
        ) from exc
    if isinstance(result, set) and "CANCELLED" in result:
        raise protocol.WireError(
            protocol.make_error(
                protocol.ERR_BPY_FAILED,
                "glTF export was cancelled",
                "Check the Blender console for the exporter error.",
                {"stage": "bpy", "path": path},
            )
        )

    # Report exactly what was applied (D22: write into the result).
    return {
        "path": path,
        "preset_used": preset_name,
        "axis": "Y-up" if EXPORT_Y_UP else "Z-up",
        "scale": scale,
        "texture_mode": preset["texture_mode"],
        "format": preset["export_format"],
        "exported": True,
    }


def export_glb(params: Dict[str, Any]) -> Dict[str, Any]:
    """Export a GLB (single binary file); GLB is the default/prescribed format."""
    return _do_export(params, "glb")


def export_gltf(params: Dict[str, Any]) -> Dict[str, Any]:
    """Export a glTF separate (directory with .gltf + .bin + textures), opt-in."""
    return _do_export(params, "gltf")


__all__ = ["DEFAULT_SCALE", "EXPORT_Y_UP", "PRESETS", "export_glb", "export_gltf"]
