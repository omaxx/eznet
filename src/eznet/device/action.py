from __future__ import annotations

import dataclasses
import functools
import inspect
import types
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, Concatenate, Literal, TypeAliasType, Union, get_args, get_origin

if TYPE_CHECKING:
    from eznet.device import Device

type Action[R] = Callable[[Device], Awaitable[R]]

# Types allowed for arguments of fetch actions: simple, hashable, safe to put into a device command.
SIMPLE_TYPES: tuple[type, ...] = (str, int, float, bool)


def action[**P, R](func: Callable[Concatenate[Device, P], Awaitable[R]]) -> Callable[P, Action[R]]:
    """Turn `func(device, *args, **kwargs)` into `func(*args, **kwargs)` returning an action for `Device.do`.

    Example: `await device.do(cli_cmd("show version"))`
    """

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> Action[R]:
        def bound(device: Device) -> Awaitable[R]:
            return func(device, *args, **kwargs)

        return bound

    return wrapper


@dataclasses.dataclass(frozen=True)
class FetchAction[R]:
    """Action returning a dataclass kept for further processing (a fact): hashable (usable as a key to store
    results), arguments normalized and type checked.

    `get.interfaces.terse("ge*")` == `get.interfaces.terse(name="ge*")`; repr: `get.interfaces.terse(name='ge*')`.
    """

    func: Callable[..., Awaitable[R]]
    args: tuple[tuple[str, Any], ...]

    def __call__(self, device: Device) -> Awaitable[R]:
        return self.func(device, **dict(self.args))

    def __repr__(self) -> str:
        module = self.func.__module__.removeprefix("eznet.device.jnpr.")
        args = ", ".join(f"{name}={value!r}" for name, value in self.args)
        return f"{module}.{self.func.__name__}({args})"


def fetch_action[**P, R](func: Callable[Concatenate[Device, P], Awaitable[R]]) -> Callable[P, FetchAction[R]]:
    """Like `action`, but returns a `FetchAction`.

    Arguments are fixed (no `*args` / `**kwargs`), of simple types only (str, int, float, bool, None, Literal and
    unions of them), and checked at run time: wrong type -> `TypeError`, wrong value (e.g. not in `Literal`) ->
    `ValueError`.
    """
    signature = inspect.signature(func)
    params = list(signature.parameters.values())[1:]  # without `device`
    annotations = _param_annotations(func, params)

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> FetchAction[R]:
        bound = signature.bind(None, *args, **kwargs)
        bound.apply_defaults()
        values = list(bound.arguments.items())[1:]
        for name, value in values:
            _check_value(func, name, value, annotations[name])
        return FetchAction(func, tuple(values))

    return wrapper


def _param_annotations(func: Callable[..., Any], params: list[inspect.Parameter]) -> dict[str, Any]:
    from eznet.device import Device  # annotations of fetch actions refer to Device

    for param in params:
        if param.kind not in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY):
            raise TypeError(f"{func.__qualname__}: fetch action arguments must be fixed: {param}")
        if param.annotation is inspect.Parameter.empty:
            raise TypeError(f"{func.__qualname__}: fetch action argument without type: {param.name}")
    hints = inspect.get_annotations(func, globals={**func.__globals__, "Device": Device}, eval_str=True)
    for param in params:
        for member in _members(hints[param.name]):
            _check_supported(func, param.name, member)
    return {param.name: hints[param.name] for param in params}


def _members(annotation: Any) -> list[Any]:
    """Flatten unions and `type` aliases: `Level | None` -> [Literal[...], None]."""
    if isinstance(annotation, TypeAliasType):
        return _members(annotation.__value__)
    if get_origin(annotation) in (Union, types.UnionType):
        return [member for arg in get_args(annotation) for member in _members(arg)]
    return [annotation]


def _check_supported(func: Callable[..., Any], name: str, member: Any) -> None:
    if member is None or member is type(None) or member in SIMPLE_TYPES:
        return
    if get_origin(member) is Literal and all(type(value) in SIMPLE_TYPES for value in get_args(member)):
        return
    raise TypeError(
        f"{func.__qualname__}: argument {name!r}: unsupported type {member!r} "
        "(fetch actions accept str, int, float, bool, None, Literal)"
    )


def _matches(value: Any, member: Any) -> bool:
    if member is None or member is type(None):
        return value is None
    if get_origin(member) is Literal:
        return any(type(value) is type(allowed) and value == allowed for allowed in get_args(member))
    if member is float:
        return type(value) in (int, float)
    return type(value) is member


def _same_type(value: Any, member: Any) -> bool:
    if get_origin(member) is Literal:
        return any(type(value) is type(allowed) for allowed in get_args(member))
    return _matches(value, member)


def _describe(member: Any) -> str:
    if member is None or member is type(None):
        return "None"
    if get_origin(member) is Literal:
        return " | ".join(repr(value) for value in get_args(member))
    return str(member.__name__)


def _check_value(func: Callable[..., Any], name: str, value: Any, annotation: Any) -> None:
    members = _members(annotation)
    if any(_matches(value, member) for member in members):
        return
    expected = " | ".join(_describe(member) for member in members)
    message = f"{func.__name__}(): {name}={value!r}: expected {expected}"
    if any(_same_type(value, member) for member in members):
        raise ValueError(message)
    raise TypeError(message)
