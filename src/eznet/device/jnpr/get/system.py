from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Self

from eznet.device.action import fetch_action

from .alarms import AlarmInformation
from .base import XmlFact, fetch

if TYPE_CHECKING:
    from lxml import etree

    from eznet.device import Device


@dataclass(frozen=True)
class Info(XmlFact):
    CMD: ClassVar[str] = "show system information"
    TAG: ClassVar[str] = "system-information"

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


@fetch_action
async def info(device: Device) -> Info:
    return await fetch(device, Info)


class Alarms(AlarmInformation):
    CMD: ClassVar[str] = "show system alarms"


@fetch_action
async def alarms(device: Device) -> Alarms:
    return await fetch(device, Alarms)
