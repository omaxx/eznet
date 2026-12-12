from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Self

from eznet.device.action import action
from eznet.device.jnpr.run import lxml_cmd

from .base import Info

if TYPE_CHECKING:
    from lxml import etree

    from eznet.device import Device


@dataclass
class SysInfo(Info):
    hostname: str | None
    sw_family: str | None
    sw_version: str | None
    hw_model: str | None
    hw_sn: str | None

    @classmethod
    def from_xml(cls, xml: etree._Element) -> Self:
        return cls(
            hostname=v.strip() if (v := xml.findtext("host-name")) is not None else None,
            sw_family=v.strip() if (v := xml.findtext("os-name")) is not None else None,
            sw_version=v.strip() if (v := xml.findtext("os-version")) is not None else None,
            hw_model=v.strip() if (v := xml.findtext("hardware-model")) is not None else None,
            hw_sn=v.strip() if (v := xml.findtext("serial-number")) is not None else None,
        )

    @classmethod
    async def fetch(cls, device: Device) -> Self:
        xml = await device.do(lxml_cmd("show system information"))
        if (system_info := xml.find("system-information")) is not None:
            return cls.from_xml(system_info)
        cls.raise_error(xml)


@action
async def info(device: Device) -> SysInfo:
    return await SysInfo.fetch(device)
