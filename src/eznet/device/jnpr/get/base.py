from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar, NoReturn, Protocol, Self

from eznet.device.jnpr.run import CommandError, lxml_cmd

if TYPE_CHECKING:
    from lxml import etree

    from eznet.device import Device


class InfoError(CommandError):
    """Device returned no expected data for a `get` action."""


class XmlInfo(Protocol):
    """Class that knows its command, the expected XML element and how to parse it."""

    CMD: ClassVar[str]  # e.g. "show system information"
    TAG: ClassVar[str]  # child of <rpc-reply>, e.g. "system-information"

    @classmethod
    def from_xml(cls, xml: etree._Element) -> Self: ...


def raise_error(cmd: str, xml: etree._Element) -> NoReturn:
    """Raise `InfoError` with the device message from `<output>`, or `<cmd>: unexpected reply`."""
    if (output := xml.findtext("output")) is not None and (message := output.strip()):
        raise InfoError(message)
    raise InfoError(f"{cmd}: unexpected reply")


async def fetch[T: XmlInfo](device: Device, cls: type[T], args: str = "") -> T:
    """Run `cls.CMD` (with `args`), find `cls.TAG` in the reply and parse it with `cls.from_xml`."""
    cmd = f"{cls.CMD} {args}".strip()
    xml = await device.do(lxml_cmd(cmd))
    if (data := xml.find(cls.TAG)) is not None:
        return cls.from_xml(data)
    raise_error(cmd, xml)
