"""Transport ABI tests: --transport / --http alias / --schema / exit codes (R4/R7/R8).

All checks avoid starting a real MCP server: version/schema/invalid-value paths
return from ``main()`` before the serve loop, and the value-resolution paths are
exercised through the config helpers and the argparse parser directly.
"""

from typing import Any, Dict

import pytest

from server import __version__
from server.config import (
    DEFAULT_HTTP_PORT,
    VALID_TRANSPORTS,
    parse_transport,
    resolve_transport,
)
from server.errors import EXIT_PARSE
from server.server import build_parser, main


def test_transport_choices_are_the_three_documented_values() -> None:
    """Only stdio/http/sse are valid transport names."""
    assert tuple(VALID_TRANSPORTS) == ("stdio", "http", "sse")
    for name in VALID_TRANSPORTS:
        assert parse_transport(name) == name
    assert parse_transport(None) == "stdio"
    assert parse_transport("  SSE  ") == "sse"
    assert parse_transport("streamable-http") == "http"  # SDK alias tolerated


def test_invalid_transport_raises_value_error() -> None:
    """An unknown transport is rejected at parse time."""
    with pytest.raises(ValueError):
        parse_transport("websocket")


def test_http_alias_selects_http_and_is_deprecated() -> None:
    """``--http`` is a deprecated alias that selects HTTP mode."""
    resolved = resolve_transport(http_alias=None)
    assert resolved.transport == "stdio"
    aliased = resolve_transport(http_alias=f"127.0.0.1:{DEFAULT_HTTP_PORT}")
    assert aliased.transport == "http"
    assert aliased.deprecated_http is True


def test_explicit_transport_beats_http_alias() -> None:
    """An explicit --transport wins over the deprecated --http alias.

    The alias still supplies host:port and flags a deprecation warning, but it
    must never override the transport selected by --transport.
    """
    resolved = resolve_transport(cli_transport="sse", http_alias="9000")
    assert resolved.transport == "sse"  # CLI transport wins
    assert resolved.port == 9000  # alias still supplies host:port


def test_port_is_configurable() -> None:
    """Host:port from --http / override / env are all honoured."""
    from_http = resolve_transport(http_alias="0.0.0.0:8123")
    assert from_http.host == "0.0.0.0" and from_http.port == 8123
    from_bare_port = resolve_transport(http_alias="7777")
    assert from_bare_port.host == "127.0.0.1" and from_bare_port.port == 7777
    from_override = resolve_transport(cli_transport="http", port_override=9999)
    assert from_override.port == 9999


def test_parser_accepts_all_new_flags() -> None:
    """CLI exposes --transport/--http/--toolset/--schema/--version."""
    parser = build_parser()
    args = parser.parse_args([
        "--transport", "sse", "--toolset", "core,edit", "--schema",
    ])
    assert args.transport == "sse"
    assert args.toolset == "core,edit"
    assert args.schema is True
    alias_args = parser.parse_args(["--http"])
    assert alias_args.http is not None


def test_version_output_is_2_1_0(capsys: pytest.CaptureFixture[str]) -> None:
    """``--version`` prints the product version 2.1.0 and exits 0."""
    code = main(["--version"])
    out = capsys.readouterr().out
    assert code == 0
    assert __version__ == "2.1.0"
    assert "2.1.0" in out
    assert "protocol 2.0" in out


def test_schema_output_is_parseable(capsys: pytest.CaptureFixture[str]) -> None:
    """``--schema`` prints one JSON object with the typed models."""
    code = main(["--schema"])
    out = capsys.readouterr().out.strip()
    assert code == 0
    assert out.count("\n") == 0, "schema must be a single JSON line"
    import json

    schemas: Dict[str, Any] = json.loads(out)
    assert {"Error", "Envelope", "Capabilities"} <= set(schemas)
    assert schemas["Envelope"]["type"] == "object"


def test_invalid_transport_maps_to_exit_code_5(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An invalid --transport returns the stable parse exit code 5, no serve."""
    monkeypatch.delenv("GODOT_MCP_TRANSPORT", raising=False)
    code = main(["--transport", "nope"])
    assert code == EXIT_PARSE == 5
