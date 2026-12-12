"""BlenderAdapter - TCP + token protocol-shell wrapper for the Blender addon.

PLAN §5.3 / D20 / V5. This adapter is a pure protocol shell: it opens a
loopback TCP connection, performs the token handshake, exchanges JSON-RPC 2.0
style newline-framed envelopes and maps native errors onto the four categories.
It NEVER imports bpy and NEVER mutates Blender state itself -- all real
operations execute in the addon's main-thread timer pump.

Method names here are the addon wire names (``get_scene``, ``create_object``,
``export_glb``, ``export_gltf``, ``run_python``, ``viewport_screenshot``,
``assign_material``, ``set_materials``). Tool names in ``tools/blender.py`` map
to these (e.g. ``blender_export_gltf`` -> ``export_glb``).
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Dict, Optional, Tuple

from ..errors import (
    AUTH_FAILED,
    BRIDGE_ERROR,
    CATEGORY_ENVIRONMENT,
    CATEGORY_OPERATION,
    CATEGORY_PARSE,
    CATEGORY_VERSION,
    INVALID_PARAMS,
    INVALID_REQUEST,
    TIMEOUT,
    UNSUPPORTED,
    GodotError,
)
from .base import ConnectorAdapter
from .manifest import ConnectorManifest

# Wire constants (mirror addons/blender_mcp/protocol.py).
JSONRPC = "2.0"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9876
DEFAULT_TIMEOUT = 30.0
MAX_FRAME_BYTES = 1024 * 1024
ENV_HOST = "GODOT_MCP_BLENDER_HOST"
ENV_PORT = "GODOT_MCP_BLENDER_PORT"
ENV_TOKEN = "GODOT_MCP_BLENDER_TOKEN"

# Addon protocol code -> MCP tool code (values 17 codes unchanged; category is
# passed explicitly because these addon codes are not in CODE_CATEGORY).
_ADDON_CODE_TO_MCP = {
    -32700: INVALID_REQUEST,  # frame parse
    -32600: INVALID_REQUEST,
    -32601: INVALID_REQUEST,
    -32602: INVALID_PARAMS,
    -32603: BRIDGE_ERROR,
    12: AUTH_FAILED,  # token mismatch
    13: UNSUPPORTED,  # version
    14: BRIDGE_ERROR,  # bpy failure
    15: TIMEOUT,  # timeout
}


class _WireError(Exception):
    """Decoded error object from the addon wire."""

    def __init__(self, error: Dict[str, Any]) -> None:
        self.error = dict(error)
        self.code = int(error.get("code", -32603))
        self.message = str(error.get("message", "blender error"))
        self.hint = str(error.get("hint", ""))
        self.context = dict(error.get("context") or {})
        self.trace = str(error.get("trace", ""))
        self.category = str(error.get("category", CATEGORY_OPERATION))
        super().__init__(self.message)


class BlenderAdapter(ConnectorAdapter):
    """Loopback TCP adapter for the Blender addon (per-call connection)."""

    def __init__(self, manifest: ConnectorManifest) -> None:
        super().__init__(manifest)
        self.host = os.environ.get(ENV_HOST, "").strip() or DEFAULT_HOST
        port_text = os.environ.get(ENV_PORT, "").strip()
        self.port = int(port_text) if port_text.isdigit() else DEFAULT_PORT
        provider = str(manifest.credentials.get("provider", "env"))
        env_key = str(manifest.credentials.get("env_key", ENV_TOKEN))
        self.token = os.environ.get(env_key, "") if provider == "env" else ""
        self._connected = False

    # -------------------------------------------------------------- lifecycle
    async def connect(self) -> None:
        """Verify the addon is reachable by opening + handshaking a socket.

        Connections are per-call (see :meth:`rpc`); ``connect`` performs one
        probe handshake so callers get an early, categorical environment error.
        """
        await self._handshake(timeout=min(self.manifest.timeout, DEFAULT_TIMEOUT))
        self._connected = True

    async def disconnect(self) -> None:
        """Mark disconnected (no persistent connection to close)."""
        self._connected = False

    # ------------------------------------------------------------------- wire
    @staticmethod
    def _encode(payload: Dict[str, Any]) -> bytes:
        """Serialise one newline-terminated JSON frame."""
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return body + b"\n"

    async def _read_frame(
        self,
        reader: asyncio.StreamReader,
        timeout: float,
    ) -> Dict[str, Any]:
        """Read one newline-terminated frame with size cap + timeout."""
        try:
            raw = await asyncio.wait_for(reader.readline(), timeout)
        except asyncio.TimeoutError as exc:
            raise GodotError(TIMEOUT, f"blender did not answer within {timeout:g}s", "Enable the addon and check the token/port.", {"host": self.host, "port": self.port}, category=CATEGORY_ENVIRONMENT) from exc
        if not raw:
            raise GodotError(BRIDGE_ERROR, "blender closed the connection", "Enable the Blender addon.", {"host": self.host, "port": self.port}, category=CATEGORY_ENVIRONMENT)
        if len(raw) > MAX_FRAME_BYTES:
            raise GodotError(INVALID_REQUEST, "blender frame exceeds size cap", "", {"bytes": len(raw)}, category=CATEGORY_PARSE)
        try:
            payload = json.loads(raw.decode("utf-8").rstrip("\r\n"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GodotError(INVALID_REQUEST, f"malformed blender frame: {exc}", "", {"stage": "frame"}, category=CATEGORY_PARSE) from exc
        if not isinstance(payload, dict):
            raise GodotError(INVALID_REQUEST, "blender frame must be an object", "", {"stage": "frame"}, category=CATEGORY_PARSE)
        return payload

    @staticmethod
    def _request(request_id: Any, method: str, params: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        return {"jsonrpc": JSONRPC, "id": request_id, "method": method, "params": params, "timeout": timeout}

    async def _handshake(self, timeout: float) -> Tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        """Open a connection and complete the token handshake."""
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), timeout
            )
        except (OSError, asyncio.TimeoutError) as exc:
            raise GodotError(
                BRIDGE_ERROR,
                "cannot reach the Blender addon",
                "Enable the addon in Blender, or check GODOT_MCP_BLENDER_PORT / token.",
                {"host": self.host, "port": self.port},
                category=CATEGORY_ENVIRONMENT,
            ) from exc
        auth = {"jsonrpc": JSONRPC, "id": "auth", "method": "auth", "params": {"token": self.token}}
        writer.write(self._encode(auth))
        try:
            await writer.drain()
            response = await self._read_frame(reader, timeout)
        except GodotError:
            writer.close()
            raise
        error = response.get("error")
        if isinstance(error, dict):
            writer.close()
            raise self._map_wire_error(error)
        self._connected = True
        return reader, writer

    @staticmethod
    def _map_wire_error(error: Dict[str, Any]) -> GodotError:
        """Map an addon error object onto GodotError with explicit category."""
        code = _ADDON_CODE_TO_MCP.get(int(error.get("code", -32603)), BRIDGE_ERROR)
        category = str(error.get("category", CATEGORY_OPERATION))
        if category not in {CATEGORY_ENVIRONMENT, CATEGORY_VERSION, CATEGORY_OPERATION, CATEGORY_PARSE}:
            category = CATEGORY_OPERATION
        return GodotError(
            code,
            str(error.get("message", "blender error")),
            str(error.get("hint", "")),
            dict(error.get("context") or {}),
            [str(error["trace"])] if error.get("trace") else [],
            category=category,
        )

    # -------------------------------------------------------------------- rpc
    async def rpc(
        self,
        method: str,
        params: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Call one addon method over a fresh authenticated TCP connection."""
        limit = float(timeout) if timeout is not None else float(self.manifest.timeout)
        reader, writer = await self._handshake(limit)
        try:
            request = self._request(1, method, dict(params or {}), limit)
            writer.write(self._encode(request))
            await writer.drain()
            response = await self._read_frame(reader, limit)
            error = response.get("error")
            if isinstance(error, dict):
                raise self._map_wire_error(error)
            result = response.get("result")
            if isinstance(result, dict) and result.get("ok") is True:
                data = result.get("data")
                return data if isinstance(data, dict) else {"value": data}
            return {"value": result}
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, ConnectionError):  # pragma: no cover
                pass

    # ----------------------------------------------------------- shared API
    async def probe(self) -> Dict[str, Any]:
        """Read-only health probe via ``get_scene``; no write, no side effects."""
        try:
            result = await self.rpc("get_scene", {}, timeout=min(self.manifest.timeout, 5.0))
            return {"ok": True, "available": True, "detail": result}
        except GodotError as exc:
            return {"ok": False, "available": False, "reason": exc.category, "detail": exc.to_dict()}
        except Exception as exc:  # noqa: BLE001
            wrapped = self.wrap_error(exc)
            return {"ok": False, "available": False, "reason": wrapped.category, "detail": wrapped.to_dict()}

    def capabilities(self) -> Dict[str, Any]:
        """Capabilities with runtime availability flag."""
        data = super().capabilities()
        data["host"] = self.host
        data["port"] = self.port
        return data

    def wrap_error(self, native_error: Any) -> GodotError:
        """Map native errors onto the four categories (§5.3)."""
        if isinstance(native_error, GodotError):
            return native_error
        if isinstance(native_error, _WireError):
            return self._map_wire_error(native_error.error)
        return super().wrap_error(native_error)


__all__ = ["BlenderAdapter", "DEFAULT_HOST", "DEFAULT_PORT", "ENV_TOKEN"]
