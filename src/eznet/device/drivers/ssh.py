from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from eznet.device import Device


class SSH:
    def __init__(self, device: Device) -> None:
        self.device = device
        