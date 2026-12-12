from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Concatenate

if TYPE_CHECKING:
    from eznet.device import Device

type Command[R] = Callable[[Device], Awaitable[R]]


def command[**P, R](func: Callable[Concatenate[Device, P], Awaitable[R]]) -> Callable[P, Command[R]]:
    """Turn `func(device, *args, **kwargs)` into `func(*args, **kwargs)` returning a command for `Device.run`.

    Example: `await device.run(cli_cmd("show version"))`
    """

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> Command[R]:
        def bound(device: Device) -> Awaitable[R]:
            return func(device, *args, **kwargs)

        return bound

    return wrapper
