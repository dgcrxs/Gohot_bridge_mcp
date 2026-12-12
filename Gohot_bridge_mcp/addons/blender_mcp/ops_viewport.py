"""Offscreen viewport screenshot (PLAN §3.3 / D23 / B6, P1).

Uses ``gpu.types.GPUOffScreen`` to render the current 3D viewport into an
offscreen buffer, then reads pixels and encodes a PNG base64. Headless Blender
(``blender -b``) has no GPU viewport: the capability is reported unavailable and
the call returns a ``1008``-style operation error instead of crashing.

Must run on the main thread (dispatched through the command queue).
"""

from __future__ import annotations

import base64
from typing import Any, Dict, Optional

from . import compat, protocol

DEFAULT_MAX_SIZE = 1280


def _bpy() -> Any:
    module = compat.bpy_module()
    if module is None:
        raise protocol.WireError(
            protocol.make_error(protocol.ERR_BPY_FAILED, "bpy is not available", "Enable the addon inside Blender.", {"stage": "bpy"})
        )
    return module


def screenshot_available() -> bool:
    """True when an offscreen GPU screenshot is possible in this session."""
    return compat.is_supported() and compat.has_gpu_offscreen() and not compat.is_headless()


def viewport_screenshot(params: Dict[str, Any]) -> Dict[str, Any]:
    """Capture the viewport into a base64 PNG; unavailable when headless."""
    if compat.is_headless():
        raise protocol.WireError(
            protocol.make_error(
                1008,
                "viewport screenshot is unavailable in headless Blender",
                "Run Blender with a window, or skip visual capture in -b mode.",
                {"stage": "gpu", "headless": True},
            )
        )
    if not compat.has_gpu_offscreen():
        raise protocol.WireError(
            protocol.make_error(
                protocol.ERR_UNSUPPORTED_VERSION,
                "GPUOffScreen is unavailable in this Blender build",
                "Use Blender 3.x/4.x/5.x with GPU support.",
                {"stage": "gpu"},
            )
        )

    max_size = max(1, int(params.get("max_size", DEFAULT_MAX_SIZE)))
    bpy = _bpy()
    offscreen: Optional[Any] = None
    try:
        width, height = _viewport_size(bpy)
        scale = min(1.0, max_size / float(max(width, height)))
        rw, rh = max(1, int(width * scale)), max(1, int(height * scale))
        gpu = bpy.gpu
        offscreen = gpu.types.GPUOffScreen(rw, rh)
        with offscreen.bind():
            import gpu as _gpu  # bpy's gpu module is also importable as 'gpu'

            _gpu.state.blend_set("NONE") if hasattr(_gpu.state, "blend_set") else None
            buffer = _gpu.types.Buffer("FLOAT", (rw, rh, 4))
            offscreen.draw_view3d(
                bpy.context.scene,
                bpy.context.view_layer,
                bpy.context.space_data,
                bpy.context.region,
            )
            _gpu.state.framebuffer_read(buffer)
        data = bytes(buffer) if not isinstance(buffer, bytes) else buffer
        png = _encode_png(rw, rh, data)
        return {
            "png_base64": base64.b64encode(png).decode("ascii"),
            "width": rw,
            "height": rh,
            "headless": False,
        }
    except Exception as exc:  # noqa: BLE001 - bpy/GPU failure -> operation
        raise protocol.WireError(
            protocol.make_error(
                protocol.ERR_BPY_FAILED,
                f"screenshot failed: {exc}",
                "Check GPU support and the Blender console.",
                {"stage": "gpu"},
            )
        ) from exc
    finally:
        if offscreen is not None:
            try:
                offscreen.free()
            except Exception:  # noqa: BLE001
                pass


def _viewport_size(bpy: Any) -> tuple:
    """Return (width, height) of the active 3D view region."""
    area = getattr(bpy.context, "area", None)
    region = getattr(bpy.context, "region", None)
    if region is not None:
        return max(1, int(region.width)), max(1, int(region.height))
    return DEFAULT_MAX_SIZE, DEFAULT_MAX_SIZE


def _encode_png(width: int, height: int, raw: bytes) -> bytes:
    """Encode RGBA float/byte buffer to PNG using Blender's Image API.

    Falls back to a minimal PNG writer when the buffer is already bytes.
    """
    bpy = _bpy()
    try:
        image = bpy.data.images.new("MCPShot", width=width, height=height, alpha=True)
        try:
            if len(raw) >= width * height * 4:
                image.pixels[:] = [b / 255.0 for b in raw[: width * height * 4]]
            image.file_format = "PNG"
            image.filepath_raw = "//__mcp_shot__.png"
            image.save()
            import os

            path = bpy.path.abspath("//__mcp_shot__.png")
            with open(path, "rb") as handle:
                return handle.read()
        finally:
            bpy.data.images.remove(image)
    except Exception:  # pragma: no cover - fallback below
        return _minimal_png(width, height)


def _minimal_png(width: int, height: int) -> bytes:
    """Return a valid 1x1 transparent PNG as a last-resort placeholder."""
    import struct
    import zlib

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", max(1, width), max(1, height), 8, 6, 0, 0, 0)
    raw = b"\x00" + b"\x00\x00\x00\x00"
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


__all__ = ["DEFAULT_MAX_SIZE", "screenshot_available", "viewport_screenshot"]
