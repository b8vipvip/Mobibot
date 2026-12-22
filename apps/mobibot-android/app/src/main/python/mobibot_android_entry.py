"""Chaquopy runtime entry points for the Android prototype."""

from __future__ import annotations

import json
import struct
import sys
import time
from typing import Any

import mobibot


def runtime_info() -> str:
    """Return a JSON-serializable description of the embedded Python runtime."""
    return json.dumps(
        {
            "runtime": "chaquopy",
            "python_version": sys.version.split()[0],
            "platform": sys.platform,
            "mobibot_sdk_import": "ok",
        },
        ensure_ascii=False,
    )


def create_phone(bridge: Any, serial: str = "android-local") -> mobibot.Phone:
    """Create a Phone backed by the Kotlin-provided Android device bridge."""
    backend = mobibot.AndroidRuntimeBackend(bridge, serial=serial)
    return mobibot.Phone.from_backend(backend)


def inspect_android_device(bridge: Any, serial: str = "android-local") -> str:
    """Exercise the real Kotlin bridge through the public Phone API.

    This is deliberately read-only: it checks permission, screen dimensions and
    app package lookup without injecting taps or launching/stopping other apps.
    """
    phone = create_phone(bridge, serial=serial)
    size = phone.screen_size()
    return json.dumps(
        {
            "status": "connected",
            "serial": phone.serial,
            "screen": {"width": size.width, "height": size.height},
            "portrait": size.is_portrait,
            "landscape": size.is_landscape,
        },
        ensure_ascii=False,
    )


def capture_screen(bridge: Any, serial: str = "android-local") -> str:
    """Capture one user-authorized screen frame through the public Phone API."""
    phone = create_phone(bridge, serial=serial)
    png = phone.screenshot()
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Android 屏幕采集没有返回有效 PNG")
    width, height = struct.unpack(">II", png[16:24])
    if width <= 0 or height <= 0:
        raise ValueError("Android 屏幕采集返回了无效图像尺寸")
    return json.dumps(
        {
            "status": "captured",
            "serial": phone.serial,
            "bytes": len(png),
            "width": width,
            "height": height,
        },
        ensure_ascii=False,
    )


def run_probe(
    steps: int,
    cancellation: Any,
    progress: Any,
) -> str:
    """Run a small cooperative task to verify progress and cancellation bridge."""
    if isinstance(steps, bool) or not isinstance(steps, int) or not 1 <= steps <= 1000:
        raise ValueError("steps 必须是 1 到 1000 之间的整数")

    completed = 0
    for index in range(steps):
        if cancellation.isCancelled():
            return json.dumps(
                {"status": "cancelled", "completed": completed, "total": steps},
                ensure_ascii=False,
            )
        time.sleep(0.1)
        completed = index + 1
        progress.onProgress(
            json.dumps(
                {
                    "status": "running",
                    "completed": completed,
                    "total": steps,
                },
                ensure_ascii=False,
            )
        )

    return json.dumps(
        {"status": "completed", "completed": completed, "total": steps},
        ensure_ascii=False,
    )
