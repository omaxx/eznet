import dataclasses

import pytest
from fakes import FakeConnect, FakeReply
from lxml import etree

from eznet.device import Device
from eznet.device.jnpr import CommandError, get, run
from eznet.device.jnpr.get import InfoError
from eznet.device.jnpr.get.system import Info

CMD = "show system information | display xml"

SYSTEM_INFORMATION = b"""<rpc-reply xmlns:junos="http://xml.juniper.net/junos/23.4R1/junos">
    <system-information>
        <hardware-model>mx960</hardware-model>
        <os-name>junos</os-name>
        <os-version>23.4R1.10</os-version>
        <serial-number>JN1234567AFA</serial-number>
        <host-name>r1</host-name>
    </system-information>
    <cli>
        <banner></banner>
    </cli>
</rpc-reply>
"""


@pytest.fixture
async def connected(device: Device, fake_connect: FakeConnect) -> Device:
    await device.ssh.connect()
    return device


def test_info_error_is_command_error() -> None:
    assert issubclass(InfoError, CommandError)


def test_system_info_from_xml() -> None:
    xml = etree.fromstring(SYSTEM_INFORMATION).find("system-information")
    assert xml is not None
    assert Info.from_xml(xml) == Info(
        hostname="r1", sw_family="junos", sw_version="23.4R1.10", hw_model="mx960", hw_sn="JN1234567AFA"
    )


def test_system_info_from_xml_missing_fields() -> None:
    xml = etree.fromstring("<system-information><host-name>r1</host-name></system-information>")
    assert Info.from_xml(xml) == Info(hostname="r1", sw_family=None, sw_version=None, hw_model=None, hw_sn=None)


def test_system_info_from_xml_strips_text() -> None:
    xml = etree.fromstring(
        "<system-information><host-name>\n  r1 \n</host-name><os-name></os-name></system-information>"
    )
    info = Info.from_xml(xml)
    assert info.hostname == "r1"
    assert info.sw_family == ""  # present but empty
    assert info.sw_version is None  # missing


@pytest.mark.parametrize("output", ["<output></output>", "<output>  \n </output>"])
async def test_system_info_empty_output(connected: Device, fake_connect: FakeConnect, output: str) -> None:
    fake_connect.outputs[CMD] = FakeReply(stdout=f"<rpc-reply>{output}</rpc-reply>".encode())
    with pytest.raises(InfoError, match=r"^show system information: unexpected reply$"):
        await connected.do(get.system.info())


async def test_system_info(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs[CMD] = FakeReply(stdout=SYSTEM_INFORMATION)
    info = await connected.do(get.system.info())
    assert info.hostname == "r1"
    assert info.sw_version == "23.4R1.10"
    assert fake_connect.conns["10.0.0.1"].commands == [CMD]


async def test_system_info_error_in_output(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs[CMD] = FakeReply(stdout=b"<rpc-reply><output>\n  command is not valid\n</output></rpc-reply>")
    with pytest.raises(InfoError, match=r"^command is not valid$"):
        await connected.do(get.system.info())


async def test_system_info_unexpected_reply(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs[CMD] = FakeReply(stdout=b"<rpc-reply><cli/></rpc-reply>")
    with pytest.raises(InfoError, match=r"^show system information: unexpected reply$"):
        await connected.do(get.system.info())


async def test_system_info_cli_error(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs[CMD] = FakeReply(stdout=b"show system information\nerror: permission denied\n")
    with pytest.raises(CommandError, match="permission denied") as exc_info:
        await connected.do(get.system.info())
    assert not isinstance(exc_info.value, InfoError)


async def test_get_system_info_action(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs[CMD] = FakeReply(stdout=SYSTEM_INFORMATION)
    info = await connected.do(get.system.info())
    assert isinstance(info, Info)
    assert info.hostname == "r1"
    assert info.hw_model == "mx960"


async def test_jnpr_modules_usage(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show system information"] = FakeReply(stdout=b"Hostname: r1\n")
    fake_connect.outputs[CMD] = FakeReply(stdout=SYSTEM_INFORMATION)
    assert await connected.do(run.cli_cmd("show system information")) == "Hostname: r1\n"
    assert (await connected.do(get.system.info())).hostname == "r1"


def test_system_info_constants() -> None:
    assert Info.CMD == "show system information"
    assert Info.TAG == "system-information"
    assert [f.name for f in dataclasses.fields(Info)] == ["hostname", "sw_family", "sw_version", "hw_model", "hw_sn"]


async def test_fetch_with_args(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show system information detail | display xml"] = FakeReply(stdout=SYSTEM_INFORMATION)
    info = await get.fetch(connected, Info, "detail")
    assert info.hostname == "r1"
    assert fake_connect.conns["10.0.0.1"].commands == ["show system information detail | display xml"]


async def test_fetch_unexpected_reply_names_command_with_args(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show system information detail | display xml"] = FakeReply(stdout=b"<rpc-reply/>")
    with pytest.raises(InfoError, match=r"^show system information detail: unexpected reply$"):
        await get.fetch(connected, Info, "detail")
