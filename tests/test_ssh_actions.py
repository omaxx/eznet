import pytest
from fakes import FakeConnect, FakeReply, FakeScp

from eznet.device import Device, DeviceGroup
from eznet.device.drivers import ssh
from eznet.device.drivers.ssh import CmdExec


@pytest.fixture
def devices() -> DeviceGroup:
    return DeviceGroup(
        [
            Device("r1", ip="10.0.1.1", site="sp"),
            Device("r2", ip="10.0.1.2", site="sp"),
            Device("r1", ip="10.0.2.1", site="lab"),
        ]
    )


async def test_connect_and_disconnect(device: Device, fake_connect: FakeConnect) -> None:
    assert await device.do(ssh.is_connected()) is False
    await device.do(ssh.connect())
    assert await device.do(ssh.is_connected()) is True
    await device.do(ssh.disconnect())
    assert await device.do(ssh.is_connected()) is False


async def test_connect_over_interface(device: Device, fake_connect: FakeConnect) -> None:
    await device.do(ssh.connect("eth0"))
    assert device.ssh.is_connected("eth0")
    assert not device.ssh.is_connected()
    assert await device.do(ssh.is_connected("eth0")) is True


async def test_run(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["cat"] = FakeReply(stdout=b"hello")
    await device.do(ssh.connect("lo0"))
    result = await device.do(ssh.run("cat", "lo0", stdin="hello", timeout=5))
    assert result.stdout == "hello"
    assert fake_connect.conns["10.0.0.3"].channels[0].stdin == b"hello"


async def test_download_and_upload(device: Device, fake_connect: FakeConnect, fake_scp: FakeScp) -> None:
    fake_scp.files = [("/var/log/messages", "/tmp/messages", 10)]
    await device.do(ssh.connect())
    assert await device.do(ssh.download("/var/log/messages", "/tmp/messages")) == ["/tmp/messages"]
    fake_scp.files = [("/tmp/junos.tgz", "/var/tmp/junos.tgz", 10)]
    assert await device.do(ssh.upload("/tmp/junos.tgz", "/var/tmp/junos.tgz")) == ["/var/tmp/junos.tgz"]


async def test_group_run_over_site(devices: DeviceGroup, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show version"] = FakeReply(stdout=b"Junos: 23.4R1\n")
    sp = devices(site="sp")
    assert await sp.do(ssh.connect()) == {"sp.r1": None, "sp.r2": None}
    results = await sp.do(ssh.run("show version"))
    assert {id: getattr(result, "stdout", result) for id, result in results.items()} == {
        "sp.r1": "Junos: 23.4R1\n",
        "sp.r2": "Junos: 23.4R1\n",
    }
    assert sorted(fake_connect.conns) == ["10.0.1.1", "10.0.1.2"]  # lab.r1 is not touched


async def test_group_run_not_connected_device(devices: DeviceGroup, fake_connect: FakeConnect) -> None:
    await devices["sp.r1"].do(ssh.connect())
    results = await devices(site="sp").do(ssh.run("show version"))
    ok = results["sp.r1"]
    assert isinstance(ok, CmdExec)
    assert ok.exit_code == 0
    error = results["sp.r2"]
    assert isinstance(error, RuntimeError)
    assert str(error) == "sp.r2: ssh(0): not connected"
