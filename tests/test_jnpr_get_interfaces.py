"""`jnpr.get.interfaces` with real vMX outputs from outputs/interfaces.md."""

from collections.abc import Callable
from pathlib import Path

import pytest
from fakes import FakeConnect, FakeReply
from generate_fact_class import parse_sections

from eznet.device import Device
from eznet.device.action import Action
from eznet.device.jnpr.get import interfaces

OUTPUTS = Path(__file__).parent.parent / "outputs" / "interfaces.md"
GE = [f"ge-0/0/{i}" for i in range(10)]


@pytest.fixture
async def connected(device: Device, fake_connect: FakeConnect) -> Device:
    for cmd, xml in parse_sections(OUTPUTS.read_text()):
        fake_connect.outputs[f"{cmd} | display xml"] = FakeReply(stdout=xml.encode())
    await device.ssh.connect()
    return device


def commands(fake_connect: FakeConnect) -> list[str]:
    return fake_connect.conns["10.0.0.1"].commands


@pytest.mark.parametrize(
    ("action", "name", "cmd"),
    [
        (interfaces.info, None, "show interfaces"),
        (interfaces.info, "ge*", "show interfaces ge*"),
        (interfaces.terse, None, "show interfaces terse"),
        (interfaces.terse, "ge*", "show interfaces terse ge*"),
        (interfaces.brief, "ae0", "show interfaces brief ae0"),
        (interfaces.detail, None, "show interfaces detail"),
        (interfaces.extensive, "lo0", "show interfaces extensive lo0"),
    ],
)
async def test_commands(
    device: Device,
    fake_connect: FakeConnect,
    action: Callable[[str | None], Action[interfaces.Info]],
    name: str | None,
    cmd: str,
) -> None:
    fake_connect.outputs[f"{cmd} | display xml"] = FakeReply(stdout=b"<rpc-reply><interface-information/></rpc-reply>")
    await device.ssh.connect()
    assert await device.do(action(name)) == interfaces.Info()
    assert commands(fake_connect) == [f"{cmd} | display xml"]


@pytest.mark.parametrize(
    ("action", "style"),
    [
        (interfaces.info, "normal"),
        (interfaces.terse, "terse"),
        (interfaces.brief, "brief"),
        (interfaces.detail, "normal"),
        (interfaces.extensive, "normal"),
    ],
)
async def test_levels(connected: Device, action: Callable[[], Action[interfaces.Info]], style: str) -> None:
    info = await connected.do(action())
    assert info.style == style
    assert set(GE) <= set(info.physical_interface)
    assert {"lo0", "fxp0"} <= set(info.physical_interface)


async def test_terse(connected: Device) -> None:
    info = await connected.do(interfaces.terse())
    ge0 = info.physical_interface["ge-0/0/0"]
    assert (ge0.admin_status, ge0.oper_status) == ("up", "up")
    assert info.physical_interface["ge-0/0/2"].oper_status == "down"
    unit = ge0.logical_interface["ge-0/0/0.0"]
    assert list(unit.address_family) == ["inet", "iso", "inet6", "mpls", "multiservice"]
    assert [a.ifa_local for a in unit.address_family["inet"].interface_address] == ["10.0.15.5/24"]
    lo0 = info.physical_interface["lo0"].logical_interface
    assert list(lo0) == ["lo0.0", "lo0.16384", "lo0.16385"]
    assert [a.ifa_local for a in lo0["lo0.0"].address_family["inet6"].interface_address] == [
        "fd00::1",
        "fe80::caff:ee0f:fc11:1000",
    ]


async def test_info(connected: Device) -> None:
    ge0 = (await connected.do(interfaces.info())).physical_interface["ge-0/0/0"]
    assert ge0.mtu == "1514"
    assert isinstance(ge0.snmp_index, int)
    assert ge0.if_device_flags is not None


async def test_mtu_is_text(connected: Device) -> None:
    info = await connected.do(interfaces.info())
    mtus = {ifd.mtu for ifd in info.physical_interface.values()}
    assert "Unlimited" in mtus  # not an int: lo0 and other software interfaces


async def test_extensive_has_more_than_detail(connected: Device) -> None:
    detail = (await connected.do(interfaces.detail())).physical_interface["ge-0/0/0"]
    extensive = (await connected.do(interfaces.extensive())).physical_interface["ge-0/0/0"]
    assert detail.traffic_statistics is not None
    assert extensive.traffic_statistics is not None
    assert detail.input_error_list is None
    assert extensive.input_error_list is not None


async def test_name_filter(connected: Device) -> None:
    info = await connected.do(interfaces.info("ge*"))
    assert list(info.physical_interface) == GE


def test_constants() -> None:
    assert interfaces.Info.CMD == "show interfaces"
    assert interfaces.Info.TAG == "interface-information"


@pytest.mark.parametrize(
    ("level", "name", "cmd"),
    [
        (None, None, "show interfaces | display xml"),
        ("terse", None, "show interfaces terse | display xml"),
        (None, "ge-0/0/0", "show interfaces ge-0/0/0 | display xml"),
        ("extensive", "ae0.100", "show interfaces extensive ae0.100 | display xml"),
        ("brief", "ge*", "show interfaces brief ge* | display xml"),
    ],
)
def test_cmd(level: interfaces.Level | None, name: str | None, cmd: str) -> None:
    assert interfaces.Info.cmd(level, name) == cmd


@pytest.mark.parametrize("name", ["ge* | save /var/tmp/x", "ge-0/0/0; request system reboot", "ge 0", "'ge*'", ""])
async def test_invalid_name_is_not_sent(device: Device, fake_connect: FakeConnect, name: str) -> None:
    await device.ssh.connect()
    with pytest.raises(ValueError, match="invalid interface name"):
        await device.do(interfaces.terse(name))
    assert commands(fake_connect) == []


def test_invalid_level() -> None:
    with pytest.raises(ValueError, match="invalid level: 'huge'"):
        interfaces.Info.cmd("huge")
