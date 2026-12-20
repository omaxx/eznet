from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, ClassVar, NoReturn, Self

from lxml import etree

from eznet.device.jnpr.run import CommandError, cli_cmd, parse_lxml

if TYPE_CHECKING:
    from eznet.device import Device

logger = logging.getLogger(__name__)


class FactError(CommandError):
    """Device returned no expected data for a fact."""


class Fact(ABC):
    """Base of facts (top-level classes of `get` actions): rules how to run a command and process its output.

    - `CMD`: base command (checked when the class is defined).
    - `cmd()`: the full command to run; returns `CMD`. Facts whose command takes arguments override it, adding only
      arguments with defaults, so `cmd()` without arguments always gives a valid command (`XmlFact`: override
      `_cmd` instead).
    - `parse(cmd, output)` turns raw output into the fact (works without a device, e.g. on saved output).
    - `fetch(device, ...)`: run `cmd(...)` on the device and `parse` the output.

    Output formats: `XmlFact` (`| display xml`), `TextFact` (plain text). Shared bases without a command use
    `abstract=True`.
    """

    CMD: ClassVar[str]
    REQUIRED: ClassVar[tuple[str, ...]] = ("CMD",)  # class attributes checked in subclasses

    def __init_subclass__(cls, abstract: bool = False, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if not abstract:
            for name in cls.REQUIRED:
                if not isinstance(getattr(cls, name, None), str):
                    raise TypeError(f"{cls.__name__}: {name} must be a str")

    @classmethod
    def cmd(cls) -> str:
        return cls.CMD

    @classmethod
    @abstractmethod
    def parse(cls, cmd: str, output: str) -> Self:
        """Raw command output -> fact; raises `FactError` if the output is not as expected."""

    @classmethod
    async def fetch(cls, device: Device, *args: Any, **kwargs: Any) -> Self:
        """Run `cls.cmd(*args, **kwargs)` on `device` and parse the output with `cls.parse`.

        The command is always built by the class from its arguments; CLI errors raise `CommandError` (`cli_cmd`).
        Public fetch actions (`get.chassis.fpc(...)`) use it; it can also be used directly:
        `await chassis.Fpc.fetch(device, pic_status=True)`.
        """
        cmd = cls.cmd(*args, **kwargs)
        output = await device.do(cli_cmd(cmd))
        return cls.parse(cmd, output)


class XmlFact(Fact, abstract=True):
    """Fact from `<cmd> | display xml`: `TAG` (child of <rpc-reply>) is parsed with `from_xml`.

    `cmd(...)` = `_cmd(...)` + ` | display xml`; facts whose command takes arguments override `_cmd`, adding only
    arguments with defaults.
    """

    REQUIRED: ClassVar[tuple[str, ...]] = ("CMD", "TAG")

    TAG: ClassVar[str]  # e.g. "system-information"

    @classmethod
    def cmd(cls, *args: Any, **kwargs: Any) -> str:
        return f"{cls._cmd(*args, **kwargs)} | display xml"

    @classmethod
    def _cmd(cls) -> str:
        return cls.CMD

    @classmethod
    @abstractmethod
    def from_xml(cls, xml: etree._Element) -> Self: ...

    @classmethod
    def parse(cls, cmd: str, output: str) -> Self:
        try:
            reply = parse_lxml(output)
        except etree.XMLSyntaxError as exc:
            logger.warning(f"{cmd}: ERROR: xml parse error: {exc}")
            raise FactError(f"{cmd}: xml parse error: {exc}") from exc
        if (data := reply.find(cls.TAG)) is not None:
            return cls.from_xml(data)
        raise_error(cmd, reply)


class TextFact(Fact, abstract=True):
    """Fact from plain text output, parsed with `from_text`."""

    @classmethod
    @abstractmethod
    def from_text(cls, text: str) -> Self: ...

    @classmethod
    def parse(cls, cmd: str, output: str) -> Self:
        return cls.from_text(output)


def raise_error(cmd: str, xml: etree._Element) -> NoReturn:
    """Raise `FactError` with the device message from `<output>`, or `<cmd>: unexpected reply`."""
    if (output := xml.findtext("output")) is not None and (message := output.strip()):
        raise FactError(message)
    raise FactError(f"{cmd}: unexpected reply")
