from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, NoReturn, Self

from eznet.device.jnpr.run import CommandError

if TYPE_CHECKING:
    from lxml import etree

    from eznet.device import Device


class InfoError(CommandError):
    """Device returned no expected data for an Info class."""


@dataclass
class Info(ABC):
    @classmethod
    @abstractmethod
    def from_xml(cls, xml: etree._Element) -> Self: ...

    @classmethod
    @abstractmethod
    async def fetch(cls, device: Device) -> Self: ...

    @classmethod
    def raise_error(cls, xml: etree._Element) -> NoReturn:
        if (output := xml.findtext("output")) is not None and (message := output.strip()):
            raise InfoError(message)
        raise InfoError(f"{cls.__name__}: unexpected reply")
