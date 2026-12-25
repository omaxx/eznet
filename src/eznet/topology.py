from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mashumaro import field_options
from mashumaro.codecs import BasicDecoder
from mashumaro.config import BaseConfig

from .device import Device, DeviceGroup
from .utils import read

_DEVICE = BasicDecoder(Device)


def _devices(items: Any) -> DeviceGroup:
    if not isinstance(items, list):
        raise TypeError(f"devices: expected list, got {items!r}")
    return DeviceGroup(_DEVICE.decode(item) for item in items)


@dataclass
class Topology:
    devices: DeviceGroup = field(default_factory=DeviceGroup, metadata=field_options(deserialize=_devices))

    class Config(BaseConfig):
        forbid_extra_keys = True

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Topology":
        return _TOPOLOGY.decode(data)

    @classmethod
    def load(cls, path: str | Path) -> "Topology":
        """Load a topology from a `.yaml` / `.yml`, `.json` or `.jsonnet` file."""
        return cls.from_dict(read(path))


_TOPOLOGY = BasicDecoder(Topology)
