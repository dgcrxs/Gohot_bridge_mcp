"""Abstract connector adapter (PLAN §5.2 / D19 / V5).

Every connector is a protocol shell: it translates a host-native error into the
shared :class:`~server.errors.GodotError` four-category model and returns the
common ``{ok, data, error}`` envelope. Adapters never mutate the target
application directly; real operations stay in the editor plugin / bpy addon.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from ..errors import GodotError
from .manifest import ConnectorManifest

logger = logging.getLogger("godot_bridge.connectors.base")

# Native error families mapped onto the four public categories (D14 / §5.5).
_ENVIRONMENT_NAMES = frozenset(
    {
        "connectionerror",
        "connectionrefusederror",
        "oserror",
        "timeouterror",
        "asyncio.timeoutexception",
        "socket.timeout",
        "authenticationerror",
        "autherror",
        "permissionerror",
        "filenotfounderror",
    }
)
_VERSION_NAMES = frozenset({"versionerror", "unsupportedversion", "versionmismatch"})
_OPERATION_NAMES = frozenset(
    {"operationerror", "runtimeerror", "valueerror", "keyerror", "indexerror"}
)
_PARSE_NAMES = frozenset(
    {
        "json.decodeerror",
        "jsondecodeerror",
        "valueerror",
        "typeerror",
        "validationerror",
        "schemaerror",
        "parseerror",
    }
)


class ConnectorAdapter(ABC):
    """Base class for all connectors.

    Subclasses implement the transport-specific :meth:`connect`,
    :meth:`disconnect` and :meth:`rpc`; the shared helpers provide health
    probing, capabilities aggregation, error wrapping and description without
    imposing a custom return envelope.
    """

    def __init__(self, manifest: ConnectorManifest) -> None:
        self.manifest = manifest

    # ---------------------------------------------------------- required API
    @abstractmethod
    async def connect(self) -> None:
        """Establish the connection to the target application."""

    @abstractmethod
    async def disconnect(self) -> None:
        """Tear down the connection and release resources."""

    @abstractmethod
    async def rpc(
        self,
        method: str,
        params: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Call one host method and return a plain result dict."""

    # ------------------------------------------------------------- shared API
    async def probe(self) -> Dict[str, Any]:
        """Read-only health probe; never triggers a write (V10).

        Returns ``{"ok": bool, "available": bool, "detail": {...}}``. A failed
        probe is mapped onto the ``environment`` category.
        """
        method = str(self.manifest.probe.get("method", "")) or "ping"
        try:
            result = await self.rpc(method, {}, timeout=min(self.manifest.timeout, 5.0))
        except GodotError as exc:
            return {"ok": False, "available": False, "reason": exc.category, "detail": exc.to_dict()}
        except Exception as exc:  # noqa: BLE001 - probe must never raise
            wrapped = self.wrap_error(exc)
            return {"ok": False, "available": False, "reason": wrapped.category, "detail": wrapped.to_dict()}
        return {"ok": True, "available": True, "detail": result}

    def capabilities(self) -> Dict[str, Any]:
        """Aggregate connector identity and capability descriptors."""
        return {
            "name": self.manifest.name,
            "display_name": self.manifest.display_name,
            "category": self.manifest.category,
            "version": self.manifest.version,
            "available": True,
            "toolset": self.manifest.toolset,
            "risk": self.manifest.risk,
            "capabilities": [dict(capability) for capability in self.manifest.capabilities],
        }

    def wrap_error(self, native_error: Any) -> GodotError:
        """Map a native error onto the shared four-category GodotError."""
        if isinstance(native_error, GodotError):
            return native_error
        category = self.category_for_error(native_error)
        message = str(getattr(native_error, "message", native_error))
        hint = "Inspect the connector health report and retry after fixing the environment."
        context = {"connector": self.manifest.name, "native": type(native_error).__name__}
        # Reuse GodotError but override category explicitly (D14).
        error = GodotError(0, message, hint, context)
        error.category = category
        return error

    def describe(self) -> Dict[str, Any]:
        """Return a compact description used by health reports."""
        return {
            "name": self.manifest.name,
            "toolset": self.manifest.toolset,
            "category": self.manifest.category,
            "access": self.manifest.access,
            "risk": self.manifest.risk,
            "timeout": self.manifest.timeout,
            "adapter": self.manifest.adapter,
        }

    # ----------------------------------------------------------- category map
    @staticmethod
    def category_for_error(native_error: Any) -> str:
        """Best-effort native error -> category mapping (§5.3)."""
        name = type(native_error).__name__.lower()
        qualified = f"{type(native_error).__module__}.{name}"
        code = getattr(native_error, "code", None)
        if isinstance(code, str) and code.strip():
            name = code.strip().lower()
        if name in _VERSION_NAMES:
            return "version"
        if name in _PARSE_NAMES or "jsondecode" in name or "decode" in name:
            return "parse"
        if name in _ENVIRONMENT_NAMES or "timeout" in name or "connection" in name:
            return "environment"
        if name in _OPERATION_NAMES or qualified.startswith("builtins."):
            return "operation"
        return "operation"


__all__ = ["ConnectorAdapter"]
