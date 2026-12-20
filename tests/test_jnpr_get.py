import dataclasses
import inspect
from typing import Any, ClassVar, Self

import pytest
from fakes import FakeConnect, FakeReply
from lxml import etree

from eznet.device import Device
from eznet.device.action import FetchAction
from eznet.device.jnpr import CommandError, get, run
from eznet.device.jnpr.get import FactError
from eznet.device.jnpr.get.base import Fact, TextFact, XmlFact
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
    assert issubclass(FactError, CommandError)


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
    with pytest.raises(FactError, match=r"^show system information \| display xml: unexpected reply$"):
        await connected.do(get.system.info())


async def test_system_info(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs[CMD] = FakeReply(stdout=SYSTEM_INFORMATION)
    info = await connected.do(get.system.info())
    assert info.hostname == "r1"
    assert info.sw_version == "23.4R1.10"
    assert fake_connect.conns["10.0.0.1"].commands == [CMD]


async def test_system_info_error_in_output(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs[CMD] = FakeReply(stdout=b"<rpc-reply><output>\n  command is not valid\n</output></rpc-reply>")
    with pytest.raises(FactError, match=r"^command is not valid$"):
        await connected.do(get.system.info())


async def test_system_info_unexpected_reply(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs[CMD] = FakeReply(stdout=b"<rpc-reply><cli/></rpc-reply>")
    with pytest.raises(FactError, match=r"^show system information \| display xml: unexpected reply$"):
        await connected.do(get.system.info())


async def test_system_info_cli_error(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs[CMD] = FakeReply(stdout=b"show system information\nerror: permission denied\n")
    with pytest.raises(CommandError, match="permission denied") as exc_info:
        await connected.do(get.system.info())
    assert not isinstance(exc_info.value, FactError)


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


async def test_fact_fetch_with_args(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show chassis fpc pic-status | display xml"] = FakeReply(
        stdout=b"<rpc-reply><fpc-information><fpc><slot>0</slot></fpc></fpc-information></rpc-reply>"
    )
    fpc = await get.chassis.Fpc.fetch(connected, pic_status=True)
    assert list(fpc.fpc) == [0]
    assert fake_connect.conns["10.0.0.1"].commands == ["show chassis fpc pic-status | display xml"]


async def test_fact_fetch_unexpected_reply_names_full_command(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show chassis fpc pic-status | display xml"] = FakeReply(stdout=b"<rpc-reply/>")
    with pytest.raises(FactError, match=r"^show chassis fpc pic-status \| display xml: unexpected reply$"):
        await get.chassis.Fpc.fetch(connected, pic_status=True)


async def test_fact_fetch_builds_command_from_arguments_only(connected: Device, fake_connect: FakeConnect) -> None:
    with pytest.raises(TypeError):
        await Info.fetch(connected, "show system information | save /var/tmp/x")  # Info._cmd() takes no arguments
    with pytest.raises(ValueError, match="invalid interface name"):
        await get.interfaces.Info.fetch(connected, "terse", "ge* | save /var/tmp/x")
    assert fake_connect.conns["10.0.0.1"].commands == []


async def test_fact_fetch_direct(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs[CMD] = FakeReply(stdout=SYSTEM_INFORMATION)
    assert (await Info.fetch(connected)) == (await connected.do(get.system.info()))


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
    with pytest.raises(FactError, match=r"^show system alarms \| display xml: unexpected reply$"):
        await connected.do(get.system.alarms())


def test_get_exports_only_public_api() -> None:
    assert sorted(get.__all__) == ["FactError", "alarms", "chassis", "interfaces", "system"]
    for internal in ("fetch", "raise_error", "Fact", "Cmd"):
        assert not hasattr(get, internal)


# --- Fact base class ---


def test_fact_requires_cmd() -> None:
    with pytest.raises(TypeError, match="NoCmd: CMD must be a str"):

        class NoCmd(TextFact):
            pass

    with pytest.raises(TypeError, match="BadCmd: CMD must be a str"):

        class BadCmd(TextFact):
            CMD = 1  # type: ignore[assignment]


def test_xml_fact_requires_cmd_and_tag() -> None:
    with pytest.raises(TypeError, match="NoCmd: CMD must be a str"):

        class NoCmd(XmlFact):
            TAG: ClassVar[str] = "x"

    with pytest.raises(TypeError, match="NoTag: TAG must be a str"):

        class NoTag(XmlFact):
            CMD: ClassVar[str] = "show x"


def test_text_fact_does_not_need_tag() -> None:
    class Uptime(TextFact):
        CMD: ClassVar[str] = "show system uptime"

        @classmethod
        def from_text(cls, text: str) -> Self:
            return cls()

    assert Uptime.cmd() == "show system uptime"  # plain text: no `| display xml`


def test_fact_abstract_base_without_cmd() -> None:
    class Shared(XmlFact, abstract=True):
        TAG: ClassVar[str] = "x"

    class Concrete(Shared):
        CMD: ClassVar[str] = "show x"

        @classmethod
        def from_xml(cls, xml: Any) -> Self:
            return cls()

    assert Concrete.cmd() == "show x | display xml"


def test_fact_parsers_are_abstract() -> None:
    class NoXmlParser(XmlFact):
        CMD: ClassVar[str] = "show x"
        TAG: ClassVar[str] = "x"

    class NoTextParser(TextFact):
        CMD: ClassVar[str] = "show x"

    for cls in (NoXmlParser, NoTextParser):
        with pytest.raises(TypeError, match="abstract method"):
            cls()  # type: ignore[abstract]


def test_fact_hierarchy() -> None:
    assert issubclass(XmlFact, Fact)
    assert issubclass(TextFact, Fact)


@dataclasses.dataclass(frozen=True)
class Version(TextFact):
    """Plain text fact for tests: `Hostname: r1` / `Junos: 23.4R1` lines."""

    CMD: ClassVar[str] = "show version"

    hostname: str | None = None
    junos: str | None = None

    @classmethod
    def from_text(cls, text: str) -> Self:
        values = dict(line.split(": ", 1) for line in text.splitlines() if ": " in line)
        if "Junos" not in values:
            raise FactError("show version: unexpected reply")
        return cls(hostname=values.get("Hostname"), junos=values.get("Junos"))


async def test_text_fact_fetch(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show version"] = FakeReply(stdout=b"Hostname: r1\nModel: mx960\nJunos: 23.4R1\n")
    version = await Version.fetch(connected)
    assert version == Version(hostname="r1", junos="23.4R1")
    assert fake_connect.conns["10.0.0.1"].commands == ["show version"]  # no `| display xml`


async def test_text_fact_unexpected_reply(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show version"] = FakeReply(stdout=b"nothing useful\n")
    with pytest.raises(FactError, match="show version: unexpected reply"):
        await Version.fetch(connected)


async def test_text_fact_cli_error(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show version"] = FakeReply(stdout=b"show version\nerror: permission denied\n")
    with pytest.raises(CommandError, match="permission denied"):
        await Version.fetch(connected)


def test_xml_fact_parse_without_device() -> None:
    info = Info.parse("show system information", SYSTEM_INFORMATION.decode())
    assert info.hostname == "r1"


async def test_xml_fact_parse_error(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs[CMD] = FakeReply(stdout=b"<rpc-reply><unclosed></rpc-reply>")
    with pytest.raises(FactError, match=r"show system information \| display xml: xml parse error"):
        await connected.do(get.system.info())


def test_fact_default_cmd() -> None:
    assert Info.cmd() == "show system information | display xml"
    assert get.system.Alarms.cmd() == "show system alarms | display xml"


def test_alarm_information_is_abstract() -> None:
    assert issubclass(get.alarms.AlarmInformation, XmlFact)
    assert not hasattr(get.alarms.AlarmInformation, "CMD")
    assert issubclass(get.system.Alarms, get.alarms.AlarmInformation)


def public_fetch_actions() -> list[tuple[str, Any]]:
    result = []
    for module in (get.system, get.chassis, get.interfaces):
        for name, value in vars(module).items():
            if inspect.isfunction(value) and hasattr(value, "__wrapped__") and value.__module__ == module.__name__:
                result.append((f"{module.__name__.rsplit('.', 1)[-1]}.{name}", value))
    return result


@pytest.mark.parametrize(("name", "act"), public_fetch_actions(), ids=[n for n, _ in public_fetch_actions()])
def test_public_actions_return_facts(name: str, act: Any) -> None:
    cls = inspect.get_annotations(act.__wrapped__, eval_str=False)["return"]
    cls = getattr(inspect.getmodule(act), cls)
    assert issubclass(cls, XmlFact), name
    assert cls.cmd() == f"{cls.CMD} | display xml"  # default command, XML output
    assert isinstance(act(), FetchAction)
