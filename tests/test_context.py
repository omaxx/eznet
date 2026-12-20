import asyncio
import inspect
import io

import pytest
from fakes import FakeConnect, FakeReply
from rich.console import Console
from test_jnpr_get import SYSTEM_INFORMATION

from eznet import Options, options
from eznet.context import current
from eznet.device import Device, DeviceGroup
from eznet.device.drivers import ssh
from eznet.device.jnpr import get
from eznet.device.jnpr.get import system


def make_console() -> tuple[Console, io.StringIO]:
    out = io.StringIO()
    return Console(file=out, force_terminal=False, width=200), out


def test_default() -> None:
    assert current() == Options(console=None)


def test_set_and_restore() -> None:
    console, _ = make_console()
    with options(console=console) as opts:
        assert opts.console is console
        assert current().console is console
    assert current().console is None


def test_nested_blocks() -> None:
    outer, _ = make_console()
    inner, _ = make_console()
    with options(console=outer):
        with options():  # not given: keeps the outer value
            assert current().console is outer
        with options(console=inner):
            assert current().console is inner
        with options(console=None):  # explicit None: turns it off
            assert current().console is None
        assert current().console is outer


def test_restored_after_error() -> None:
    console, _ = make_console()
    with pytest.raises(RuntimeError), options(console=console):
        raise RuntimeError
    assert current().console is None


async def test_fact_fetch_prints_to_console(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show system information | display xml"] = FakeReply(stdout=SYSTEM_INFORMATION)
    await device.ssh.connect()
    console, out = make_console()
    with options(console=console):
        info = await system.Info.fetch(device)  # direct call, no `do()`
    assert info.hostname == "r1"
    assert out.getvalue().startswith("show system information | display xml\n<rpc-reply")


async def test_action_prints_to_console(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show system information | display xml"] = FakeReply(stdout=SYSTEM_INFORMATION)
    await device.ssh.connect()
    console, out = make_console()
    with options(console=console):
        await device.do(get.system.info())
    assert "show system information | display xml" in out.getvalue()


async def test_no_console_prints_nothing(
    device: Device, fake_connect: FakeConnect, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_connect.outputs["show version"] = FakeReply(stdout=b"Junos\n")
    await device.ssh.connect()
    await device.do(ssh.run("show version"))
    assert capsys.readouterr().out == ""


async def test_group_tasks_inherit_options(fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show version"] = FakeReply(stdout=b"Junos\n")
    group = DeviceGroup([Device("r1", ip="10.0.1.1"), Device("r2", ip="10.0.1.2")])
    await group.do(ssh.connect())
    console, out = make_console()
    with options(console=console):
        results = await group.do(ssh.run("show version"))
    assert all(not isinstance(r, Exception) for r in results.values())
    assert out.getvalue().count("show version\n") == 2


async def test_parallel_blocks_are_independent() -> None:
    first, _ = make_console()
    second, _ = make_console()
    seen: dict[str, Console | None] = {}

    async def worker(name: str, console: Console) -> None:
        with options(console=console):
            await asyncio.sleep(0.01)
            seen[name] = current().console

    await asyncio.gather(worker("a", first), worker("b", second))
    assert seen == {"a": first, "b": second}
    assert current().console is None


def test_console_is_not_an_argument_any_more() -> None:
    assert "console" not in inspect.signature(ssh.run).parameters
    assert "console" not in inspect.signature(Device("r1").ssh.run).parameters
