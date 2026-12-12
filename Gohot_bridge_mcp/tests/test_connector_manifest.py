"""Connector manifest schema / discovery / risk-default tests (D17/D18/V3/VQ3-B).

Verifies that manifests validate, that the registry discovers them dynamically
(adding a connector needs no server-code edit), that risk drives default
enablement, and that the Git/LFS template is discoverable but has no runnable
adapter and no write capabilities.
"""

from pathlib import Path
from typing import Dict, List

import pytest

from server.connectors.manifest import (
    ConnectorManifest,
    default_enabled_for_risk,
    discover_manifests,
)
from server.connectors.registry import ConnectorRegistry, reset_registry

MANIFEST_DIR: Path = Path(__file__).resolve().parents[1] / "server" / "connectors" / "manifests"


@pytest.fixture(autouse=True)
def _reset() -> None:
    """Reset the process-wide connector registry around each test."""
    reset_registry()
    yield
    reset_registry()


def test_manifest_dir_exists() -> None:
    """The manifest discovery directory is present."""
    assert MANIFEST_DIR.is_dir()


def test_shipped_manifests_validate() -> None:
    """godot / blender / git-lfs templates all pass schema validation."""
    manifests = discover_manifests(MANIFEST_DIR)
    names = {m.name for m in manifests}
    assert {"godot", "blender", "git_lfs"} <= names
    for manifest in manifests:
        assert manifest.validate() == [], f"{manifest.name}: {manifest.validate()}"


def test_manifest_from_dict_validation_catches_errors() -> None:
    """Malformed manifests are rejected by validate()."""
    good = ConnectorManifest.from_dict({
        "name": "godot", "version": "1.0.0", "display_name": "Godot",
        "toolset": "core", "category": "engine", "access": "socket",
        "adapter": "server.connectors.godot.GodotAdapter", "risk": "write",
        "capabilities": [{"name": "ping", "annotations": {"read_only": True}}],
        "timeout": 30, "default_enabled": True,
    })
    assert good.validate() == []

    bad = ConnectorManifest.from_dict({
        "name": "Bad Name", "version": "", "display_name": "",
        "toolset": "", "category": "nope", "access": "magic", "adapter": "",
        "risk": "wild", "capabilities": [], "timeout": 0, "default_enabled": False,
    })
    errors = bad.validate()
    assert errors, "invalid manifest was accepted"
    assert any("category" in e for e in errors)
    assert any("timeout" in e for e in errors)


def test_capability_annotations_are_validated() -> None:
    """Capability annotations accept only three boolean keys."""
    manifest = ConnectorManifest.from_dict({
        "name": "x", "version": "1", "display_name": "X",
        "toolset": "core", "category": "engine", "access": "socket",
        "adapter": "server.connectors.godot.GodotAdapter", "risk": "read",
        "capabilities": [{"name": "a", "annotations": {"bogus_key": True}}],
        "timeout": 5, "default_enabled": True,
    })
    assert any("bogus_key" in e for e in manifest.validate())


def test_risk_drives_default_enablement() -> None:
    """read/write default on; destructive and experimental default off."""
    assert default_enabled_for_risk("read") is True
    assert default_enabled_for_risk("write") is True
    assert default_enabled_for_risk("destructive") is False
    assert default_enabled_for_risk("write", "experimental") is False


def test_registry_discovers_dynamically() -> None:
    """discover() finds all manifests without any server-code change."""
    registry = ConnectorRegistry(MANIFEST_DIR)
    discovered: List[ConnectorManifest] = registry.discover()
    assert {"godot", "blender", "git_lfs"} <= set(registry.names())
    assert all(m.validate() == [] for m in discovered)


def test_blender_default_off_godot_default_on() -> None:
    """Manifest default_enabled matches the risk policy per connector."""
    registry = ConnectorRegistry(MANIFEST_DIR)
    registry.discover()
    assert registry.manifest("godot").default_enabled is True
    assert registry.manifest("blender").default_enabled is False
    assert registry.manifest("git_lfs").default_enabled is False


def test_git_lfs_template_has_no_write_capabilities() -> None:
    """The Git/LFS template declares only read-only capabilities."""
    manifest = ConnectorManifest.load(MANIFEST_DIR / "git-lfs.template.json")
    assert manifest.name == "git_lfs"
    assert manifest.category == "vcs"
    for capability in manifest.capabilities:
        annotations = capability.get("annotations", {})
        assert annotations.get("read_only") is True
        assert annotations.get("destructive") is False
    names = manifest.capability_names()
    assert "vcs_status" in names and "lfs_ls_files" in names
    assert not any("commit" in n or "push" in n or "migrate" in n for n in names)


def test_git_lfs_template_not_instantiated() -> None:
    """Templates are discovered but never get a runtime adapter."""
    registry = ConnectorRegistry(MANIFEST_DIR)
    registry.discover()
    registered = registry.register_all(
        enabled_toolsets={"core": True, "edit": True, "runtime": True, "blender": True, "vcs": True},
        include_templates=False,
    )
    assert registry.get("git_lfs") is None
    assert registry.get("godot") is not None  # manifest has a real adapter
    assert registry.get("blender") is not None
    assert registered >= 2


def test_probe_method_is_read_only_wire_name() -> None:
    """Both probe methods are read-only RPC wire names, not MCP tool names."""
    registry = ConnectorRegistry(MANIFEST_DIR)
    registry.discover()
    assert registry.manifest("blender").probe.get("method") == "get_scene"
    assert registry.manifest("godot").probe.get("method") == "ping"
