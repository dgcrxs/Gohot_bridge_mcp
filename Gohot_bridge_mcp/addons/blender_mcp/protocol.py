"""Blender JSON-RPC 2.0 style wire protocol (PLAN §5.3 / D20).

Framing: one compact JSON object followed by a newline ``\\n``. The first frame
on a connection MUST be an auth frame; subsequent frames are method calls.

    request : {"jsonrpc":"2.0","id":7,"method":"create_object","params":{...},"timeout":30}
    auth    : {"jsonrpc":"2.0","id":"auth","method":"auth","params":{"token":"..."}}
    success : {"jsonrpc":"2.0","id":7,"result":{"ok":true,"data":{...}},"error":null}
    failure : {"jsonrpc":"2.0","id":7,"result":null,"error":{"code":12,"message":...,
               "hint":...,"context":...,"trace":"...","category":"environment"}}

This module is pure standard library (no bpy) so it can be statically checked
and unit-tested outside Blender.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

JSONRPC_VERSION = "2.0"
FRAME_DELIMITER = b"\n"
DEFAULT_MAX_BYTES = 1024 * 1024
DEFAULT_TIMEOUT = 30.0

# Addon-side protocol error codes (independent of the 17 MCP tool codes; the
# adapter maps these onto GodotError via the four categories).
ERR_PARSE = -32700
ERR_INVALID_REQUEST = -32600
ERR_METHOD_NOT_FOUND = -32601
ERR_INVALID_PARAMS = -32602
ERR_INTERNAL = -32603
ERR_TOKEN_MISMATCH = 12
ERR_UNSUPPORTED_VERSION = 13
ERR_BPY_FAILED = 14
ERR_TIMEOUT = 15

CATEGORY_ENVIRONMENT = "environment"
CATEGORY_VERSION = "version"
CATEGORY_OPERATION = "operation"
CATEGORY_PARSE = "parse"
VALID_CATEGORIES = frozenset(
    {CATEGORY_ENVIRONMENT, CATEGORY_VERSION, CATEGORY_OPERATION, CATEGORY_PARSE}
)

# code -> category lookup (mirrors §5.3 error mapping).
CODE_CATEGORY: Dict[int, str] = {
    ERR_PARSE: CATEGORY_PARSE,
    ERR_INVALID_REQUEST: CATEGORY_PARSE,
    ERR_METHOD_NOT_FOUND: CATEGORY_PARSE,
    ERR_INVALID_PARAMS: CATEGORY_PARSE,
    ERR_INTERNAL: CATEGORY_OPERATION,
    ERR_TOKEN_MISMATCH: CATEGORY_ENVIRONMENT,
    ERR_UNSUPPORTED_VERSION: CATEGORY_VERSION,
    ERR_BPY_FAILED: CATEGORY_OPERATION,
    ERR_TIMEOUT: CATEGORY_ENVIRONMENT,
}


class FrameError(ValueError):
    """Raised when a frame violates the wire contract (category ``parse``)."""

    def __init__(self, message: str, code: int = ERR_PARSE) -> None:
        super().__init__(message)
        self.code = code


def category_for_code(code: int) -> str:
    """Return the fixed category for an addon protocol code."""
    return CODE_CATEGORY.get(int(code), CATEGORY_OPERATION)


def make_error(
    code: int,
    message: str,
    hint: str = "",
    context: Optional[Dict[str, Any]] = None,
    trace: str = "",
) -> Dict[str, Any]:
    """Build the error object carried in a failure response."""
    return {
        "code": int(code),
        "message": str(message),
        "hint": str(hint),
        "context": dict(context or {}),
        "trace": str(trace),
        "category": category_for_code(code),
    }


def encode_frame(payload: Dict[str, Any]) -> bytes:
    """Serialise *payload* as one newline-terminated JSON frame."""
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return body + FRAME_DELIMITER


def decode_frame(raw: bytes, max_bytes: int = DEFAULT_MAX_BYTES) -> Dict[str, Any]:
    """Decode one newline-terminated frame, raising :class:`FrameError`.

    Args:
        raw: Bytes ending with ``\\n`` (a trailing newline is optional here so
            a buffered reader can pass the exact chunk it read).
        max_bytes: Hard size cap; oversized frames are rejected as ``parse``.
    Returns:
        dict: the decoded JSON object.
    """
    if len(raw) > max_bytes:
        raise FrameError(f"frame exceeds {max_bytes} bytes", ERR_PARSE)
    text = raw.decode("utf-8", errors="strict") if isinstance(raw, (bytes, bytearray)) else str(raw)
    text = text.rstrip("\r\n")
    if not text:
        raise FrameError("empty frame", ERR_PARSE)
    try:
        payload = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FrameError(f"malformed JSON frame: {exc}", ERR_PARSE) from exc
    if not isinstance(payload, dict):
        raise FrameError("frame must be a JSON object", ERR_INVALID_REQUEST)
    return payload


def build_request(
    request_id: Any,
    method: str,
    params: Optional[Dict[str, Any]] = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> Dict[str, Any]:
    """Build a method-call request frame object."""
    return {
        "jsonrpc": JSONRPC_VERSION,
        "id": request_id,
        "method": str(method),
        "params": dict(params or {}),
        "timeout": float(timeout),
    }


def build_auth(token: str) -> Dict[str, Any]:
    """Build the mandatory first-frame auth object."""
    return {"jsonrpc": JSONRPC_VERSION, "id": "auth", "method": "auth", "params": {"token": str(token)}}


def validate_request(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validate a decoded request, returning it or raising :class:`FrameError`."""
    if payload.get("jsonrpc") != JSONRPC_VERSION:
        raise FrameError("jsonrpc must be '2.0'", ERR_INVALID_REQUEST)
    if "id" not in payload:
        raise FrameError("missing request id", ERR_INVALID_REQUEST)
    method = payload.get("method")
    if not isinstance(method, str) or not method:
        raise FrameError("method must be a non-empty string", ERR_INVALID_REQUEST)
    params = payload.get("params", {})
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise FrameError("params must be an object", ERR_INVALID_PARAMS)
    payload["params"] = params
    return payload


def is_auth_frame(payload: Dict[str, Any]) -> bool:
    """True when *payload* is the handshake auth frame."""
    return str(payload.get("method", "")) == "auth"


def success_response(request_id: Any, data: Any) -> Dict[str, Any]:
    """Build a success response with the shared ``{ok, data}`` result envelope."""
    return {
        "jsonrpc": JSONRPC_VERSION,
        "id": request_id,
        "result": {"ok": True, "data": data},
        "error": None,
    }


def failure_response(request_id: Any, error: Dict[str, Any]) -> Dict[str, Any]:
    """Build a failure response carrying a categorised error object."""
    return {
        "jsonrpc": JSONRPC_VERSION,
        "id": request_id,
        "result": None,
        "error": dict(error),
    }


def decode_response(payload: Dict[str, Any]) -> Any:
    """Extract the business result from a response, raising a native error dict.

    Used by the Python adapter. The returned value on success is the inner
    ``data`` object; on failure a ``WireError`` is raised carrying the full
    categorised error object for the adapter to map.
    """
    error = payload.get("error")
    if isinstance(error, dict):
        raise WireError(error)
    result = payload.get("result")
    if isinstance(result, dict) and result.get("ok") is True:
        return result.get("data")
    # Tolerate a plain result object from older addon builds.
    return result


class WireError(Exception):
    """An error object received from the Blender addon wire."""

    def __init__(self, error: Dict[str, Any]) -> None:
        self.error = dict(error)
        self.code = int(error.get("code", ERR_INTERNAL))
        self.message = str(error.get("message", "blender error"))
        self.hint = str(error.get("hint", ""))
        self.context = dict(error.get("context") or {})
        self.category = str(error.get("category", CATEGORY_OPERATION))
        super().__init__(self.message)


__all__ = [
    "CATEGORY_ENVIRONMENT",
    "CATEGORY_OPERATION",
    "CATEGORY_PARSE",
    "CATEGORY_VERSION",
    "CODE_CATEGORY",
    "DEFAULT_MAX_BYTES",
    "DEFAULT_TIMEOUT",
    "ERR_BPY_FAILED",
    "ERR_INTERNAL",
    "ERR_INVALID_PARAMS",
    "ERR_INVALID_REQUEST",
    "ERR_METHOD_NOT_FOUND",
    "ERR_PARSE",
    "ERR_TIMEOUT",
    "ERR_TOKEN_MISMATCH",
    "ERR_UNSUPPORTED_VERSION",
    "FRAME_DELIMITER",
    "JSONRPC_VERSION",
    "FrameError",
    "WireError",
    "build_auth",
    "build_request",
    "category_for_code",
    "decode_frame",
    "decode_response",
    "encode_frame",
    "failure_response",
    "is_auth_frame",
    "make_error",
    "success_response",
    "validate_request",
]
