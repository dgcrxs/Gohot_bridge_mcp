"""Cross-application pipeline orchestration (PLAN §6.2(b) / D25 / T14).

``PipelineService.run_import_asset`` chains Blender GLB export -> Godot
filesystem refresh -> Godot import. It is a pure orchestrator (protocol shell):
it delegates to :class:`BlenderAdapter` and :class:`GodotAdapter` and never
mutates either application directly.

Failure semantics (D25): the result always carries ``data.steps[]`` (per-stage
status), ``data.failed_stage`` (``export``/``godot_refresh``/``import``/None)
and a top-level ``error`` (categorised). There is NO cross-app atomic rollback:
the P1 compensation hook is deliberately a no-op interface slot.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..errors import GodotError
from .godot import GodotAdapter
from .registry import get_registry

logger = logging.getLogger("godot_bridge.pipeline")

STAGE_EXPORT = "export"
STAGE_REFRESH = "godot_refresh"
STAGE_IMPORT = "import"
VALID_STAGES = (STAGE_EXPORT, STAGE_REFRESH, STAGE_IMPORT)


@dataclass
class StepStatus:
    """One pipeline stage outcome (PLAN §5.2 StepStatus)."""

    stage: str
    status: str  # "ok" | "failed" | "skipped"
    detail: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Serialise to a plain dict."""
        return {"stage": self.stage, "status": self.status, "detail": dict(self.detail)}


@dataclass
class WorkUnitResult:
    """Pipeline outcome (PLAN §5.2 WorkUnitResult)."""

    ok: bool
    steps: List[StepStatus] = field(default_factory=list)
    failed_stage: Optional[str] = None
    data: Dict[str, Any] = field(default_factory=dict)
    error: Optional[Dict[str, Any]] = None

    def to_envelope(self) -> Dict[str, Any]:
        """Render the shared ``{ok, data, error}`` envelope (D25)."""
        payload = dict(self.data)
        payload["steps"] = [s.to_dict() for s in self.steps]
        payload["failed_stage"] = self.failed_stage
        return {"ok": self.ok, "data": payload, "error": self.error}


class PipelineService:
    """Orchestrates Blender export to Godot import in discrete stages."""

    def __init__(
        self,
        blender: Optional[GodotAdapter] = None,
        godot: Optional[GodotAdapter] = None,
    ) -> None:
        # blender is a BlenderAdapter at runtime; typed to the shared base via
        # duck typing (rpc signature identical). Kept as Any to avoid a hard
        # import cycle while preserving the protocol-shell discipline.
        self.blender: Any = blender
        self.godot: Optional[GodotAdapter] = godot

    @staticmethod
    def _adapters() -> tuple:
        """Resolve the two adapters from the process-wide registry."""
        registry = get_registry()
        return registry.get("blender"), registry.get("godot")

    async def run_import_asset(self, params: Dict[str, Any]) -> WorkUnitResult:
        """Export from Blender then refresh+import in Godot.

        Args:
            params: ``target_path`` (required), ``preset`` (glb/gltf), ``scale``.
        Returns:
            WorkUnitResult with per-stage status and a categorised error.
        """
        target_path = str(params.get("target_path", "")).strip()
        result = WorkUnitResult(ok=False, data={"asset_path": target_path})
        if not target_path:
            result.failed_stage = STAGE_EXPORT
            result.error = GodotError(
                -32602,
                "missing required param 'target_path'",
                "Send the GLB output path shared by Blender and Godot.",
                {"param": "target_path"},
            ).to_dict()["error"]
            result.steps.append(StepStatus(STAGE_EXPORT, "failed", {"reason": "invalid_params"}))
            return result

        if self.blender is None or self.godot is None:
            self.blender, self.godot = self._adapters()

        preset = str(params.get("preset", "glb"))
        scale = float(params.get("scale", 1.0))

        # --- stage 1: export -------------------------------------------------
        export = await self._stage_export(target_path, preset, scale)
        result.steps.append(export)
        if export.status != "ok":
            result.failed_stage = STAGE_EXPORT
            result.error = export.detail.get("error")
            self._compensate(STAGE_EXPORT)
            return result

        exported_path = str(export.detail.get("path", target_path))
        result.data["exported_path"] = exported_path

        # --- stage 2: godot filesystem refresh ------------------------------
        refresh = await self._stage_godot_refresh(exported_path)
        result.steps.append(refresh)
        if refresh.status != "ok":
            result.failed_stage = STAGE_REFRESH
            result.error = refresh.detail.get("error")
            self._compensate(STAGE_REFRESH)
            return result

        # --- stage 3: godot import ------------------------------------------
        imported = await self._stage_import(exported_path)
        result.steps.append(imported)
        if imported.status != "ok":
            result.failed_stage = STAGE_IMPORT
            result.error = imported.detail.get("error")
            self._compensate(STAGE_IMPORT)
            return result

        result.ok = True
        result.data["imported"] = bool(imported.detail.get("imported", False))
        result.data["resource_path"] = str(imported.detail.get("resource_path", ""))
        result.failed_stage = None
        return result

    # ------------------------------------------------------------- stages
    async def _stage_export(self, target_path: str, preset: str, scale: float) -> StepStatus:
        """Stage 1: ask Blender to export the GLB."""
        if self.blender is None:
            return StepStatus(
                STAGE_EXPORT,
                "failed",
                {
                    "error": GodotError(
                        1010,
                        "Blender connector is not enabled",
                        "Enable the blender toolset and the addon.",
                        {"stage": STAGE_EXPORT},
                        category="environment",
                    ).to_dict()["error"]
                },
            )
        try:
            method = "export_glb" if preset == "glb" else "export_gltf"
            data = await self.blender.rpc(method, {"target_path": target_path, "scale": scale})
            return StepStatus(STAGE_EXPORT, "ok", dict(data))
        except GodotError as exc:
            return StepStatus(STAGE_EXPORT, "failed", {"error": exc.to_dict()["error"]})
        except Exception as exc:  # noqa: BLE001
            wrapped = GodotError(
                1020,
                f"export stage failed: {exc}",
                "Check the Blender addon.",
                {"stage": STAGE_EXPORT},
            )
            return StepStatus(STAGE_EXPORT, "failed", {"error": wrapped.to_dict()["error"]})

    async def _stage_godot_refresh(self, path: str) -> StepStatus:
        """Stage 2: refresh the Godot filesystem so the new asset is seen."""
        if self.godot is None:
            return StepStatus(
                STAGE_REFRESH,
                "failed",
                {
                    "error": GodotError(
                        1010,
                        "Godot connector is unavailable",
                        "Start the Godot editor with the MCP plugin enabled.",
                        {"stage": STAGE_REFRESH},
                        category="environment",
                    ).to_dict()["error"]
                },
            )
        try:
            data = await self.godot.rpc("refresh_and_import", {"path": path, "scan": True})
            return StepStatus(STAGE_REFRESH, "ok", dict(data))
        except GodotError as exc:
            return StepStatus(STAGE_REFRESH, "failed", {"error": exc.to_dict()["error"]})
        except Exception as exc:  # noqa: BLE001
            wrapped = GodotError(
                1020,
                f"godot refresh failed: {exc}",
                "Check the Godot editor.",
                {"stage": STAGE_REFRESH},
            )
            return StepStatus(STAGE_REFRESH, "failed", {"error": wrapped.to_dict()["error"]})

    async def _stage_import(self, path: str) -> StepStatus:
        """Stage 3: confirm import of the freshly written asset.

        The Godot RPC ``refresh_and_import`` already scans and imports, so this
        stage re-issues it with ``scan=False`` to obtain a clean import verdict
        without a second full filesystem walk.
        """
        if self.godot is None:
            return StepStatus(
                STAGE_IMPORT,
                "failed",
                {
                    "error": GodotError(
                        1010,
                        "Godot connector is unavailable",
                        "Start the Godot editor.",
                        {"stage": STAGE_IMPORT},
                        category="environment",
                    ).to_dict()["error"]
                },
            )
        try:
            data = await self.godot.rpc("refresh_and_import", {"path": path, "scan": False})
            return StepStatus(STAGE_IMPORT, "ok", dict(data))
        except GodotError as exc:
            return StepStatus(STAGE_IMPORT, "failed", {"error": exc.to_dict()["error"]})
        except Exception as exc:  # noqa: BLE001
            wrapped = GodotError(
                1020,
                f"import stage failed: {exc}",
                "Check the Godot editor import log.",
                {"stage": STAGE_IMPORT},
            )
            return StepStatus(STAGE_IMPORT, "failed", {"error": wrapped.to_dict()["error"]})

    # --------------------------------------------------------------- hook
    def _compensate(self, stage: str) -> None:
        """P1 compensation hook - interface slot only (D25).

        Cross-application atomic rollback is NOT promised in P0/P1. A future
        implementation may attempt to remove a partially exported GLB here;
        this default deliberately does nothing and is never relied upon.
        """
        logger.debug("compensation hook called for stage '%s' (no-op in P1)", stage)
        return None


__all__ = [
    "STAGE_EXPORT",
    "STAGE_IMPORT",
    "STAGE_REFRESH",
    "PipelineService",
    "StepStatus",
    "WorkUnitResult",
]
