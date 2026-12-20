from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, ClassVar, NoReturn, Self

from eznet.device.jnpr.run import CommandError, lxml_cmd

if TYPE_CHECKING:
    from lxml import etree

    from eznet.device import Device


class InfoError(CommandError):
    """Device returned no expected data for a `get` action."""


class XmlInfo(ABC):
    """Base of top-level info classes: command, expected XML element under <rpc-reply>, parsing.

    Subclasses set `CMD` and `TAG` (checked when the class is defined) and implement `from_xml`. `cmd()` returns
    `CMD`; classes whose command takes arguments override it, adding only arguments with defaults, so `cmd()`
    without arguments always gives a valid command. Shared bases without a command use `abstract=True`.
    """

    CMD: ClassVar[str]  # base command, e.g. "show system information"
    TAG: ClassVar[str]  # child of <rpc-reply>, e.g. "system-information"

    def __init_subclass__(cls, abstract: bool = False, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if not abstract:
            for name in ("CMD", "TAG"):
                if not isinstance(getattr(cls, name, None), str):
                    raise TypeError(f"{cls.__name__}: {name} must be a str")

    @classmethod
    def cmd(cls) -> str:
        return cls.CMD

    @classmethod
    @abstractmethod
    def from_xml(cls, xml: etree._Element) -> Self: ...


def raise_error(cmd: str, xml: etree._Element) -> NoReturn:
    """Raise `InfoError` with the device message from `<output>`, or `<cmd>: unexpected reply`."""
    if (output := xml.findtext("output")) is not None and (message := output.strip()):
        raise InfoError(message)
    raise InfoError(f"{cmd}: unexpected reply")


async def fetch[T: XmlInfo](device: Device, cls: type[T], cmd: str | None = None) -> T:
    """Run `cmd` (default `cls.cmd()`), find `cls.TAG` in the reply and parse it with `cls.from_xml`.

    Internal to `jnpr.get`: `cmd` is built by the class (`cls.cmd(...)`) from arguments already checked by
    `@info_action`; public `get` actions never pass user text here.
    """
    cmd = cmd or cls.cmd()
    xml = await device.do(lxml_cmd(cmd))
    if (data := xml.find(cls.TAG)) is not None:
        return cls.from_xml(data)
    raise_error(cmd, xml)
