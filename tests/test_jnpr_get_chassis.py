"""`jnpr.get.chassis` with real vMX outputs from outputs/chassis/."""

from pathlib import Path
from typing import Any

import pytest
from fakes import FakeConnect, FakeReply
from generate_fact_class import parse_sections

from eznet.device import Device
from eznet.device.jnpr import CommandError, get
from eznet.device.jnpr.get import FactError, alarms, chassis
from eznet.device.jnpr.get.base import XmlFact

OUTPUTS = Path(__file__).parent.parent / "outputs" / "chassis"


@pytest.fixture
async def connected(device: Device, fake_connect: FakeConnect) -> Device:
    for path in OUTPUTS.glob("*.md"):
        for cmd, xml in parse_sections(path.read_text()):
            fake_connect.outputs[f"{cmd} | display xml"] = FakeReply(stdout=xml.encode())
    await device.ssh.connect()
    return device


@pytest.mark.parametrize(
    ("cls", "cmd", "tag"),
    [
        (chassis.Alarms, "show chassis alarms", "alarm-information"),
        (chassis.Firmware, "show chassis firmware", "firmware-information"),
        (chassis.Fpc, "show chassis fpc", "fpc-information"),
        (chassis.Hardware, "show chassis hardware", "chassis-inventory"),
        (chassis.RoutingEngine, "show chassis routing-engine", "route-engine-information"),
    ],
)
def test_constants(cls: type[XmlFact], cmd: str, tag: str) -> None:
    assert cmd == cls.CMD
    assert tag == cls.TAG


def test_alarms_classes_are_shared() -> None:
    assert issubclass(chassis.Alarms, alarms.AlarmInformation)
    assert issubclass(get.system.Alarms, alarms.AlarmInformation)
    assert chassis.Alarms.CMD != get.system.Alarms.CMD


async def test_alarms(connected: Device) -> None:
    result = await connected.do(chassis.alarms())
    assert isinstance(result, chassis.Alarms)
    assert result.alarm_summary == alarms.AlarmSummary(no_active_alarms=True)
    assert result.alarm_detail == []


async def test_firmware(connected: Device) -> None:
    result = await connected.do(chassis.firmware())
    assert result.chassis is not None
    assert result.chassis.style == "firmware"
    module = result.chassis.chassis_module["FPC 0"]
    assert [(f.type, f.firmware_version) for f in module.firmware] == [
        ("ROM", "PC Bios"),
        ("O/S", "Version 24.4R1-S2.9 by builder on 2025-03-06 01:58:58 UTC"),
    ]


async def test_fpc(connected: Device) -> None:
    result = await connected.do(chassis.fpc())
    assert result.style == "brief"
    assert list(result.fpc) == list(range(12))
    fpc0 = result.fpc[0]
    assert fpc0.state == "Online"
    assert fpc0.temperature == "Testing"
    assert fpc0.temperature_celsius == 0
    assert isinstance(fpc0.cpu_total, int)  # value changes between collections
    assert fpc0.memory_dram_size == 511
    assert result.fpc[1] == chassis.FpcSlot(slot=1, state="Empty")


async def test_fpc_pic_status(connected: Device) -> None:
    result = await connected.do(chassis.fpc(pic_status=True))
    assert result.style == "pic-style"
    fpc0 = result.fpc[0]
    assert fpc0.description == "Virtual FPC"
    assert fpc0.pic == {0: chassis.Pic(pic_slot=0, pic_state="Online", pic_type="Virtual")}


async def test_hardware(connected: Device) -> None:
    result = await connected.do(chassis.hardware())
    assert result.chassis is not None
    assert result.chassis.serial_number == "VM6B16094BB1"
    assert list(result.chassis.chassis_module) == ["Midplane", "Routing Engine 0", "CB 0", "FPC 0"]
    fpc0 = result.chassis.chassis_module["FPC 0"]
    assert fpc0.description == "Virtual FPC"
    assert list(fpc0.chassis_sub_module) == ["CPU", "MIC 0"]
    pic0 = fpc0.chassis_sub_module["MIC 0"].chassis_sub_sub_module["PIC 0"]
    assert pic0.description == "Virtual"


async def test_routing_engine(connected: Device) -> None:
    result = await connected.do(chassis.routing_engine())
    re0 = result.route_engine[0]
    assert re0.mastership_state == "master"
    assert re0.memory_dram_size == "963 MB"
    assert isinstance(re0.cpu_idle, int)  # load values change between collections
    assert isinstance(re0.load_average_one, float)
    assert isinstance(re0.up_time_seconds, int)
    assert re0.model == "RE-VMX"


async def test_unexpected_reply(connected: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show chassis fpc | display xml"] = FakeReply(stdout=b"<rpc-reply><cli/></rpc-reply>")
    with pytest.raises(FactError, match=r"^show chassis fpc \| display xml: unexpected reply$"):
        await connected.do(chassis.fpc())


@pytest.mark.parametrize(
    ("action", "cmd"),
    [
        (chassis.fpc(), "show chassis fpc"),
        (chassis.fpc(pic_status=True), "show chassis fpc pic-status"),
        (chassis.hardware(), "show chassis hardware"),
        (chassis.hardware(extensive=True), "show chassis hardware extensive"),
        (chassis.alarms(), "show chassis alarms"),
        (chassis.firmware(), "show chassis firmware"),
        (chassis.routing_engine(), "show chassis routing-engine"),
    ],
)
async def test_commands(device: Device, fake_connect: FakeConnect, action: Any, cmd: str) -> None:
    await device.ssh.connect()
    with pytest.raises(CommandError):  # empty fake reply: only the command matters here
        await device.do(action)
    assert fake_connect.conns["10.0.0.1"].commands == [f"{cmd} | display xml"]


def test_actions_without_free_form_args() -> None:
    with pytest.raises(TypeError):
        chassis.alarms("| save /var/tmp/x")  # type: ignore[call-arg]
    with pytest.raises(TypeError, match="pic_status='pic-status': expected bool"):
        chassis.fpc("pic-status")  # type: ignore[arg-type]
