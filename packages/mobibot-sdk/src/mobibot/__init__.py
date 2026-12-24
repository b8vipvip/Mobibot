"""Mobibot：以 Python 为核心的 Android 手机自动化 SDK。"""

from .adb import AdbClient
from .adb_backend import AdbBackend
from .android_backend import AndroidDeviceBridge, AndroidRuntimeBackend
from .automation import AutomationSession
from .backend import DeviceBackend
from .device import Phone, TextInputSemantics
from .errors import (
    AdbCommandError,
    AdbNotFoundError,
    AppNotFoundError,
    DeviceInfoError,
    DeviceNotFoundError,
    MobibotError,
    ScreenCaptureError,
)
from .geometry import ViewportTransform
from .models import DeviceInfo, DeviceState, ScreenFrame, ScreenSize, validate_png_payload
from .ocr import TextMatch, find_text
from .project_assets import ProjectAssetLoader
from .recording import (
    CoordinatePrecision,
    OperationRecorder,
    RecordedAction,
    RecordingEvent,
    RecordingSnapshot,
    RecordingSource,
)
from .script import (
    AutomationScript,
    ScriptExecutionControl,
    ScriptRecorder,
    ScriptRunner,
    ScriptStep,
)

__all__ = [
    "AdbClient",
    "AdbBackend",
    "AndroidDeviceBridge",
    "AndroidRuntimeBackend",
    "DeviceBackend",
    "AutomationSession",
    "AutomationScript",
    "ScriptExecutionControl",
    "ScriptStep",
    "ScriptRecorder",
    "ScriptRunner",
    "OperationRecorder",
    "RecordedAction",
    "RecordingSource",
    "CoordinatePrecision",
    "RecordingEvent",
    "RecordingSnapshot",
    "Phone",
    "TextInputSemantics",
    "DeviceInfo",
    "DeviceState",
    "ScreenSize",
    "ScreenFrame",
    "validate_png_payload",
    "TextMatch",
    "find_text",
    "ProjectAssetLoader",
    "ViewportTransform",
    "MobibotError",
    "AdbNotFoundError",
    "AdbCommandError",
    "AppNotFoundError",
    "DeviceInfoError",
    "DeviceNotFoundError",
    "ScreenCaptureError",
]

__version__ = "0.1.0"
