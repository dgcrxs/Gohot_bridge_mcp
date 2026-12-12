"""Connector discovery and registration.

The registry scans ``connectors/manifests/*.json`` at startup and dynamically
instantiates the declared adapter. Adding a connector requires only dropping a
new manifest (plus its adapter module) -- no edit to this file or the server
main registration code (PLAN D17 / V3).
"""

from __future__ import annotations

import importlib
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Type

from .base import ConnectorAdapter
from .manifest import ConnectorManifest, TEMPLATE_SUFFIX, discover_manifests

logger = logging.getLogger("godot_bridge.connectors.registry")

DEFAULT_MANIFEST_DIR = Path(__file__).resolve().parent / "manifests"


class ConnectorRegistry:
    """Dynamic connector registry backed by declarative manifests."""

    def __init__(self, manifest_dir: Optional[str | Path] = None) -> None:
        self.manifest_dir = Path(manifest_dir) if manifest_dir else DEFAULT_MANIFEST_DIR
        self._manifests: Dict[str, ConnectorManifest] = {}
        self._adapters: Dict[str, ConnectorAdapter] = {}
        self._skipped: Dict[str, str] = {}

    # ------------------------------------------------------------ discovery
    def discover(self) -> List[ConnectorManifest]:
        """Load and validate all manifests, caching them by name."""
        self._manifests.clear()
        for manifest in discover_manifests(self.manifest_dir):
            self._manifests[manifest.name] = manifest
        return list(self._manifests.values())

    @staticmethod
    def _load_adapter_class(adapter_path: str) -> Optional[Type[ConnectorAdapter]]:
        """Import an adapter class from its dotted path, or None on failure."""
        if "." not in adapter_path:
            return None
        module_path, _, class_name = adapter_path.rpartition(".")
        try:
            module = importlib.import_module(module_path)
            candidate = getattr(module, class_name, None)
        except (ImportError, AttributeError) as exc:
            logger.debug("connector adapter %s unavailable: %s", adapter_path, exc)
            return None
        if isinstance(candidate, type) and issubclass(candidate, ConnectorAdapter):
            return candidate
        return None

    # ---------------------------------------------------------- registration
    def register_all(
        self,
        enabled_toolsets: Optional[Dict[str, bool]] = None,
        include_templates: bool = False,
    ) -> int:
        """Instantiate enabled adapters and return the number registered.

        Args:
            enabled_toolsets: Optional ``{group: bool}`` gate. When a manifest's
                toolset is explicitly False the adapter is not instantiated.
            include_templates: When False, ``*.template.json`` manifests are
                discovered (visible to capabilities) but never instantiated.
        """
        if not self._manifests:
            self.discover()
        self._adapters.clear()
        self._skipped.clear()
        count = 0
        for name, manifest in self._manifests.items():
            is_template = self._is_template(name)
            if is_template and not include_templates:
                self._skipped[name] = "documentation template (no runtime adapter)"
                continue
            if enabled_toolsets is not None and enabled_toolsets.get(manifest.toolset, False) is False:
                self._skipped[name] = f"toolset '{manifest.toolset}' is disabled"
                continue
            adapter_cls = self._load_adapter_class(manifest.adapter)
            if adapter_cls is None:
                self._skipped[name] = f"adapter '{manifest.adapter}' not importable"
                continue
            try:
                self._adapters[name] = adapter_cls(manifest)
            except Exception as exc:  # noqa: BLE001 - one bad connector must not crash startup
                self._skipped[name] = f"adapter init failed: {exc}"
                logger.warning("connector %s failed to initialise: %s", name, exc)
                continue
            count += 1
            logger.debug("registered connector %s (%s)", name, manifest.adapter)
        return count

    def _is_template(self, name: str) -> bool:
        """True when the manifest is a documentation template (maturity field)."""
        manifest = self._manifests.get(name)
        if manifest is None:
            return False
        # Templates declare experimental maturity AND a vcs-like toolset with no
        # runnable adapter; detect via the manifest file suffix on disk.
        for path in self.manifest_dir.glob("*" + TEMPLATE_SUFFIX):
            if path.stem.replace(".template", "") == name:
                return True
        return manifest.maturity == "experimental" and manifest.toolset == "vcs"

    # --------------------------------------------------------------- lookups
    def get(self, name: str) -> Optional[ConnectorAdapter]:
        """Return the instantiated adapter for *name*, or None."""
        return self._adapters.get(name)

    def manifest(self, name: str) -> Optional[ConnectorManifest]:
        """Return the manifest for *name*, or None."""
        return self._manifests.get(name)

    def manifests(self) -> List[ConnectorManifest]:
        """Return all discovered manifests."""
        return list(self._manifests.values())

    def names(self) -> List[str]:
        """Names of all discovered connectors."""
        return list(self._manifests.keys())

    async def health_report(self, probe: bool = True) -> Dict[str, Any]:
        """Return per-connector health, optionally probing each adapter."""
        report: Dict[str, Any] = {}
        for name, manifest in self._manifests.items():
            adapter = self._adapters.get(name)
            entry: Dict[str, Any] = {
                "name": name,
                "category": manifest.category,
                "toolset": manifest.toolset,
                "risk": manifest.risk,
                "default_enabled": manifest.default_enabled,
                "registered": adapter is not None,
            }
            if adapter is None:
                entry["available"] = False
                entry["reason"] = self._skipped.get(name, "not registered")
            elif probe:
                result = await adapter.probe()
                entry["available"] = bool(result.get("available", False))
                entry["detail"] = result.get("detail", {})
                if not entry["available"]:
                    entry["reason"] = result.get("reason", "environment")
            else:
                entry["available"] = True
            report[name] = entry
        return report

    def capabilities(self) -> List[Dict[str, Any]]:
        """Return capability descriptors for registered connectors."""
        return [adapter.capabilities() for adapter in self._adapters.values()]


# Process-wide default registry, populated lazily by the server at startup.
_default_registry: Optional[ConnectorRegistry] = None


def get_registry(manifest_dir: Optional[str | Path] = None) -> ConnectorRegistry:
    """Return the process-wide registry, creating it on first use."""
    global _default_registry
    if _default_registry is None:
        _default_registry = ConnectorRegistry(manifest_dir)
        _default_registry.discover()
    return _default_registry


def reset_registry() -> None:
    """Drop the cached registry (tests / manifest changes)."""
    global _default_registry
    _default_registry = None


__all__ = ["ConnectorRegistry", "get_registry", "reset_registry"]
