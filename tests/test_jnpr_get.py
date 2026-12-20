import dataclasses
import inspect
from typing import Any, ClassVar

import pytest
from fakes import FakeConnect, FakeReply
from lxml import etree

from eznet.device import Device
from eznet.device.action import InfoAction
from eznet.device.jnpr import CommandError, get, run
from eznet.device.jnpr.get import InfoError
from eznet.device.jnpr.get.base import XmlInfo, fetch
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
    info = await fetch(connected, Info, "show system information detail")
    assert info.hostname == "r1"
    assert fake_connect.conns["10.0.0.1"].commands == ["show system information detail | display xml"]


async def test_fetch_unexpected_reply_names_command_with_args(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show system information detail | display xml"] = FakeReply(stdout=b"<rpc-reply/>")
    with pytest.raises(InfoError, match=r"^show system information detail: unexpected reply$"):
        await fetch(connected, Info, "show system information detail")


ALARMS_CMD = "show system alarms | display xml"

ALARMS = b"""<rpc-reply xmlns:junos="http://xml.juniper.net/junos/24.4R1-S2.9/junos">
    <alarm-information xmlns="http://xml.juniper.net/junos/24.4R0/junos-alarm">
        <alarm-summary>
            <active-alarm-count>2</active-alarm-count>
        </alarm-summary>
        <alarm-detail>
            <alarm-time junos:seconds="1797141652">
                2026-12-13 06:00:52 UTC
            </alarm-time>
            <alarm-class>Minor</alarm-class>
            <alarm-description>L2 and L3 Filters(250) usage requires a license</alarm-description>
            <alarm-short-description>L2 and L3 Filters</alarm-short-description>
            <alarm-type>System</alarm-type>
        </alarm-detail>
        <alarm-detail>
            <alarm-time junos:seconds="1796606287">
                2026-12-07 01:18:07 UTC
            </alarm-time>
            <alarm-class>Minor</alarm-class>
            <alarm-description>Rescue configuration is not set</alarm-description>
            <alarm-short-description>no-rescue</alarm-short-description>
            <alarm-type>Configuration</alarm-type>
        </alarm-detail>
    </alarm-information>
    <cli>
        <banner></banner>
    </cli>
</rpc-reply>
"""

NO_ALARMS = b"""<rpc-reply xmlns:junos="http://xml.juniper.net/junos/24.4R1-S2.9/junos">
    <alarm-information xmlns="http://xml.juniper.net/junos/24.4R0/junos-alarm">
        <alarm-summary>
            <no-active-alarms/>
        </alarm-summary>
    </alarm-information>
    <cli>
        <banner></banner>
    </cli>
</rpc-reply>
"""


def test_system_alarms_constants() -> None:
    assert get.system.Alarms.CMD == "show system alarms"
    assert get.system.Alarms.TAG == "alarm-information"


async def test_system_alarms(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs[ALARMS_CMD] = FakeReply(stdout=ALARMS)
    alarms = await connected.do(get.system.alarms())
    assert alarms.alarm_summary == get.alarms.AlarmSummary(active_alarm_count=2, no_active_alarms=False)
    assert len(alarms.alarm_detail) == 2
    assert alarms.alarm_detail[0] == get.alarms.AlarmDetail(
        alarm_time="2026-12-13 06:00:52 UTC",
        alarm_time_seconds=1797141652,
        alarm_class="Minor",
        alarm_description="L2 and L3 Filters(250) usage requires a license",
        alarm_short_description="L2 and L3 Filters",
        alarm_type="System",
    )
    assert [a.alarm_short_description for a in alarms.alarm_detail] == ["L2 and L3 Filters", "no-rescue"]


async def test_system_no_alarms(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs[ALARMS_CMD] = FakeReply(stdout=NO_ALARMS)
    alarms = await connected.do(get.system.alarms())
    assert alarms.alarm_summary == get.alarms.AlarmSummary(active_alarm_count=None, no_active_alarms=True)
    assert alarms.alarm_detail == []


async def test_system_alarms_unexpected_reply(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs[ALARMS_CMD] = FakeReply(stdout=b"<rpc-reply><cli/></rpc-reply>")
    with pytest.raises(InfoError, match=r"^show system alarms: unexpected reply$"):
        await connected.do(get.system.alarms())


def test_get_exports_only_public_api() -> None:
    assert sorted(get.__all__) == ["InfoError", "alarms", "chassis", "interfaces", "system"]
    for internal in ("fetch", "raise_error", "XmlInfo", "Cmd"):
        assert not hasattr(get, internal)


# --- XmlInfo base class ---


def test_xml_info_requires_cmd_and_tag() -> None:
    with pytest.raises(TypeError, match="NoCmd: CMD must be a str"):

        class NoCmd(XmlInfo):
            TAG: ClassVar[str] = "x"

    with pytest.raises(TypeError, match="NoTag: TAG must be a str"):

        class NoTag(XmlInfo):
            CMD: ClassVar[str] = "show x"

    with pytest.raises(TypeError, match="BadCmd: CMD must be a str"):

        class BadCmd(XmlInfo):
            CMD = 1  # type: ignore[assignment]
            TAG: ClassVar[str] = "x"


def test_xml_info_abstract_base_without_cmd() -> None:
    class Shared(XmlInfo, abstract=True):
        TAG: ClassVar[str] = "x"

    class Concrete(Shared):
        CMD: ClassVar[str] = "show x"

    assert Concrete.cmd() == "show x"


def test_xml_info_from_xml_is_abstract() -> None:
    class NoParser(XmlInfo):
        CMD: ClassVar[str] = "show x"
        TAG: ClassVar[str] = "x"

    with pytest.raises(TypeError, match="abstract method"):
        NoParser()  # type: ignore[abstract]


def test_xml_info_default_cmd() -> None:
    assert Info.cmd() == "show system information"
    assert get.system.Alarms.cmd() == "show system alarms"


def test_alarm_information_is_abstract() -> None:
    assert issubclass(get.alarms.AlarmInformation, XmlInfo)
    assert not hasattr(get.alarms.AlarmInformation, "CMD")
    assert issubclass(get.system.Alarms, get.alarms.AlarmInformation)


def public_info_actions() -> list[tuple[str, Any]]:
    result = []
    for module in (get.system, get.chassis, get.interfaces):
        for name, value in vars(module).items():
            if inspect.isfunction(value) and hasattr(value, "__wrapped__") and value.__module__ == module.__name__:
                result.append((f"{module.__name__.rsplit('.', 1)[-1]}.{name}", value))
    return result


@pytest.mark.parametrize(("name", "act"), public_info_actions(), ids=[n for n, _ in public_info_actions()])
def test_public_actions_return_xml_info(name: str, act: Any) -> None:
    cls = inspect.get_annotations(act.__wrapped__, eval_str=False)["return"]
    cls = getattr(inspect.getmodule(act), cls)
    assert issubclass(cls, XmlInfo), name
    assert cls.cmd().startswith(cls.CMD)
    assert isinstance(act(), InfoAction)
