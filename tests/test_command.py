from fakes import FakeConnect, FakeReply

from eznet.device import Device
from eznet.device.command import command


@command
async def echo(device: Device, text: str, *, upper: bool = False) -> str:
    """Return device name and text."""
    result = f"{device}: {text}"
    return result.upper() if upper else result


async def test_run_command() -> None:
    assert await Device("r1").run(echo("hello")) == "r1: hello"
    assert await Device("r1").run(echo("hello", upper=True)) == "R1: HELLO"


async def test_command_is_reusable_with_other_devices() -> None:
    cmd = echo("hello")
    assert await Device("r1").run(cmd) == "r1: hello"
    assert await Device("r2").run(cmd) == "r2: hello"


def test_command_keeps_name_and_doc() -> None:
    assert echo.__name__ == "echo"
    assert echo.__doc__ == "Return device name and text."


async def test_command_is_not_run_until_device_run(device: Device, fake_connect: FakeConnect) -> None:
    from eznet.device.jnpr import cli_cmd

    fake_connect.outputs["show version"] = FakeReply(stdout=b"Junos: 23.4R1\n")
    await device.ssh.connect()
    cmd = cli_cmd("show version")
    assert fake_connect.conns["10.0.0.1"].commands == []
    assert await device.run(cmd) == "Junos: 23.4R1\n"
    assert fake_connect.conns["10.0.0.1"].commands == ["show version"]
