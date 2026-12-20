import re
from pathlib import Path
from typing import Any, Literal

import pytest
from fakes import FakeConnect, FakeReply

from eznet.device import Device
from eznet.device.action import FetchAction, action, fetch_action


@action
async def echo(device: Device, text: str, *, upper: bool = False) -> str:
    """Return device name and text."""
    result = f"{device}: {text}"
    return result.upper() if upper else result


async def test_do_action() -> None:
    assert await Device("r1").do(echo("hello")) == "r1: hello"
    assert await Device("r1").do(echo("hello", upper=True)) == "R1: HELLO"


async def test_action_is_reusable_with_other_devices() -> None:
    act = echo("hello")
    assert await Device("r1").do(act) == "r1: hello"
    assert await Device("r2").do(act) == "r2: hello"


def test_action_keeps_name_and_doc() -> None:
    assert echo.__name__ == "echo"
    assert echo.__doc__ == "Return device name and text."


async def test_action_is_not_run_until_device_do(device: Device, fake_connect: FakeConnect) -> None:
    from eznet.device.jnpr import cli_cmd

    fake_connect.outputs["show version"] = FakeReply(stdout=b"Junos: 23.4R1\n")
    await device.ssh.connect()
    act = cli_cmd("show version")
    assert fake_connect.conns["10.0.0.1"].commands == []
    assert await device.do(act) == "Junos: 23.4R1\n"
    assert fake_connect.conns["10.0.0.1"].commands == ["show version"]


# --- FetchAction / @fetch_action ---


type Mode = Literal["a", "b"]


@fetch_action
async def query(device: Device, name: str, mode: Mode | None = None, *, count: int = 1, ratio: float = 1.0) -> str:
    return f"{device}: {name} {mode} {count} {ratio}"


def test_fetch_action_is_hashable_and_normalized() -> None:
    act = query("x")
    assert isinstance(act, FetchAction)
    assert act == query(name="x") == query("x", None, count=1)
    assert hash(act) == hash(query(name="x", mode=None))
    assert act != query("x", "a")
    assert len({query("x"), query(name="x"), query("y")}) == 2


def test_fetch_action_repr() -> None:
    assert repr(query("x", "a", count=2)) == "test_action.query(name='x', mode='a', count=2, ratio=1.0)"


async def test_fetch_action_runs_with_do() -> None:
    assert await Device("r1").do(query("x", "b", count=3)) == "r1: x b 3 1.0"


@pytest.mark.parametrize(
    ("call", "error", "message"),
    [
        (lambda: query(1), TypeError, "name=1: expected str"),  # type: ignore[arg-type]
        (lambda: query("x", "c"), ValueError, "mode='c': expected 'a' | 'b' | None"),  # type: ignore[arg-type]
        (lambda: query("x", 1), TypeError, "mode=1: expected 'a' | 'b' | None"),  # type: ignore[arg-type]
        (lambda: query("x", count=True), TypeError, "count=True: expected int"),  # bool is not int
        (lambda: query("x", count="1"), TypeError, "count='1': expected int"),  # type: ignore[arg-type]
        (lambda: query("x", ratio="1"), TypeError, "ratio='1': expected float"),  # type: ignore[arg-type]
        (lambda: query(["x"]), TypeError, "name=['x']: expected str"),  # type: ignore[arg-type]
        (lambda: query(), TypeError, "missing a required argument: 'name'"),  # type: ignore[call-arg]
        (lambda: query("x", nope=1), TypeError, "unexpected keyword argument 'nope'"),  # type: ignore[call-arg]
    ],
)
def test_fetch_action_checks_arguments(call: Any, error: type[Exception], message: str) -> None:
    with pytest.raises(error, match=re.escape(message)):
        call()


def test_fetch_action_float_accepts_int() -> None:
    assert query("x", ratio=2) == query("x", ratio=2)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("async def f(device: Device, *names: str) -> str: ...", "fetch action arguments must be fixed"),
        ("async def f(device: Device, **opts: str) -> str: ...", "fetch action arguments must be fixed"),
        ("async def f(device: Device, name) -> str: ...", "fetch action argument without type: name"),
        ("async def f(device: Device, names: list[str]) -> str: ...", "unsupported type"),
        ("async def f(device: Device, path: Path) -> str: ...", "unsupported type"),
    ],
)
def test_fetch_action_rejects_unsupported_signatures(source: str, message: str) -> None:
    namespace: dict[str, Any] = {"Device": Device, "Path": Path}
    exec(source, namespace)  # noqa: S102  # test-only, fixed source
    with pytest.raises(TypeError, match=re.escape(message)):
        fetch_action(namespace["f"])
