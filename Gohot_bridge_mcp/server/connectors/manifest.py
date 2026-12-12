"""Declarative connector manifest: schema, loading and validation.

A connector is described entirely by a JSON file under ``connectors/manifests``.
The registry discovers those files at startup, so adding a connector never
requires editing server registration code (PLAN §5.1 / D17).

The schema is deliberately strict enough to catch typos but tolerant of the
reserved Phase-2 fields (``credentials`` / ``retry`` / ``maturity`` / ``probe``),
which are validated only when present.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

VALID_CATEGORIES = frozenset(
    {"engine", "dcc", "audio", "vcs", "pm", "test-perf", "build-release"}
)
VALID_ACCESSES = frozenset({"socket", "file", "cli", "http"})
VALID_RISKS = frozenset({"read", "write", "destructive"})
VALID_MATURITIES = frozenset({"stable", "beta", "experimental"})
VALID_CREDENTIAL_PROVIDERS = frozenset({"env", "token", "keychain", "none"})
ANNOTATION_KEYS = frozenset({"read_only", "destructive", "idempotent"})

DEFAULT_TIMEOUT = 30.0
MANIFEST_SUFFIX = ".json"
TEMPLATE_SUFFIX = ".template.json"

_REQUIRED_FIELDS = (
    "name",
    "version",
    "display_name",
    "toolset",
    "category",
    "access",
    "adapter",
    "risk",
    "capabilities",
    "timeout",
    "default_enabled",
)


@dataclass
class ConnectorManifest:
    """Validated connector manifest (PLAN §5.1).

    Attributes:
        name: Lower-case snake case identifier, e.g. ``godot`` / ``blender``.
        version: Connector version, independent of the product version.
        display_name: Human readable name surfaced by capabilities.
        toolset: Owning toolset group (``core``/``edit``/``runtime``/``blender``...).
        category: Connector category enum.
        access: Transport access kind, NOT a user-visible ``--transport``.
        adapter: Dotted Python import path of the ConnectorAdapter subclass.
        risk: ``read`` / ``write`` / ``destructive`` driving default enablement.
        maturity: ``stable`` / ``beta`` / ``experimental`` (V13 reserved).
        capabilities: List of ``{name, annotations, description}`` objects.
        credentials: Optional ``{provider, env_key}`` (V7 field only).
        timeout: RPC deadline in seconds.
        retry: Optional ``{max_attempts, backoff}`` (V8, idempotent only).
        default_enabled: Whether the connector/toolset is enabled by default.
        probe: Optional ``{method, interval}`` health probe (V10, read-only).
    """

    name: str
    version: str
    display_name: str
    toolset: str
    category: str
    access: str
    adapter: str
    risk: str
    capabilities: List[Dict[str, Any]] = field(default_factory=list)
    timeout: float = DEFAULT_TIMEOUT
    default_enabled: bool = False
    maturity: str = "stable"
    credentials: Dict[str, Any] = field(default_factory=dict)
    retry: Dict[str, Any] = field(default_factory=dict)
    probe: Dict[str, Any] = field(default_factory=dict)

    # -------------------------------------------------------------- loading
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ConnectorManifest":
        """Build a manifest from a decoded JSON object (no validation)."""
        if not isinstance(data, dict):
            raise ValueError("manifest must be a JSON object")
        timeout = data.get("timeout", DEFAULT_TIMEOUT)
        try:
            timeout = float(timeout)
        except (TypeError, ValueError):
            timeout = DEFAULT_TIMEOUT
        return cls(
            name=str(data.get("name", "")),
            version=str(data.get("version", "")),
            display_name=str(data.get("display_name", "")),
            toolset=str(data.get("toolset", "")),
            category=str(data.get("category", "")),
            access=str(data.get("access", "")),
            adapter=str(data.get("adapter", "")),
            risk=str(data.get("risk", "")),
            capabilities=[dict(c) for c in data.get("capabilities", []) if isinstance(c, dict)],
            timeout=timeout,
            default_enabled=bool(data.get("default_enabled", False)),
            maturity=str(data.get("maturity", "stable") or "stable"),
            credentials=dict(data.get("credentials", {}) or {}),
            retry=dict(data.get("retry", {}) or {}),
            probe=dict(data.get("probe", {}) or {}),
        )

    @classmethod
    def load(cls, path: str | Path) -> "ConnectorManifest":
        """Load a manifest from *path*, raising ValueError on malformed JSON."""
        target = Path(path)
        raw = target.read_text(encoding="utf-8")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{target}: invalid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"{target}: manifest root must be an object")
        return cls.from_dict(data)

    # ---------------------------------------------------------- validation
    def validate(self) -> List[str]:
        """Return a list of schema violations (empty means valid)."""
        errors: List[str] = []
        for key in _REQUIRED_FIELDS:
            value = getattr(self, key, None)
            if value is None or value == "" or value == []:
                errors.append(f"missing required field '{key}'")
        if self.name and not self.name.replace("_", "").isalnum():
            errors.append("name must be lower-case snake case")
        if self.name and self.name != self.name.lower():
            errors.append("name must be lower-case")
        if self.category not in VALID_CATEGORIES:
            errors.append(f"category '{self.category}' is not allowed")
        if self.access not in VALID_ACCESSES:
            errors.append(f"access '{self.access}' is not allowed")
        if self.risk not in VALID_RISKS:
            errors.append(f"risk '{self.risk}' is not allowed")
        if self.maturity not in VALID_MATURITIES:
            errors.append(f"maturity '{self.maturity}' is not allowed")
        if self.timeout <= 0:
            errors.append("timeout must be a positive number")
        errors.extend(self._validate_capabilities())
        errors.extend(self._validate_optional_objects())
        return errors

    def _validate_capabilities(self) -> List[str]:
        """Validate the capability descriptors, returning violations."""
        errors: List[str] = []
        seen = set()
        for index, item in enumerate(self.capabilities):
            label = f"capabilities[{index}]"
            if not isinstance(item, dict):
                errors.append(f"{label} must be an object")
                continue
            name = item.get("name")
            if not isinstance(name, str) or not name.strip():
                errors.append(f"{label}.name must be a non-empty string")
            elif name in seen:
                errors.append(f"{label}.name '{name}' is duplicated")
            else:
                seen.add(name)
            annotations = item.get("annotations", {})
            if not isinstance(annotations, dict):
                errors.append(f"{label}.annotations must be an object")
            else:
                for key, value in annotations.items():
                    if key not in ANNOTATION_KEYS:
                        errors.append(f"{label}.annotations.{key} is not allowed")
                    elif not isinstance(value, bool):
                        errors.append(f"{label}.annotations.{key} must be boolean")
            if "description" in item and not isinstance(item["description"], str):
                errors.append(f"{label}.description must be a string")
        return errors

    def _validate_optional_objects(self) -> List[str]:
        """Validate the reserved credentials / retry / probe objects."""
        errors: List[str] = []
        if self.credentials:
            provider = self.credentials.get("provider")
            if provider is not None and provider not in VALID_CREDENTIAL_PROVIDERS:
                errors.append(f"credentials.provider '{provider}' is not allowed")
            if "env_key" in self.credentials and not isinstance(self.credentials["env_key"], str):
                errors.append("credentials.env_key must be a string")
        if self.retry:
            attempts = self.retry.get("max_attempts", 1)
            if not isinstance(attempts, int) or isinstance(attempts, bool) or attempts < 1:
                errors.append("retry.max_attempts must be a positive integer")
            backoff = self.retry.get("backoff", 0)
            if not isinstance(backoff, (int, float)) or isinstance(backoff, bool) or backoff < 0:
                errors.append("retry.backoff must be a non-negative number")
        if self.probe:
            if "method" in self.probe and not isinstance(self.probe["method"], str):
                errors.append("probe.method must be a string")
            interval = self.probe.get("interval", 0)
            if not isinstance(interval, (int, float)) or isinstance(interval, bool) or interval < 0:
                errors.append("probe.interval must be a non-negative number")
        return errors

    # -------------------------------------------------------------- helpers
    def capability_names(self) -> List[str]:
        """Names of all declared capabilities."""
        return [str(c.get("name", "")) for c in self.capabilities if c.get("name")]

    def to_dict(self) -> Dict[str, Any]:
        """Serialise back to a plain dict (used by capabilities / tests)."""
        return {
            "name": self.name,
            "version": self.version,
            "display_name": self.display_name,
            "toolset": self.toolset,
            "category": self.category,
            "access": self.access,
            "adapter": self.adapter,
            "risk": self.risk,
            "maturity": self.maturity,
            "capabilities": [dict(c) for c in self.capabilities],
            "credentials": dict(self.credentials),
            "timeout": self.timeout,
            "retry": dict(self.retry),
            "default_enabled": self.default_enabled,
            "probe": dict(self.probe),
        }


def default_enabled_for_risk(risk: str, maturity: str = "stable") -> bool:
    """Derive the default enablement from risk / maturity (D18).

    ``read`` and ``write`` default on; ``destructive`` and ``experimental``
    default off. Explicit manifest values always override this helper.
    """
    if maturity == "experimental":
        return False
    return risk in {"read", "write"}


def discover_manifests(directory: str | Path) -> List[ConnectorManifest]:
    """Load and validate every manifest file in *directory*.

    Invalid manifests are skipped (a diagnostic is emitted to stderr via the
    returned list is not possible here, so callers get only valid entries).
    Files ending in ``.template.json`` are returned as well so the base can be
    verified against the Git/LFS template (PLAN §10.3).
    """
    base = Path(directory)
    if not base.is_dir():
        return []
    manifests: List[ConnectorManifest] = []
    for path in sorted(base.glob("*" + MANIFEST_SUFFIX)):
        try:
            manifest = ConnectorManifest.load(path)
        except (OSError, ValueError):
            continue
        if manifest.validate():
            continue
        manifests.append(manifest)
    return manifests


__all__ = [
    "ANNOTATION_KEYS",
    "DEFAULT_TIMEOUT",
    "VALID_ACCESSES",
    "VALID_CATEGORIES",
    "VALID_CREDENTIAL_PROVIDERS",
    "VALID_MATURITIES",
    "VALID_RISKS",
    "ConnectorManifest",
    "default_enabled_for_risk",
    "discover_manifests",
]
