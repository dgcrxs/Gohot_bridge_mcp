"""Loopback-only socket server for the Blender addon (PLAN §5.3 / D20).

Thread discipline (critical): the accept thread and per-client handler threads
ONLY do socket I/O, protocol decode/encode and queue submission. They NEVER
call ``bpy``. All bpy work is drained by :class:`command_queue.CommandQueue` on
the Blender main thread via ``bpy.app.timers``.
"""

from __future__ import annotations

import logging
import socket
import threading
from typing import Any, Dict, Optional, Set

from . import compat, protocol
from .command_queue import CommandQueue

logger = logging.getLogger("blender_mcp.socket")

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9876
LISTEN_BACKLOG = 8
READ_CHUNK = 65536


class LoopbackSocketServer:
    """TCP server bound strictly to 127.0.0.1 with token handshake."""

    def __init__(
        self,
        port: int = DEFAULT_PORT,
        token: str = "",
        queue: Optional[CommandQueue] = None,
        host: str = DEFAULT_HOST,
    ) -> None:
        # Security (D20): refuse anything but loopback.
        if host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("Blender bridge only binds to loopback (127.0.0.1)")
        self.host = "127.0.0.1" if host in {"localhost", "::1"} else host
        self.port = int(port)
        self.token = str(token)
        self.queue = queue if queue is not None else CommandQueue()
        self._sock: Optional[socket.socket] = None
        self._accept_thread: Optional[threading.Thread] = None
        self._clients: Set[threading.Thread] = set()
        self._clients_lock = threading.Lock()
        self._running = False

    # -------------------------------------------------------------- lifecycle
    def start(self) -> bool:
        """Bind and start the accept loop. Returns True on success."""
        if self._running:
            return True
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.settimeout(0.5)
        try:
            sock.bind((self.host, self.port))
            sock.listen(LISTEN_BACKLOG)
        except OSError as exc:
            sock.close()
            logger.error("cannot bind %s:%d: %s", self.host, self.port, exc)
            return False
        self._sock = sock
        self._running = True
        self._accept_thread = threading.Thread(
            target=self._accept_loop, name="blender-mcp-accept", daemon=True
        )
        self._accept_thread.start()
        logger.info("Blender MCP listening on %s:%d", self.host, self.port)
        return True

    def stop(self) -> None:
        """Stop accepting, close all clients and join threads."""
        self._running = False
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:  # pragma: no cover
                pass
            self._sock = None
        if self._accept_thread is not None and self._accept_thread.is_alive():
            self._accept_thread.join(timeout=2.0)
        self._accept_thread = None
        with self._clients_lock:
            clients = list(self._clients)
        for client in clients:
            if client.is_alive():
                client.join(timeout=2.0)

    @property
    def is_running(self) -> bool:
        """True while the accept loop is active."""
        return self._running

    @property
    def bound_port(self) -> int:
        """The actual bound port (may differ when 0 was requested)."""
        if self._sock is None:
            return self.port
        return int(self._sock.getsockname()[1])

    # ----------------------------------------------------------- accept loop
    def _accept_loop(self) -> None:
        """Accept connections until stopped; never touches bpy."""
        while self._running and self._sock is not None:
            try:
                conn, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            thread = threading.Thread(
                target=self._client_loop,
                args=(conn,),
                name="blender-mcp-client",
                daemon=True,
            )
            with self._clients_lock:
                self._clients.add(thread)
            thread.start()

    # ---------------------------------------------------------- client loop
    def _client_loop(self, conn: socket.socket) -> None:
        """Serve one client: handshake then a loop of request frames."""
        buffer = bytearray()
        authenticated = False
        try:
            while self._running:
                chunk = conn.recv(READ_CHUNK)
                if not chunk:
                    break
                buffer.extend(chunk)
                while b"\n" in buffer:
                    line, _, rest = bytes(buffer).partition(b"\n")
                    buffer = bytearray(rest)
                    response, authenticated = self._handle_frame(line, authenticated)
                    conn.sendall(protocol.encode_frame(response))
                    # A failed handshake terminates the connection (§5.3).
                    if response.get("error") is not None and not authenticated:
                        return
        except (OSError, protocol.FrameError) as exc:
            logger.debug("client loop ended: %s", exc)
        finally:
            try:
                conn.close()
            except OSError:  # pragma: no cover
                pass
            current = threading.current_thread()
            with self._clients_lock:
                self._clients.discard(current)

    def _handle_frame(self, line: bytes, authenticated: bool) -> tuple:
        """Decode + dispatch one frame; return ``(response, new_authenticated)``.

        NO bpy access occurs here -- method calls are handed to the queue.
        """
        try:
            payload = protocol.decode_frame(line)
            request = protocol.validate_request(payload)
        except protocol.FrameError as exc:
            response = protocol.failure_response(
                0, protocol.make_error(exc.code, str(exc), context={"stage": "frame"})
            )
            return response, authenticated

        request_id = request.get("id")
        method = str(request.get("method", ""))
        params = request.get("params", {})
        timeout = float(request.get("timeout", protocol.DEFAULT_TIMEOUT))

        # Enforce handshake before any method call.
        if not authenticated and method != "auth":
            response = protocol.failure_response(
                request_id,
                protocol.make_error(
                    protocol.ERR_TOKEN_MISMATCH,
                    "authentication required",
                    "Send the auth frame first.",
                    {"stage": "handshake"},
                ),
            )
            return response, False

        if method == "auth":
            supplied = str(params.get("token", ""))
            if supplied != self.token:
                response = protocol.failure_response(
                    request_id,
                    protocol.make_error(
                        protocol.ERR_TOKEN_MISMATCH,
                        "token mismatch",
                        "Check the token in addon preferences / GODOT_MCP_BLENDER_TOKEN.",
                        {"stage": "handshake"},
                    ),
                )
                return response, False
            # Version check belongs to the handshake (version category).
            if not compat.is_supported():
                response = protocol.failure_response(
                    request_id,
                    protocol.make_error(
                        protocol.ERR_UNSUPPORTED_VERSION,
                        f"Blender {compat.version_string()} is unsupported",
                        "Use Blender 3.x/4.x/5.x (2.79 has been dropped).",
                        {"stage": "handshake", "version": compat.version_string()},
                    ),
                )
                return response, False
            return protocol.success_response(request_id, {"authenticated": True}), True

        raw = self.queue.submit(request_id, method, params, timeout)
        if raw.get("error") is not None:
            return protocol.failure_response(request_id, raw["error"]), authenticated
        return protocol.success_response(request_id, raw.get("result")), authenticated


__all__ = ["DEFAULT_HOST", "DEFAULT_PORT", "LoopbackSocketServer"]
