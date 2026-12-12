"""Cross-app pipeline tests: staged status, failed_stage, no-rollback (D25/T14).

Uses lightweight in-test adapters (duck-typed :class:`BlenderAdapter`/``GodotAdapter``)
to assert the three-stage orchestration without any real Blender/Godot process:

* three ordered steps export -> godot_refresh -> import on success;
* failed_stage is correctly reported when any stage errors;
* P0/P1 never attach a node into the Godot scene (read/refresh/import only);
* the P1 compensation hook exists but is a documented no-op (no atomic rollback).
"""

from typing import Any, Dict, List, Optional

import pytest

from server.connectors.pipeline import (
    STAGE_EXPORT, STAGE_IMPORT, STAGE_REFRESH,
    PipelineService, StepStatus, WorkUnitResult,
)
from server.errors import GodotError


class RecordingAdapter:
    """Minimal duck-typed adapter recording every rpc() call."""

    def __init__(self, results: Optional[Dict[str, Any]] = None, errors: Optional[Dict[str, GodotError]] = None) -> None:
        self.calls: List[Dict[str, Any]] = []
        self.results: Dict[str, Any] = results or {}
        self.errors: Dict[str, GodotError] = errors or {}

    async def rpc(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: Optional[float] = None) -> Dict[str, Any]:
        self.calls.append({"method": method, "params": dict(params or {})})
        if method in self.errors:
            raise self.errors[method]
        return dict(self.results.get(method, {}))


def _service() -> tuple:
    """Build a service plus its two recording adapters."""
    blender = RecordingAdapter(results={
        "export_glb": {"path": "/tmp/hero.glb", "exported": True, "preset_used": "glb"},
    })
    godot = RecordingAdapter(results={
        "refresh_and_import": {"scanned": True, "imported": True, "resource_path": "res://hero.glb"},
    })
    return PipelineService(blender=blender, godot=godot), blender, godot


def test_step_status_and_work_unit_envelope() -> None:
    """StepStatus and WorkUnitResult render the shared envelope."""
    step = StepStatus(STAGE_EXPORT, "ok", {"path": "/tmp/x.glb"})
    assert step.to_dict() == {"stage": "export", "status": "ok", "detail": {"path": "/tmp/x.glb"}}
    unit = WorkUnitResult(ok=True, steps=[step], data={"asset_path": "/tmp/x.glb"})
    envelope = unit.to_envelope()
    assert set(envelope) == {"ok", "data", "error"}
    assert envelope["data"]["steps"][0]["stage"] == "export"
    assert envelope["data"]["failed_stage"] is None


@pytest.mark.asyncio
async def test_success_runs_three_ordered_stages() -> None:
    """A successful import runs export -> godot_refresh -> import in order."""
    service, blender, godot = _service()
    unit = await service.run_import_asset({"target_path": "/tmp/hero.glb"})
    envelope = unit.to_envelope()

    assert unit.ok is True
    assert envelope["error"] is None
    assert [step["stage"] for step in envelope["data"]["steps"]] == [
        STAGE_EXPORT, STAGE_REFRESH, STAGE_IMPORT,
    ]
    assert all(step["status"] == "ok" for step in envelope["data"]["steps"])
    assert envelope["data"]["failed_stage"] is None
    assert envelope["data"]["imported"] is True
    assert envelope["data"]["resource_path"] == "res://hero.glb"


@pytest.mark.asyncio
async def test_export_failure_reports_failed_stage() -> None:
    """A failing export stops the pipeline at the export stage."""
    service, blender, godot = _service()
    blender.errors["export_glb"] = GodotError(14, "bpy failed", category="operation")
    unit = await service.run_import_asset({"target_path": "/tmp/hero.glb"})
    envelope = unit.to_envelope()

    assert unit.ok is False
    assert envelope["data"]["failed_stage"] == STAGE_EXPORT
    assert envelope["error"]["category"] == "operation"
    assert [step["stage"] for step in envelope["data"]["steps"]] == [STAGE_EXPORT]
    assert godot.calls == []  # never touches Godot when export failed


@pytest.mark.asyncio
async def test_refresh_failure_reports_failed_stage() -> None:
    """A failing Godot refresh stops before the import stage."""
    service, blender, godot = _service()
    godot.errors["refresh_and_import"] = GodotError(1010, "editor timeout", category="environment")
    unit = await service.run_import_asset({"target_path": "/tmp/hero.glb"})
    envelope = unit.to_envelope()

    assert unit.ok is False
    assert envelope["data"]["failed_stage"] == STAGE_REFRESH
    assert envelope["error"]["category"] == "environment"
    assert [step["stage"] for step in envelope["data"]["steps"]] == [STAGE_EXPORT, STAGE_REFRESH]


@pytest.mark.asyncio
async def test_import_failure_reports_failed_stage() -> None:
    """A failing import (stage 3) is attributed to import, not refresh."""
    service, blender, godot = _service()

    # Only the second refresh_and_import call (scan=False) fails.
    calls = {"n": 0}
    original = godot.rpc

    async def flaky(method: str, params: Optional[Dict[str, Any]] = None, timeout: Optional[float] = None) -> Dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 2:
            raise GodotError(1006, "resource not found", category="environment")
        return await original(method, params, timeout)

    godot.rpc = flaky  # type: ignore[assignment]
    unit = await service.run_import_asset({"target_path": "/tmp/hero.glb"})
    envelope = unit.to_envelope()

    assert unit.ok is False
    assert envelope["data"]["failed_stage"] == STAGE_IMPORT
    assert [step["stage"] for step in envelope["data"]["steps"]] == [
        STAGE_EXPORT, STAGE_REFRESH, STAGE_IMPORT,
    ]


@pytest.mark.asyncio
async def test_missing_target_path_fails_at_export() -> None:
    """An empty target path is rejected before any adapter is called."""
    service, blender, godot = _service()
    unit = await service.run_import_asset({"target_path": ""})
    envelope = unit.to_envelope()
    assert unit.ok is False
    assert envelope["data"]["failed_stage"] == STAGE_EXPORT
    assert blender.calls == [] and godot.calls == []


@pytest.mark.asyncio
async def test_p0_never_attaches_a_node() -> None:
    """Asset import only exports + refreshes/imports; it never mutates the scene graph."""
    service, blender, godot = _service()
    await service.run_import_asset({"target_path": "/tmp/hero.glb"})
    godot_methods = [call["method"] for call in godot.calls]
    assert set(godot_methods) <= {"refresh_and_import"}
    assert not any("add_node" in m or "node_patch" in m or "create" in m for m in godot_methods)


@pytest.mark.asyncio
async def test_two_godot_refresh_calls_with_scan_flag() -> None:
    """Refresh uses scan=True and import uses scan=False on the same RPC."""
    service, blender, godot = _service()
    await service.run_import_asset({"target_path": "/tmp/hero.glb"})
    refresh_calls = [call for call in godot.calls if call["method"] == "refresh_and_import"]
    assert len(refresh_calls) == 2
    assert refresh_calls[0]["params"]["scan"] is True
    assert refresh_calls[1]["params"]["scan"] is False


def test_compensation_hook_exists_but_is_a_noop() -> None:
    """P1 compensation is an interface slot, never an atomic rollback claim."""
    service, _, _ = _service()
    assert callable(service._compensate)
    assert service._compensate(STAGE_EXPORT) is None
    assert service._compensate(STAGE_IMPORT) is None
