"""GodotAdapter - thin protocol-shell wrapper around the existing bridge.

Per the protocol-shell discipline (D19/V5), this adapter adds zero business
logic: it delegates every RPC to :func:`server.bridge.rpc_call` and relies on
the bridge for auth, reconnection and error mapping. Real editor operations stay
in the EditorPlugin / GDScript layer.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from .. import __version__
from ..bridge import get_bridge, reset_bridge, rpc_call
from ..errors import GodotError
from .base import ConnectorAdapter
from .manifest import ConnectorManifest


class GodotAdapter(ConnectorAdapter):
    """Adapter exposing the Godot editor bridge under the connector interface."""

    def __init__(self, manifest: ConnectorManifest) -> None:
        super().__init__(manifest)
        self._connected = False

    async def connect(self) -> None:
        """Resolve/prepare the shared bridge (actual socket is lazy in bridge.py)."""
        await get_bridge()
        self._connected = True

    async def disconnect(self) -> None:
        """Close the shared bridge."""
        await reset_bridge()
        self._connected = False

    async def rpc(
        self,
        method: str,
        params: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Delegate one RPC to bridge.rpc_call, normalising the result shape."""
        result = await rpc_call(method, params, timeout)
        if isinstance(result, dict):
            return result
        return {"value": result}

    async def probe(self) -> Dict[str, Any]:
        """Read-only health probe using the editor ``ping`` RPC (V10)."""
        try:
            result = await self.rpc("ping", {})
            available = bool(result.get("pong", True))
            return {"ok": True, "available": available, "detail": result}
        except GodotError as exc:
            return {"ok": False, "available": False, "reason": exc.category, "detail": exc.to_dict()}
        except Exception as exc:  # noqa: BLE001
            wrapped = self.wrap_error(exc)
            return {"ok": False, "available": False, "reason": wrapped.category, "detail": wrapped.to_dict()}

    def capabilities(self) -> Dict[str, Any]:
        """Capabilities with product/protocol versions, blending manifest + base."""
        data = super().capabilities()
        data["version"] = __version__
        data["available"] = self._connected or data.get("available", True)
        return data

    def wrap_error(self, native_error: Any) -> GodotError:
        """Map a native error onto the four-category GodotError."""
        return super().wrap_error(native_error)


__all__ = ["GodotAdapter"]
