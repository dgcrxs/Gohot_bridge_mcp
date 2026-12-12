"""Blender tools (PLAN §3.3 / T13 / Q12).

P0 four-piece set: ``blender_get_scene`` / ``blender_create_object`` /
``blender_export_gltf`` / ``pipeline_import_asset`` (the last lives in
``tools/pipeline.py``). P1: viewport screenshot, material edits and the gated
``blender_run_python``.

Every tool obtains its adapter lazily from the connector registry. When the
blender toolset is disabled (the default) the adapter is not registered, so
these tools are not even registered by ``tools.__init__``; when it is enabled
but the addon is unreachable, calls return an ``environment`` error (RISK-8).
"""

from typing import Any, Dict, List, Optional

from ..connectors.blender import BlenderAdapter
from ..connectors.registry import get_registry
from ..errors import BRIDGE_ERROR, GodotError
from ..registry import tool

# Tool name -> addon wire method.
_METHODS = {
    "blender_get_scene": "get_scene",
    "blender_create_object": "create_object",
    "blender_export_gltf": "export_glb",
    "blender_viewport_screenshot": "viewport_screenshot",
    "blender_assign_material": "assign_material",
    "blender_set_materials": "set_materials",
    "blender_run_python": "run_python",
}


def _adapter() -> BlenderAdapter:
    """Return the registered BlenderAdapter or a categorical environment error."""
    adapter = get_registry().get("blender")
    if adapter is None or not isinstance(adapter, BlenderAdapter):
        raise GodotError(
            BRIDGE_ERROR,
            "Blender connector is not enabled",
            "Enable the blender toolset (--toolset ...,blender) and the Blender addon.",
            {"toolset": "blender"},
            category="environment",
        )
    return adapter


async def _call(method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Invoke one addon method through the adapter."""
    return await _adapter().rpc(method, params)


def register(server: Any) -> None:
    """Register blender tools on *server* (only called when group is enabled)."""

    @tool(server, "blender_get_scene", read_only=True, idempotent=True, toolset="blender")
    async def blender_get_scene() -> Dict[str, Any]:
        """Read the current Blender scene and its object list (read-only).

        Returns:
            dict: `{"scene": str, "objects": [...], "blender_version": str, "headless": bool}`.
        """
        return await _call(_METHODS["blender_get_scene"])

    @tool(server, "blender_create_object", read_only=False, toolset="blender")
    async def blender_create_object(
        name: str,
        type: str = "MESH",
        location: Optional[List[float]] = None,
    ) -> Dict[str, Any]:
        """Create one object in Blender (single undo step on the Blender stack).

        Args:
            name: New object name.
            type: MESH / SPHERE / PLANE / CYLINDER / EMPTY.
            location: Optional [x, y, z] world location.
        Returns:
            dict: `{"object": str, "type": str, "created": bool}`.
        """
        params: Dict[str, Any] = {"name": name, "type": type}
        if location is not None:
            params["location"] = list(location)
        return await _call(_METHODS["blender_create_object"], params)

    @tool(server, "blender_export_gltf", read_only=False, toolset="blender")
    async def blender_export_gltf(
        target_path: str,
        preset: str = "glb",
        scale: float = 1.0,
    ) -> Dict[str, Any]:
        """Export the scene to GLB (default) or a glTF separate directory.

        The result reports the applied axis / scale / texture strategy.

        Args:
            target_path: Absolute or Blender '//' relative output path.
            preset: 'glb' (embedded, default) or 'gltf' (separate + textures).
            scale: Positive uniform scale (default 1.0).
        Returns:
            dict: `{"path", "preset_used", "axis", "scale", "texture_mode", "exported"}`.
        """
        if preset not in {"glb", "gltf"}:
            raise GodotError(
                -32602,
                f"invalid preset '{preset}'",
                "Use 'glb' or 'gltf'.",
                {"param": "preset"},
            )
        method = "export_glb" if preset == "glb" else "export_gltf"
        return await _call(method, {"target_path": target_path, "scale": scale})

    @tool(server, "blender_viewport_screenshot", read_only=True, idempotent=True, toolset="blender")
    async def blender_viewport_screenshot(max_size: int = 1280) -> Dict[str, Any]:
        """Capture the Blender viewport as base64 PNG (unavailable when headless).

        Args:
            max_size: Longest side in pixels.
        Returns:
            dict: `{"png_base64": str, "width": int, "height": int}`.
        """
        return await _call(_METHODS["blender_viewport_screenshot"], {"max_size": max_size})

    @tool(server, "blender_assign_material", read_only=False, idempotent=True, toolset="blender")
    async def blender_assign_material(
        object: str,
        material: str,
        color: Optional[List[float]] = None,
        slot: int = 0,
    ) -> Dict[str, Any]:
        """Assign a material to one object (single undo step)."""
        params: Dict[str, Any] = {"object": object, "material": material, "slot": slot}
        if color is not None:
            params["color"] = list(color)
        return await _call(_METHODS["blender_assign_material"], params)

    @tool(server, "blender_set_materials", read_only=False, idempotent=True, toolset="blender")
    async def blender_set_materials(
        objects: List[str],
        material: str,
        color: Optional[List[float]] = None,
    ) -> Dict[str, Any]:
        """Assign one material to many objects in a single undo work unit."""
        params: Dict[str, Any] = {"objects": list(objects), "material": material}
        if color is not None:
            params["color"] = list(color)
        return await _call(_METHODS["blender_set_materials"], params)

    @tool(
        server,
        "blender_run_python",
        read_only=False,
        destructive=True,
        toolset="blender",
    )
    async def blender_run_python(code: str, timeout: float = 10.0) -> Dict[str, Any]:
        """Run a Python snippet inside Blender (DANGEROUS, double opt-in).

        Requires the blender toolset AND env GODOT_MCP_BLENDER_PYTHON=1 plus the
        addon preference. Audited to stderr; output is truncated.

        Args:
            code: Python source executed on the Blender main thread.
            timeout: Soft timeout in seconds.
        Returns:
            dict: `{"ok": bool, "stdout": str, "result": str}`.
        """
        return await _call(_METHODS["blender_run_python"], {"code": code, "timeout": timeout})


__all__ = ["register"]
