"""设备数据模型。"""

from dataclasses import dataclass
from enum import StrEnum


class DeviceState(StrEnum):
    DEVICE = "device"
    OFFLINE = "offline"
    UNAUTHORIZED = "unauthorized"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class DeviceInfo:
    serial: str
    state: DeviceState
    model: str | None = None
    product: str | None = None
    device: str | None = None

    @property
    def is_ready(self) -> bool:
        return self.state is DeviceState.DEVICE
