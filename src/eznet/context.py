"""Execution options for everything run inside a `with options(...)` block.

Example:
    with options(console=Console()):
        await device.do(get.chassis.fpc())
        await chassis.Fpc.fetch(device)
        await devices(site="sp").do(ssh.run("show version"))

Options are kept in a `ContextVar`: nested calls and asyncio tasks created inside the block (e.g. `group.do`) see
them; nested blocks override them and the previous values are restored on exit. Options are never part of action
keys.
"""

from __future__ import annotations

import dataclasses
import enum
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from rich.console import Console


class _Unset(enum.Enum):
    UNSET = enum.auto()


UNSET = _Unset.UNSET


@dataclasses.dataclass(frozen=True)
class Options:
    console: Console | None = None  # print commands and their output while they run


_DEFAULT = Options()  # frozen: safe to share as the ContextVar default
_current: ContextVar[Options] = ContextVar("eznet_options", default=_DEFAULT)


def current() -> Options:
    """Options of the current context."""
    return _current.get()


@contextmanager
def options(*, console: Console | Literal[_Unset.UNSET] | None = UNSET) -> Iterator[Options]:
    """Set options for the block; options not given keep their outer value (`console=None` turns it off)."""
    changes = {name: value for name, value in {"console": console}.items() if value is not UNSET}
    token = _current.set(dataclasses.replace(_current.get(), **changes))
    try:
        yield _current.get()
    finally:
        _current.reset(token)
