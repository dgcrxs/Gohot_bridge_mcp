"""Toolset grouping, precedence and gating tests (D11/D12/D18/V6).

Covers the four independent groups, the default-on Godot / default-off Blender
policy, the CLI > env > mcp.json > manifest-default precedence and the double
opt-in for ``blender_run_python``. Uses the real :mod:`server.toolsets` module;
the process-wide active registry is restored after every test.
"""

import os
from typing import Any, Dict, Iterator, Optional

import pytest

from server import toolsets as ts


@pytest.fixture(autouse=True)
def _restore_registry() -> Iterator[None]:
    """Isolate the process-wide active registry and Blender opt-in env."""
    saved_registry = ts.active_registry()
    saved_env: Optional[str] = os.environ.get(ts.BLENDER_PYTHON_ENV)
    ts.reset()
    try:
        yield
    finally:
        ts.configure(registry=saved_registry)
        if saved_env is None:
            os.environ.pop(ts.BLENDER_PYTHON_ENV, None)
        else:
            os.environ[ts.BLENDER_PYTHON_ENV] = saved_env


def test_four_groups_are_defined() -> None:
    """Exactly four toolset groups exist with independent switches."""
    assert ts.GROUP_ORDER == ["core", "edit", "runtime", "blender"]
    assert set(ts.GROUPS) == set(ts.GROUP_ORDER)


def test_default_policy_godot_on_blender_off() -> None:
    """Godot groups default on for compatibility; blender defaults off."""
    defaults = ts.default_enabled_groups()
    assert "core" in defaults and "edit" in defaults and "runtime" in defaults
    assert "blender" not in defaults
    assert ts.GROUPS["blender"]["default_enabled"] is False


def test_risk_drives_default_enablement() -> None:
    """read/write default on; destructive and experimental default off."""
    from server.connectors.manifest import default_enabled_for_risk

    assert default_enabled_for_risk("read") is True
    assert default_enabled_for_risk("write") is True
    assert default_enabled_for_risk("destructive") is False
    assert default_enabled_for_risk("read", "experimental") is False


def test_tool_group_mapping_is_complete() -> None:
    """Representative tools map to their owning group."""
    assert ts.group_for_tool("godot_get_scene_tree") == "core"
    assert ts.group_for_tool("node_patch") == "edit"
    assert ts.group_for_tool("godot_run_scene") == "runtime"
    assert ts.group_for_tool("blender_get_scene") == "blender"
    assert ts.group_for_tool("blender_run_python") == "blender"
    assert ts.group_for_tool("pipeline_import_asset") == "blender"
    assert ts.group_for_tool("totally_unknown_tool") == "core"  # unknown -> core


def test_cli_beats_env_beats_mcp_json() -> None:
    """CLI selection wins; env wins over mcp.json; mcp.json wins over default."""
    # mcp.json only
    from_json = ts.resolve(cli=None, env=None, mcp_json={"toolsets": "blender"})
    assert from_json.is_group_enabled("blender") is True
    assert from_json.is_group_enabled("core") is False  # explicit set replaces defaults

    # env beats mcp.json
    from_env = ts.resolve(cli=None, env="core,edit", mcp_json={"toolsets": "blender"})
    assert from_env.is_group_enabled("core") is True
    assert from_env.is_group_enabled("edit") is True
    assert from_env.is_group_enabled("blender") is False

    # cli beats env and mcp.json
    from_cli = ts.resolve(cli="runtime", env="core,edit", mcp_json={"toolsets": "blender"})
    assert from_cli.is_group_enabled("runtime") is True
    assert from_cli.is_group_enabled("core") is False
    assert from_cli.is_group_enabled("blender") is False


def test_none_selection_disables_everything() -> None:
    """``none`` is an explicit empty selection, not a fall back to defaults."""
    none_registry = ts.resolve(cli="none")
    assert none_registry.as_dict() == {name: False for name in ts.GROUPS}
    assert none_registry.visible_tools() == []


def test_manifest_defaults_are_used_when_nothing_selected() -> None:
    """With no CLI/env/json selection, manifest defaults override group defaults."""
    registry = ts.resolve(
        cli=None,
        env=None,
        mcp_json=None,
        manifest_defaults={"core": True, "edit": False, "runtime": False, "blender": True},
    )
    assert registry.is_group_enabled("core") is True
    assert registry.is_group_enabled("edit") is False
    assert registry.is_group_enabled("blender") is True


def test_blender_run_python_double_opt_in() -> None:
    """blender_run_python needs the group AND the env opt-in."""
    registry = ts.resolve(cli="blender")
    os.environ.pop(ts.BLENDER_PYTHON_ENV, None)
    assert registry.is_group_enabled("blender") is True
    assert registry.is_enabled("blender_run_python") is False  # env missing

    os.environ[ts.BLENDER_PYTHON_ENV] = "1"
    assert registry.is_enabled("blender_run_python") is True

    # group off -> still disabled even with env set
    off = ts.resolve(cli="core")
    assert off.is_enabled("blender_run_python") is False


def test_disabled_group_tools_are_not_visible() -> None:
    """Closing a group hides all of its tools from visible_tools()."""
    registry = ts.resolve(cli="core")
    visible = set(registry.visible_tools())
    assert "godot_ping" in visible
    assert "godot_add_node" not in visible  # edit group off
    assert "blender_get_scene" not in visible  # blender group off
    assert "blender_run_python" not in visible


def test_describe_reports_group_state() -> None:
    """capabilities-ready describe() exposes name/enabled/risk/tools."""
    registry = ts.resolve(cli="blender")
    described: Dict[str, Dict[str, Any]] = {item["name"]: item for item in registry.describe()}
    assert set(described) == set(ts.GROUP_ORDER)
    assert described["blender"]["enabled"] is True
    assert "blender_get_scene" in described["blender"]["tools"]
    assert described["core"]["enabled"] is False


@pytest.mark.asyncio
async def test_disabled_tools_are_not_registered_on_server() -> None:
    """A closed toolset means its tools are absent from the served surface."""
    from mcp import Client

    from server.server import create_server

    server = create_server(enabled_toolsets={"core": True, "edit": False, "runtime": False, "blender": False})
    client = Client(server)
    async with client:
        names = {tool.name for tool in (await client.list_tools()).tools}

    assert "godot_ping" in names  # core on
    assert "godot_get_capabilities" in names  # core on
    assert "godot_add_node" not in names  # edit off
    assert "node_patch" not in names  # edit off
    assert "godot_run_scene" not in names  # runtime off
    assert "blender_get_scene" not in names  # blender off
    assert "pipeline_import_asset" not in names  # blender off
