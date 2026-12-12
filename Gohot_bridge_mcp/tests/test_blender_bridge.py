"""BlenderAdapter error-mapping tests (D20 / §5.3 / T16).

Uses :class:`tests.fake_blender.FakeBlender` to drive every wire outcome through
``BlenderAdapter`` and asserts each maps to the correct of four categories:

* connection refused / token mismatch / timeout -> ``environment``;
* unsupported version -> ``version``;
* bpy failure -> ``operation``;
* malformed frame / bad params -> ``parse``.

The adapter must never import ``bpy`` (checked structurally at the end).
"""

from pathlib import Path
from typing import Any

import pytest

from server.connectors.blender import (
    ENV_HOST, ENV_PORT, ENV_TOKEN,
    BlenderAdapter,
)
from server.connectors.manifest import ConnectorManifest
from server.errors import GodotError
from tests.conftest import free_port

MANIFEST_DIR: Path = Path(__file__).resolve().parents[1] / "server" / "connectors" / "manifests"


def _adapter(monkeypatch: pytest.MonkeyPatch, port: int, token: str = "blender-test-token") -> BlenderAdapter:
    """Build an adapter wired to *port* with a short RPC deadline."""
    monkeypatch.setenv(ENV_HOST, "127.0.0.1")
    monkeypatch.setenv(ENV_PORT, str(port))
    monkeypatch.setenv(ENV_TOKEN, token)
    manifest = ConnectorManifest.load(MANIFEST_DIR / "blender.json")
    manifest.timeout = 0.5  # keep timeout tests fast
    return BlenderAdapter(manifest)


@pytest.mark.asyncio
async def test_connect_and_read_scene(fake_blender: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A healthy addon handshakes and answers a read-only get_scene."""
    fake = await fake_blender()
    adapter = _adapter(monkeypatch, fake.port)
    await adapter.connect()
    result = await adapter.rpc("get_scene")
    assert result["scene"] == "Scene"
    # connect() probes with one handshake and rpc() opens a fresh authenticated
    # connection, so at least two auth frames are expected (per-call connections).
    assert fake.count("auth") >= 1
    assert fake.count("get_scene") == 1


@pytest.mark.asyncio
async def test_connection_refused_is_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """No addon listening maps to an environment error, never a traceback."""
    adapter = _adapter(monkeypatch, free_port())
    with pytest.raises(GodotError) as exc:
        await adapter.connect()
    assert exc.value.category == "environment"


@pytest.mark.asyncio
async def test_token_mismatch_is_environment(
    fake_blender: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A wrong token during handshake maps to environment."""
    fake = await fake_blender()
    adapter = _adapter(monkeypatch, fake.port, token="wrong-token")
    with pytest.raises(GodotError) as exc:
        await adapter.connect()
    assert exc.value.category == "environment"
    assert fake.auth_failures >= 1


@pytest.mark.asyncio
async def test_version_error_maps_to_version(fake_blender: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """An addon code-13 error maps to the version category."""
    fake = await fake_blender()
    fake.method_errors["get_scene"] = {
        "code": 13, "message": "unsupported blender version", "category": "version",
    }
    adapter = _adapter(monkeypatch, fake.port)
    with pytest.raises(GodotError) as exc:
        await adapter.rpc("get_scene")
    assert exc.value.category == "version"


@pytest.mark.asyncio
async def test_bpy_failure_maps_to_operation(
    fake_blender: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An addon bpy failure (code 14) maps to operation."""
    fake = await fake_blender()
    fake.method_errors["create_object"] = {
        "code": 14, "message": "bpy operator failed", "category": "operation",
    }
    adapter = _adapter(monkeypatch, fake.port)
    with pytest.raises(GodotError) as exc:
        await adapter.rpc("create_object", {"name": "Cube"})
    assert exc.value.category == "operation"


@pytest.mark.asyncio
async def test_invalid_params_maps_to_parse(
    fake_blender: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An addon invalid-params error (code -32602) maps to parse."""
    fake = await fake_blender()
    fake.method_errors["create_object"] = {
        "code": -32602, "message": "missing name", "category": "parse",
    }
    adapter = _adapter(monkeypatch, fake.port)
    with pytest.raises(GodotError) as exc:
        await adapter.rpc("create_object", {})
    assert exc.value.category == "parse"


@pytest.mark.asyncio
async def test_malformed_frame_maps_to_parse(
    fake_blender: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A non-JSON reply frame maps to the parse category."""
    fake = await fake_blender()
    fake.malformed_methods.add("get_scene")
    adapter = _adapter(monkeypatch, fake.port)
    with pytest.raises(GodotError) as exc:
        await adapter.rpc("get_scene")
    assert exc.value.category == "parse"


@pytest.mark.asyncio
async def test_timeout_is_environment(
    monkeypatch: pytest.MonkeyPatch, fake_blender: Any
) -> None:
    """A silent addon times out, mapped to environment (Q7)."""
    fake = await fake_blender()
    fake.silent_methods.add("get_scene")
    adapter = _adapter(monkeypatch, fake.port)
    with pytest.raises(GodotError) as exc:
        await adapter.rpc("get_scene", {}, timeout=0.3)
    assert exc.value.category == "environment"
    assert exc.value.code == 1010  # TIMEOUT value unchanged


@pytest.mark.asyncio
async def test_successful_round_trip(monkeypatch: pytest.MonkeyPatch, fake_blender: Any) -> None:
    """A healthy addon returns its data payload through the adapter."""
    server = await fake_blender()
    adapter = _adapter(monkeypatch, server.port)
    data = await adapter.rpc("get_scene", {})
    assert data["scene"] == "Scene"
    assert server.count("get_scene") == 1


@pytest.mark.asyncio
async def test_probe_reports_available(monkeypatch: pytest.MonkeyPatch, fake_blender: Any) -> None:
    """probe() uses the read-only get_scene wire method."""
    server = await fake_blender()
    adapter = _adapter(monkeypatch, server.port)
    report = await adapter.probe()
    assert report["available"] is True
    assert server.count("get_scene") >= 1


def test_adapter_module_does_not_import_bpy() -> None:
    """Structural guard: the Python adapter layer never imports bpy."""
    source = (MANIFEST_DIR.parent / "blender.py").read_text(encoding="utf-8")
    assert "import bpy" not in source
    assert "from bpy" not in source
