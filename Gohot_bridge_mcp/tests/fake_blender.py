"""A reusable fake Blender addon wire server for adapter tests.

Speaks the addon's newline-framed JSON-RPC 2.0 style protocol on a loopback TCP
socket: first frame is the token handshake (``auth``), subsequent frames are
method calls. It can deliberately misbehave to drive every error category:

* wrong token -> addon error code 12 (``environment``);
* ``method_errors[method]`` -> a categorised addon error frame;
* ``malformed_methods`` -> non-JSON frames (``parse``);
* ``silent_methods`` -> no reply, driving the adapter timeout (``environment``).

Only the Python standard library is required; no ``bpy`` import is performed.
"""

import asyncio
import json
from typing import Any, Dict, List, Optional, Set

DEFAULT_TOKEN = "blender-test-token"


class FakeBlender:
    """In-process TCP server emulating the Blender addon wire protocol."""

    def __init__(self, token: str = DEFAULT_TOKEN) -> None:
        self.token = token
        # Behaviour knobs ----------------------------------------------------
        self.auth_error: bool = False
        self.method_results: Dict[str, Dict[str, Any]] = {
            "get_scene": {
                "scene": "Scene", "objects": [], "object_count": 0,
                "blender_version": "4.2.0", "headless": True,
            },
            "create_object": {"object": "Cube", "type": "MESH", "created": True},
            "export_glb": {
                "path": "/tmp/fake.glb", "preset_used": "glb", "axis": "Y-up",
                "scale": 1.0, "texture_mode": "embedded", "exported": True,
            },
            "export_gltf": {
                "path": "/tmp/fake.gltf", "preset_used": "gltf", "axis": "Y-up",
                "scale": 1.0, "texture_mode": "copy", "exported": True,
            },
        }
        self.method_errors: Dict[str, Dict[str, Any]] = {}
        self.malformed_methods: Set[str] = set()
        self.silent_methods: Set[str] = set()
        # Observations --------------------------------------------------------
        self.frames: List[Dict[str, Any]] = []
        self.auth_failures = 0
        self.connection_count = 0
        self.methods_seen: List[str] = []
        self.port = 0
        self._server: Optional[asyncio.AbstractServer] = None

    # ------------------------------------------------------------------ setup
    async def start(self, port: int = 0) -> int:
        """Bind and start serving; return the actual port."""
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", port)
        self.port = int(self._server.sockets[0].getsockname()[1])  # type: ignore[index]
        return self.port

    async def stop(self) -> None:
        """Stop serving."""
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    # ---------------------------------------------------------------- helpers
    def count(self, method: str) -> int:
        """Number of times *method* was received."""
        return self.methods_seen.count(method)

    @staticmethod
    def _frame(payload: Dict[str, Any]) -> bytes:
        return (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")

    # ---------------------------------------------------------------- protocol
    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connection_count += 1
        authed = False
        try:
            while True:
                raw = await reader.readline()
                if not raw:
                    break
                try:
                    frame = json.loads(raw.decode("utf-8").rstrip("\r\n"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    writer.write(self._frame({"bad": "frame"}))
                    await writer.drain()
                    continue
                if not isinstance(frame, dict):
                    writer.write(self._frame({"bad": "frame"}))
                    await writer.drain()
                    continue
                self.frames.append(frame)
                method = str(frame.get("method", ""))
                request_id = frame.get("id")
                self.methods_seen.append(method)

                if not authed:
                    ok = (not self.auth_error) and frame.get("params", {}).get("token") == self.token
                    if ok:
                        authed = True
                        writer.write(self._frame({
                            "jsonrpc": "2.0", "id": request_id,
                            "result": {"ok": True, "data": {}},
                        }))
                    else:
                        self.auth_failures += 1
                        writer.write(self._frame({
                            "jsonrpc": "2.0", "id": request_id,
                            "error": {
                                "code": 12, "message": "token mismatch",
                                "category": "environment", "hint": "Check GODOT_MCP_BLENDER_TOKEN.",
                            },
                        }))
                    await writer.drain()
                    continue

                if method in self.silent_methods:
                    # Keep the connection open but never answer -> adapter timeout.
                    continue
                if method in self.malformed_methods:
                    writer.write(b"this is not json\n")
                    await writer.drain()
                    continue
                error = self.method_errors.get(method)
                if error is not None:
                    writer.write(self._frame({"jsonrpc": "2.0", "id": request_id, "error": error}))
                else:
                    data = self.method_results.get(method, {"method": method, "params": frame.get("params", {})})
                    writer.write(self._frame({
                        "jsonrpc": "2.0", "id": request_id,
                        "result": {"ok": True, "data": data},
                    }))
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:  # pragma: no cover
                pass


__all__ = ["DEFAULT_TOKEN", "FakeBlender"]
