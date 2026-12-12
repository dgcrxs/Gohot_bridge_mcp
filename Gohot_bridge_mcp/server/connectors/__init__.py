"""Pluggable connector base: manifest discovery, adapters and registry.

This package provides the extension surface described in PLAN §5.1/§5.2:

* :mod:`server.connectors.manifest` - schema, loading and validation.
* :mod:`server.connectors.base` - the abstract :class:`ConnectorAdapter`.
* :mod:`server.connectors.registry` - dynamic discovery and registration.

Blender / pipeline adapters are added in a later batch; importing this package
never requires them to exist yet.
"""

from .manifest import (
    VALID_ACCESSES,
    VALID_CATEGORIES,
    VALID_RISKS,
    ConnectorManifest,
    default_enabled_for_risk,
    discover_manifests,
)

__all__ = [
    "ConnectorManifest",
    "VALID_CATEGORIES",
    "VALID_ACCESSES",
    "VALID_RISKS",
    "default_enabled_for_risk",
    "discover_manifests",
]
