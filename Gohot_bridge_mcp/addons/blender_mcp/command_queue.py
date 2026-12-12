"""Main-thread command pump for the Blender addon (PLAN §5.3 / D20).

Blender's ``bpy`` API is NOT thread-safe. The socket thread only decodes frames
and submits them here; every actual ``bpy`` operation runs on the main thread
via ``bpy.app.timers.register``. Results are written back to the waiting socket
thread through a per-request ``threading.Event``.

No bpy import at module scope: :func:`set_timer_driver` injects the timer
register/unregister callables from the addon entry point, so this module is
unit-testable outside Blender.
"""

from __future__ import annotations

import logging
import queue
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

from . import protocol

logger = logging.getLogger("blender_mcp.queue")

# Number of commands drained per timer tick (keeps the UI responsive).
BATCH_PER_TICK = 8
PUMP_INTERVAL = 0.05

# Dispatcher signature: (method, params) -> business data dict. Raises
# protocol.WireError / Exception on failure.
Dispatcher = Callable[[str, Dict[str, Any]], Any]


@dataclass
class _Pending:
    """One queued command and its cross-thread result slot."""

    request_id: Any
    method: str
    params: Dict[str, Any]
    done: threading.Event = field(default_factory=threading.Event)
    result: Any = None
    error: Optional[Dict[str, Any]] = None


class CommandQueue:
    """Thread-safe queue bridging socket threads to the Blender main thread."""

    def __init__(self) -> None:
        self._incoming: "queue.Queue[_Pending]" = queue.Queue()
        self._lock = threading.Lock()
        self._by_id: Dict[str, _Pending] = {}
        self._dispatcher: Optional[Dispatcher] = None
        self._timer_register: Optional[Callable[..., Any]] = None
        self._timer_unregister: Optional[Callable[..., Any]] = None
        self._timer_handle: Any = None
        self._running = False

    # ------------------------------------------------------------- wiring
    def set_dispatcher(self, dispatcher: Dispatcher) -> None:
        """Install the method -> bpy-ops dispatcher (called by addon.py)."""
        self._dispatcher = dispatcher

    def set_timer_driver(
        self,
        register: Callable[..., Any],
        unregister: Callable[..., Any],
    ) -> None:
        """Inject ``bpy.app.timers`` register/unregister callables."""
        self._timer_register = register
        self._timer_unregister = unregister

    # -------------------------------------------------------------- runtime
    def start(self) -> None:
        """Register the pump timer on the Blender main thread."""
        if self._running or self._timer_register is None:
            return
        self._running = True
        self._timer_handle = self._timer_register(self.pump, first_interval=PUMP_INTERVAL)

    def stop(self) -> None:
        """Unregister the pump timer and fail any pending requests."""
        self._running = False
        if self._timer_handle is not None and self._timer_unregister is not None:
            try:
                self._timer_unregister(self._timer_handle)
            except Exception as exc:  # noqa: BLE001 - best effort shutdown
                logger.debug("timer unregister failed: %s", exc)
        self._timer_handle = None
        with self._lock:
            pending = list(self._by_id.values())
            self._by_id.clear()
        for item in pending:
            item.error = protocol.make_error(
                protocol.ERR_INTERNAL, "addon stopped", "Restart the Blender addon.", {"stage": "queue"}
            )
            item.done.set()

    # ---------------------------------------------------- socket-thread side
    def submit(
        self,
        request_id: Any,
        method: str,
        params: Dict[str, Any],
        timeout: float = protocol.DEFAULT_TIMEOUT,
    ) -> Dict[str, Any]:
        """Enqueue a command and block until the main thread writes a result.

        Called ONLY from the socket thread. Never touches bpy. Returns a raw
        response-shaped dict ``{"result": ..., "error": ...}`` for the caller to
        serialise.
        """
        key = str(uuid.uuid4())
        item = _Pending(request_id=request_id, method=method, params=dict(params))
        with self._lock:
            self._by_id[key] = item
        self._incoming.put(item)
        if not item.done.wait(max(0.1, float(timeout))):
            with self._lock:
                self._by_id.pop(key, None)
            item.error = protocol.make_error(
                protocol.ERR_TIMEOUT,
                f"command '{method}' timed out after {timeout:g}s",
                "The Blender main thread may be busy; retry the read after it settles.",
                {"stage": "queue", "method": method},
            )
            return {"result": None, "error": item.error}
        with self._lock:
            self._by_id.pop(key, None)
        return {"result": item.result, "error": item.error}

    # ---------------------------------------------------- main-thread side
    def pump(self) -> float:
        """Drain up to BATCH_PER_TICK commands on the main thread.

        Registered with ``bpy.app.timers``; returning the interval keeps the
        timer alive. All bpy operations happen here, never in the socket thread.
        """
        for _ in range(BATCH_PER_TICK):
            try:
                item = self._incoming.get_nowait()
            except queue.Empty:
                break
            self._execute(item)
        return PUMP_INTERVAL if self._running else 0.0

    def _execute(self, item: _Pending) -> None:
        """Run one command through the dispatcher and publish its result."""
        if self._dispatcher is None:
            item.error = protocol.make_error(
                protocol.ERR_INTERNAL, "no dispatcher installed", "Reload the Blender addon.", {"stage": "queue"}
            )
            item.done.set()
            return
        try:
            item.result = self._dispatcher(item.method, item.params)
            item.error = None
        except protocol.WireError as exc:
            item.result = None
            item.error = exc.error
        except Exception as exc:  # noqa: BLE001 - bpy failure -> operation
            logger.exception("blender op '%s' failed", item.method)
            item.result = None
            item.error = protocol.make_error(
                protocol.ERR_BPY_FAILED,
                f"{type(exc).__name__}: {exc}",
                "Check the Blender console; the operation failed on the main thread.",
                {"stage": "bpy", "method": item.method},
                trace=item.method,
            )
        finally:
            item.done.set()


# Process-wide queue used by the socket server and the addon dispatcher.
_default_queue: Optional[CommandQueue] = None


def get_queue() -> CommandQueue:
    """Return the process-wide command queue, creating it on first use."""
    global _default_queue
    if _default_queue is None:
        _default_queue = CommandQueue()
    return _default_queue


def reset_queue() -> None:
    """Drop the cached queue (tests / addon reload)."""
    global _default_queue
    _default_queue = None


__all__ = ["BATCH_PER_TICK", "PUMP_INTERVAL", "CommandQueue", "Dispatcher", "get_queue", "reset_queue"]
