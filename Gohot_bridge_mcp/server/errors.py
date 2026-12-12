"""Error types and error-code helpers for the Godot Bridge MCP server.

All failures that reach an MCP tool are normalised into the shared envelope:

    {"ok": False, "data": None,
     "error": {"code": int, "message": str, "hint": str,
               "context": {}, "category": str}}

``category`` is one of four fixed values (D14 / PROTOCOL §5): ``environment``,
``version``, ``operation``, ``parse``. Code values never change; the category is
derived from them by :data:`CODE_CATEGORY`. The same four categories are emitted
by the Godot side (``core/errors.gd``).
"""

from typing import Any, Dict, List, Optional

# Protocol error codes, see PROTOCOL.md section 5.
JSON_PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

NO_ACTIVE_SCENE = 1001
NODE_NOT_FOUND = 1002
PROPERTY_NOT_FOUND = 1003
CODEC_MISMATCH = 1004
PATH_OUTSIDE_PROJECT = 1005
RESOURCE_NOT_FOUND = 1006
SCRIPT_COMPILE_ERROR = 1007
RUNTIME_NOT_RUNNING = 1008
UNDO_FAILED = 1009
TIMEOUT = 1010
AUTH_FAILED = 1011
PERMISSION_DENIED = 1012
FILE_EXISTS = 1013
UNSUPPORTED = 1014

# Code used by the Python side when the bridge itself fails (never from Godot).
TRANSPORT_ERROR = 1010
BRIDGE_ERROR = 1020

ERROR_NAMES: Dict[int, str] = {
    JSON_PARSE_ERROR: "json_parse_error",
    INVALID_REQUEST: "invalid_request",
    METHOD_NOT_FOUND: "method_not_found",
    INVALID_PARAMS: "invalid_params",
    INTERNAL_ERROR: "internal_error",
    NO_ACTIVE_SCENE: "no_active_scene",
    NODE_NOT_FOUND: "node_not_found",
    PROPERTY_NOT_FOUND: "property_not_found",
    CODEC_MISMATCH: "codec_mismatch",
    PATH_OUTSIDE_PROJECT: "path_outside_project",
    RESOURCE_NOT_FOUND: "resource_not_found",
    SCRIPT_COMPILE_ERROR: "script_compile_error",
    RUNTIME_NOT_RUNNING: "runtime_not_running",
    UNDO_FAILED: "undo_failed",
    TIMEOUT: "timeout",
    AUTH_FAILED: "auth_failed",
    PERMISSION_DENIED: "permission_denied",
    FILE_EXISTS: "file_exists",
    UNSUPPORTED: "unsupported",
    BRIDGE_ERROR: "bridge_error",
}

_MAX_TRACE_ENTRIES = 8

# The four fixed error categories (D14 / PROTOCOL.md §5). No fifth category.
CATEGORY_ENVIRONMENT = "environment"
CATEGORY_VERSION = "version"
CATEGORY_OPERATION = "operation"
CATEGORY_PARSE = "parse"
VALID_CATEGORIES = frozenset(
    {CATEGORY_ENVIRONMENT, CATEGORY_VERSION, CATEGORY_OPERATION, CATEGORY_PARSE}
)

# Every protocol code value stays unchanged; only a code -> category lookup is
# added. Codes not listed fall back to ``operation`` via ``category_for_code``.
CODE_CATEGORY: Dict[int, str] = {
    JSON_PARSE_ERROR: CATEGORY_PARSE,
    INVALID_REQUEST: CATEGORY_PARSE,
    METHOD_NOT_FOUND: CATEGORY_PARSE,
    INVALID_PARAMS: CATEGORY_PARSE,
    INTERNAL_ERROR: CATEGORY_OPERATION,
    NO_ACTIVE_SCENE: CATEGORY_OPERATION,
    NODE_NOT_FOUND: CATEGORY_OPERATION,
    PROPERTY_NOT_FOUND: CATEGORY_OPERATION,
    CODEC_MISMATCH: CATEGORY_PARSE,
    PATH_OUTSIDE_PROJECT: CATEGORY_PARSE,
    RESOURCE_NOT_FOUND: CATEGORY_ENVIRONMENT,
    SCRIPT_COMPILE_ERROR: CATEGORY_PARSE,
    RUNTIME_NOT_RUNNING: CATEGORY_ENVIRONMENT,
    UNDO_FAILED: CATEGORY_OPERATION,
    TIMEOUT: CATEGORY_ENVIRONMENT,  # 124 -> environment (Q7)
    AUTH_FAILED: CATEGORY_ENVIRONMENT,
    PERMISSION_DENIED: CATEGORY_ENVIRONMENT,
    FILE_EXISTS: CATEGORY_OPERATION,
    UNSUPPORTED: CATEGORY_VERSION,
    BRIDGE_ERROR: CATEGORY_ENVIRONMENT,
}

# Public ABI: stable process exit codes -> category (D14 / §5.5).
EXIT_CODE_CATEGORY: Dict[int, str] = {
    127: CATEGORY_ENVIRONMENT,  # CLI/tool not found
    124: CATEGORY_ENVIRONMENT,  # timeout
    3: CATEGORY_VERSION,
    4: CATEGORY_OPERATION,
    5: CATEGORY_PARSE,
}

# Symbolic aliases used by the transport ABI (T06).
EXIT_ENVIRONMENT = 127
EXIT_TIMEOUT = 124
EXIT_VERSION = 3
EXIT_OPERATION = 4
EXIT_PARSE = 5


def category_for_code(code: int) -> str:
    """Return the fixed category for a protocol error code (default operation)."""
    return CODE_CATEGORY.get(int(code), CATEGORY_OPERATION)


def category_for_exit_code(exit_code: int) -> str:
    """Return the fixed category for a process exit code (default operation)."""
    return EXIT_CODE_CATEGORY.get(int(exit_code), CATEGORY_OPERATION)


class GodotError(Exception):
    """An error reported by the Godot editor or by the transport layer.

    Attributes:
        code: Protocol error code (see PROTOCOL.md section 5).
        message: Human readable message, always English.
        hint: Actionable suggestion for the agent, may be empty.
        context: Extra JSON-safe details (path, property, method, ...).
        trace: Up to 8 short GDScript source references.
        category: One of the four fixed categories; derived from *code* unless
            explicitly supplied (e.g. by a connector wrapping a native error).
    """

    def __init__(
        self,
        code: int,
        message: str,
        hint: str = "",
        context: Optional[Dict[str, Any]] = None,
        trace: Optional[List[str]] = None,
        category: Optional[str] = None,
    ) -> None:
        self.code = int(code)
        self.message = str(message)
        self.hint = str(hint)
        self.context: Dict[str, Any] = dict(context or {})
        self.trace: List[str] = [str(item) for item in (trace or [])][:_MAX_TRACE_ENTRIES]
        self.category = category if category in VALID_CATEGORIES else category_for_code(self.code)
        super().__init__(self.message)

    @property
    def name(self) -> str:
        """Symbolic name of the error code, e.g. ``node_not_found``."""
        return ERROR_NAMES.get(self.code, "unknown_error")

    def to_dict(self) -> Dict[str, Any]:
        """Convert to the shared error envelope (no traceback, no trace leak)."""
        return {
            "ok": False,
            "data": None,
            "error": {
                "code": self.code,
                "message": self.message,
                "hint": self.hint,
                "context": self.context,
                "category": self.category,
            },
        }

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"GodotError(code={self.code}, message={self.message!r})"


class AuthError(GodotError):
    """Raised when the editor rejects the handshake token."""

    def __init__(
        self,
        message: str = "authentication failed",
        hint: str = "Read the token from <project>/.godot/mcp_bridge.json or set GODOT_MCP_TOKEN.",
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(AUTH_FAILED, message, hint, context)


class ConfigError(GodotError):
    """Raised when no usable bridge configuration can be resolved."""

    def __init__(
        self,
        message: str,
        hint: str = "Start the Godot editor with the Godot Bridge plugin enabled.",
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(INTERNAL_ERROR, message, hint, context)


class BridgeTimeoutError(GodotError):
    """Raised when an RPC does not answer within its deadline."""

    def __init__(self, method: str, timeout: float) -> None:
        super().__init__(
            TIMEOUT,
            f"'{method}' timed out after {timeout:g}s",
            "The editor may be busy. Retry, or raise the timeout argument.",
            {"method": method, "timeout": timeout},
        )


def internal_error(exc: BaseException) -> GodotError:
    """Wrap an unexpected Python exception without leaking a traceback."""
    detail = str(exc).strip() or repr(exc)
    return GodotError(BRIDGE_ERROR, f"{type(exc).__name__}: {detail}")


def error_payload(exc: BaseException) -> Dict[str, Any]:
    """Return the MCP error payload for any exception."""
    if isinstance(exc, GodotError):
        return exc.to_dict()
    return internal_error(exc).to_dict()


__all__ = [
    "AuthError",
    "BRIDGE_ERROR",
    "BridgeTimeoutError",
    "CODE_CATEGORY",
    "ConfigError",
    "ERROR_NAMES",
    "EXIT_ENVIRONMENT",
    "EXIT_OPERATION",
    "EXIT_PARSE",
    "EXIT_TIMEOUT",
    "EXIT_VERSION",
    "EXIT_CODE_CATEGORY",
    "GodotError",
    "TIMEOUT",
    "VALID_CATEGORIES",
    "category_for_code",
    "category_for_exit_code",
    "error_payload",
    "internal_error",
]
