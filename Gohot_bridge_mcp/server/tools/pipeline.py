"""Cross-app pipeline tool (PLAN §6.2(b) / T14).

Exposes ``pipeline_import_asset``: Blender GLB export -> Godot refresh/import,
with per-stage status, ``data.failed_stage`` and a top-level categorised error.
"""

from typing import Any, Dict

from ..connectors.pipeline import PipelineService
from ..registry import tool


def register(server: Any) -> None:
    """Register the pipeline tool on *server* (blender toolset only)."""

    @tool(server, "pipeline_import_asset", read_only=False, toolset="blender")
    async def pipeline_import_asset(
        target_path: str,
        preset: str = "glb",
        scale: float = 1.0,
    ) -> Dict[str, Any]:
        """Export a Blender scene to GLB and import it into the Godot editor.

        Runs three stages (export -> godot_refresh -> import). On failure the
        result reports which stage failed; there is NO cross-app rollback.

        Args:
            target_path: GLB output path shared by Blender and Godot (res://
                path or absolute path visible to both).
            preset: 'glb' (default) or 'gltf'.
            scale: Positive uniform scale applied at export.
        Returns:
            dict: `{"ok", "data": {"steps", "failed_stage", "asset_path",
            "imported", "resource_path"}, "error"}`.
        """
        service = PipelineService()
        unit = await service.run_import_asset(
            {"target_path": target_path, "preset": preset, "scale": scale}
        )
        return unit.to_envelope()


__all__ = ["register"]
