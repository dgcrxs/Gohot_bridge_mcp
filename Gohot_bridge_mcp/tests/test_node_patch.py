"""node_patch choreography tests (R6/D16).

The Python tool must validate the patch list and forward all operations in ONE
``node_patch`` RPC. Single-action undo is a Godot-side guarantee; the fake Godot
records how many actions were committed so the test can assert one action for a
multi-patch batch.
"""

from typing import Any, Dict, List

import pytest

from server.tools.node_patch import SUPPORTED_OPS, normalize_patches


def test_supported_ops_are_documented() -> None:
    """The seven atomic write operations are accepted."""
    assert set(SUPPORTED_OPS) == {
        "add_node", "remove_node", "rename_node", "move_node",
        "duplicate_node", "set_property", "set_properties",
    }


def test_normalise_patches_copies_and_preserves_extra_keys() -> None:
    """Each patch is shallow-copied; per-op keys stay intact for the editor."""
    patches: List[Dict[str, Any]] = [
        {"op": "add_node", "parent_path": "", "type": "Node2D", "name": "A"},
        {"op": "set_property", "path": "A", "property": "visible", "value": False},
    ]
    clean = normalize_patches(patches)
    assert clean == patches
    assert clean is not patches and clean[0] is not patches[0]


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {},
        [],
        [1],
        [{"op": "not_supported"}],
        [{"op": "add_node"}, "oops"],
    ],
)
def test_normalise_patches_rejects_bad_input(bad: Any) -> None:
    """Non-list, empty, non-dict and unknown-op inputs raise ValueError."""
    with pytest.raises(ValueError):
        normalize_patches(bad)


@pytest.mark.asyncio
async def test_batch_is_forwarded_as_one_rpc(mcp_fake: Any) -> None:
    """A multi-patch call produces exactly one RPC carrying every operation."""
    patches = [
        {"op": "add_node", "parent_path": "", "type": "Node2D", "name": "Patch_A"},
        {"op": "set_property", "path": "Patch_A", "property": "visible", "value": False},
        {"op": "rename_node", "path": "Patch_A", "name": "Patch_B"},
    ]
    payload = await mcp_fake.ok("node_patch", {"patches": patches, "action_name": "MCP test batch"})
    assert mcp_fake.fake.count("node_patch") == 1
    assert payload["applied"] >= 1

    frame = [f for f in mcp_fake.fake.frames if f.get("method") == "node_patch"][0]
    assert len(frame["params"]["patches"]) == 3
    assert frame["params"]["action_name"] == "MCP test batch"


@pytest.mark.asyncio
async def test_single_undo_action_for_the_batch(mcp_fake: Any) -> None:
    """The fake editor commits one undo action for the whole batch (D16)."""
    mcp_fake.fake.undo_actions.clear()
    patches = [
        {"op": "add_node", "parent_path": "", "type": "Node2D", "name": "Undo_A"},
        {"op": "set_properties", "path": "Undo_A", "values": {"visible": False}},
    ]
    await mcp_fake.ok("node_patch", {"patches": patches})
    # The fake records one action per node_patch RPC, regardless of patch count.
    assert mcp_fake.fake.undo_actions == ["MCP: node_patch"]
    assert len(mcp_fake.fake.undo_actions) == 1


@pytest.mark.asyncio
async def test_invalid_batch_is_rejected_before_any_rpc(mcp_fake: Any) -> None:
    """A bad patch never reaches the editor (no partial write)."""
    before = mcp_fake.fake.count("node_patch")
    payload = await mcp_fake.call("node_patch", {"patches": [{"op": "bogus"}]})
    assert payload["ok"] is False
    assert mcp_fake.fake.count("node_patch") == before
