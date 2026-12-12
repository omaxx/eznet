from __future__ import annotations

import asyncio
from collections.abc import Iterable, Iterator
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .action import Action
    from .device import Device


class DeviceGroup:
    def __init__(self, devices: Iterable[Device] = ()) -> None:
        self._devices: dict[str, Device] = {}
        for device in devices:
            if device.id in self._devices:
                raise ValueError(f"duplicate device id: {device.id}")
            self._devices[device.id] = device

    def __getitem__(self, id: str) -> Device:
        try:
            return self._devices[id]
        except KeyError:
            raise KeyError(f"unknown device: {id}") from None

    def __iter__(self) -> Iterator[Device]:
        return iter(self._devices.values())

    def __len__(self) -> int:
        return len(self._devices)

    def __call__(self, *, site: str) -> DeviceGroup:
        return DeviceGroup(device for device in self if device.site == site)

    async def do[R](self, action: Action[R]) -> dict[str, R | Exception]:
        """Do `action` on all devices in parallel, independently; a failed device gets its exception as result."""

        async def run_one(device: Device) -> R | Exception:
            try:
                return await device.do(action)
            except Exception as exc:
                return exc

        async with asyncio.TaskGroup() as tg:
            tasks = {id: tg.create_task(run_one(device)) for id, device in self._devices.items()}
        return {id: task.result() for id, task in tasks.items()}
