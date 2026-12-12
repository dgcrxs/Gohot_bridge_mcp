"""Typed wire schemas for the transport ABI and ``--schema`` export (R8).

Pydantic v2 is used when available. When it is missing or too old, the module
degrades gracefully to a lightweight dataclass shim exposing the same
``model_dump()`` / ``model_dump_json()`` / ``model_json_schema()`` surface, so
the server never crashes at import time (PLAN §8.1).
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

try:  # pydantic v2 preferred
    from pydantic import BaseModel, ConfigDict, Field  # type: ignore

    _PYDANTIC = True
except ImportError:  # pragma: no cover - exercised only without pydantic
    _PYDANTIC = False
    BaseModel = object  # type: ignore
    ConfigDict = dict  # type: ignore

    def Field(default: Any = None, **kwargs: Any) -> Any:  # type: ignore
        """Compatibility no-op returning the default value."""
        return default


if _PYDANTIC:

    class ErrorModel(BaseModel):
        """Structured error carried by every failure envelope (D13/D14)."""

        model_config = ConfigDict(extra="allow")

        code: int = 0
        message: str = ""
        hint: str = ""
        context: Dict[str, Any] = Field(default_factory=dict)
        trace: List[str] = Field(default_factory=list)
        category: str = "operation"

    class Envelope(BaseModel):
        """Shared ``{ok, data, error}`` envelope; extra top-level fields kept."""

        model_config = ConfigDict(extra="allow")

        ok: bool = True
        data: Optional[Any] = None
        error: Optional[ErrorModel] = None

    class CapabilityItem(BaseModel):
        """One declared capability with MCP ToolAnnotations."""

        name: str
        description: str = ""
        annotations: Dict[str, bool] = Field(default_factory=dict)

    class ToolsetModel(BaseModel):
        """One toolset group as reported by capabilities."""

        name: str
        enabled: bool = True
        risk: str = "read"
        tools: List[str] = Field(default_factory=list)
        available: Optional[bool] = None
        reason: Optional[str] = None

    class ConnectorModel(BaseModel):
        """One connector availability record."""

        name: str
        category: str = "engine"
        available: bool = False
        version: Optional[str] = None
        reason: Optional[str] = None

    class Capabilities(BaseModel):
        """Capabilities payload (PLAN §5.4) with original fields preserved."""

        model_config = ConfigDict(extra="allow")

        protocol_version: str = "2.0"
        product_version: str = "2.1.0"
        toolsets: List[ToolsetModel] = Field(default_factory=list)
        connectors: List[ConnectorModel] = Field(default_factory=list)
        groups: List[str] = Field(default_factory=list)
        tools: List[str] = Field(default_factory=list)
        methods: List[str] = Field(default_factory=list)
        plugin_version: str = ""
        godot_version: str = ""

else:  # pragma: no cover - fallback shim

    class _Shim:
        """Minimal BaseModel substitute with dict/JSON helpers."""

        _fields: Dict[str, Any] = {}

        def __init__(self, **kwargs: Any) -> None:
            for key, default in self._fields.items():
                value = kwargs.get(key, default)
                setattr(self, key, value() if callable(value) else value)

        def model_dump(self) -> Dict[str, Any]:
            return {key: getattr(self, key, None) for key in self._fields}

        def model_dump_json(self) -> str:
            return json.dumps(self.model_dump(), ensure_ascii=False)

        @classmethod
        def model_json_schema(cls) -> Dict[str, Any]:
            props: Dict[str, Any] = {}
            for key, default in cls._fields.items():
                sample = default() if callable(default) else default
                props[key] = {"title": key, "type": _json_type(sample), "default": sample}
            return {
                "title": cls.__name__,
                "type": "object",
                "properties": props,
            }

    class ErrorModel(_Shim):  # type: ignore[no-redef]
        """Fallback error model."""

        _fields = {
            "code": 0,
            "message": "",
            "hint": "",
            "context": dict,
            "trace": list,
            "category": "operation",
        }

    class Envelope(_Shim):  # type: ignore[no-redef]
        """Fallback envelope model."""

        _fields = {"ok": True, "data": None, "error": None}

    class CapabilityItem(_Shim):  # type: ignore[no-redef]
        """Fallback capability model."""

        _fields = {"name": "", "description": "", "annotations": dict}

    class ToolsetModel(_Shim):  # type: ignore[no-redef]
        """Fallback toolset model."""

        _fields = {
            "name": "",
            "enabled": True,
            "risk": "read",
            "tools": list,
            "available": None,
            "reason": None,
        }

    class ConnectorModel(_Shim):  # type: ignore[no-redef]
        """Fallback connector model."""

        _fields = {
            "name": "",
            "category": "engine",
            "available": False,
            "version": None,
            "reason": None,
        }

    class Capabilities(_Shim):  # type: ignore[no-redef]
        """Fallback capabilities model."""

        _fields = {
            "protocol_version": "2.0",
            "product_version": "2.1.0",
            "toolsets": list,
            "connectors": list,
            "groups": list,
            "tools": list,
            "methods": list,
            "plugin_version": "",
            "godot_version": "",
        }


def _json_type(sample: Any) -> str:
    """Map a python sample value to a JSON schema type name."""
    if isinstance(sample, bool):
        return "boolean"
    if isinstance(sample, int):
        return "integer"
    if isinstance(sample, float):
        return "number"
    if isinstance(sample, str):
        return "string"
    if isinstance(sample, list):
        return "array"
    if isinstance(sample, dict):
        return "object"
    return "null"


SCHEMA_MODELS: Dict[str, Any] = {
    "Error": ErrorModel,
    "Envelope": Envelope,
    "CapabilityItem": CapabilityItem,
    "Toolset": ToolsetModel,
    "Connector": ConnectorModel,
    "Capabilities": Capabilities,
}


def export_schemas() -> Dict[str, Any]:
    """Return all JSON schemas keyed by model name (for ``--schema``)."""
    return {name: model.model_json_schema() for name, model in SCHEMA_MODELS.items()}


def schema_json() -> str:
    """Serialise all schemas as a single JSON document."""
    return json.dumps(export_schemas(), ensure_ascii=False, separators=(",", ":"))


__all__ = [
    "SCHEMA_MODELS",
    "Capabilities",
    "CapabilityItem",
    "ConnectorModel",
    "Envelope",
    "ErrorModel",
    "ToolsetModel",
    "export_schemas",
    "schema_json",
]
