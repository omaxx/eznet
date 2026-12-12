import asyncio
import logging
import socket
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import asyncssh
import pytest

from eznet.device import Device
from eznet.device.drivers.ssh import State


@dataclass
class FakeResult:
    stdout: str | bytes | None


@dataclass
class FakeConnection:
    host: str
    outputs: dict[str, str | bytes | None]
    client: asyncssh.SSHClient
    commands: list[str] = field(default_factory=list)
    closed: bool = False

    async def run(self, cmd: str) -> FakeResult:
        self.commands.append(cmd)
        return FakeResult(self.outputs.get(cmd, ""))

    def close(self) -> None:
        self.closed = True
        self.client.connection_lost(None)

    def lose(self, exc: Exception | None) -> None:
        """Simulate connection closed by remote side."""
        self.closed = True
        self.client.connection_lost(exc)

    async def wait_closed(self) -> None:
        pass


@dataclass
class FakeConnect:
    outputs: dict[str, str | bytes | None] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)
    conns: dict[str, FakeConnection] = field(default_factory=dict)
    exc: Exception | None = None

    async def __call__(
        self, host: str, client_factory: Callable[[], asyncssh.SSHClient], **kwargs: Any
    ) -> FakeConnection:
        self.calls.append({"host": host, **kwargs})
        await asyncio.sleep(0)  # let other tasks run, like a real connect does
        if self.exc is not None:
            raise self.exc
        self.conns[host] = FakeConnection(host, self.outputs, client_factory())
        return self.conns[host]


DNS = {"r1": "192.0.2.1", "r1-mgmt": "2001:db8::1"}


@pytest.fixture(autouse=True)
def fake_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    def getaddrinfo(host: str, port: Any, *args: Any, **kwargs: Any) -> list[tuple[Any, ...]]:
        if host not in DNS:
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        return [(socket.AF_UNSPEC, socket.SOCK_STREAM, 0, "", (DNS[host], 0))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


@pytest.fixture
def fake_connect(monkeypatch: pytest.MonkeyPatch) -> FakeConnect:
    fake = FakeConnect()
    monkeypatch.setattr(asyncssh, "connect", fake)
    return fake


@pytest.fixture
def device() -> Device:
    return Device(
        "r1",
        ip={0: "10.0.0.1", "eth0": "10.0.0.2", "lo0": "10.0.0.3"},
        user_name="admin",
        user_pass="secret",
    )


async def test_connect_uses_device_params(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect()
    assert device.ssh.is_connected()
    assert fake_connect.calls == [{"host": "10.0.0.1", "username": "admin", "password": "secret"}]


@pytest.mark.parametrize(
    ("ip", "expected_host"),
    [
        (None, "192.0.2.1"),
        ("10.0.0.1", "10.0.0.1"),
        (["10.0.0.1", "10.0.0.2"], "10.0.0.1"),
        ({"mgmt": "10.0.0.2", 0: "10.0.0.1"}, "10.0.0.1"),
    ],
)
async def test_connect_uses_default_ip(
    fake_connect: FakeConnect,
    ip: str | list[str] | dict[int | str, str] | None,
    expected_host: str,
) -> None:
    device = Device("r1", ip=ip)
    await device.ssh.connect()
    assert fake_connect.calls[0]["host"] == expected_host


async def test_connect_over_interface(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect("eth0")
    assert device.ssh.is_connected("eth0")
    assert not device.ssh.is_connected()
    assert fake_connect.calls[0]["host"] == "10.0.0.2"


async def test_connect_over_list_index(fake_connect: FakeConnect) -> None:
    device = Device("r1", ip=["10.0.0.1", "10.0.0.2"])
    await device.ssh.connect(1)
    assert fake_connect.calls[0]["host"] == "10.0.0.2"


async def test_connect_over_several_interfaces(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect()
    await device.ssh.connect("eth0")
    assert device.ssh.is_connected()
    assert device.ssh.is_connected("eth0")
    assert [call["host"] for call in fake_connect.calls] == ["10.0.0.1", "10.0.0.2"]


async def test_connect_twice_reuses_connection(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect("eth0")
    await device.ssh.connect("eth0")
    assert len(fake_connect.calls) == 1


@pytest.mark.parametrize(
    ("ip", "iface"),
    [
        ([], 0),
        ({"mgmt": "10.0.0.2"}, 0),
        ("10.0.0.1", "eth0"),
    ],
)
async def test_unknown_interface_fails(
    fake_connect: FakeConnect,
    ip: str | list[str] | dict[int | str, str],
    iface: int | str,
) -> None:
    device = Device("r1", ip=ip)
    with pytest.raises(KeyError, match=rf"r1: ssh\({iface}\): unknown interface"):
        await device.ssh.connect(iface)
    with pytest.raises(KeyError, match="unknown interface"):
        device.ssh[iface]
    assert fake_connect.calls == []


def test_connections_created_for_all_interfaces(device: Device) -> None:
    for iface in (0, "eth0", "lo0"):
        conn = device.ssh[iface]
        assert conn.iface == iface
        assert conn.device is device
        assert conn.state is State.DISCONNECTED
    assert device.ssh["eth0"] is device.ssh["eth0"]


async def test_disconnect_interface(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect()
    await device.ssh.connect("eth0")
    await device.ssh.disconnect("eth0")
    assert device.ssh.is_connected()
    assert not device.ssh.is_connected("eth0")
    assert fake_connect.conns["10.0.0.2"].closed
    assert not fake_connect.conns["10.0.0.1"].closed


async def test_disconnect_default(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect()
    await device.ssh.connect("eth0")
    await device.ssh.disconnect()
    assert not device.ssh.is_connected()
    assert device.ssh.is_connected("eth0")
    assert fake_connect.conns["10.0.0.1"].closed
    assert not fake_connect.conns["10.0.0.2"].closed


async def test_disconnect_when_not_connected(device: Device) -> None:
    await device.ssh.disconnect()
    await device.ssh.disconnect("eth0")
    assert not device.ssh.is_connected()


async def test_run_returns_stdout(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show version"] = "Junos: 23.4R1"
    await device.ssh.connect()
    assert await device.ssh.run("show version") == "Junos: 23.4R1"
    assert fake_connect.conns["10.0.0.1"].commands == ["show version"]


async def test_run_over_interface(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect()
    await device.ssh.connect("lo0")
    await device.ssh.run("show version", "lo0")
    assert fake_connect.conns["10.0.0.3"].commands == ["show version"]
    assert fake_connect.conns["10.0.0.1"].commands == []


@pytest.mark.parametrize(
    ("stdout", "expected"),
    [(b"bytes output", "bytes output"), (None, "")],
)
async def test_run_normalizes_stdout(
    device: Device, fake_connect: FakeConnect, stdout: bytes | None, expected: str
) -> None:
    fake_connect.outputs["cmd"] = stdout
    await device.ssh.connect()
    assert await device.ssh.run("cmd") == expected


async def test_run_when_not_connected_fails(device: Device) -> None:
    with pytest.raises(RuntimeError, match=r"r1: ssh\(0\): not connected"):
        await device.ssh.run("show version")


async def test_run_over_not_connected_interface_fails(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect()
    with pytest.raises(RuntimeError, match=r"r1: ssh\(lo0\): not connected"):
        await device.ssh.run("show version", "lo0")


async def test_context_manager(device: Device, fake_connect: FakeConnect) -> None:
    async with device.ssh() as conn:
        assert conn is device.ssh[0]
        assert conn.state is State.CONNECTED
    assert not device.ssh.is_connected()
    assert fake_connect.conns["10.0.0.1"].closed


async def test_context_manager_over_interface(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect()
    async with device.ssh("eth0") as conn:
        assert conn is device.ssh["eth0"]
        await conn.run("show version")
    assert not device.ssh.is_connected("eth0")
    assert device.ssh.is_connected()
    assert fake_connect.conns["10.0.0.2"].commands == ["show version"]


async def test_context_manager_disconnects_on_error(device: Device, fake_connect: FakeConnect) -> None:
    with pytest.raises(RuntimeError, match="boom"):
        async with device.ssh("eth0"):
            raise RuntimeError("boom")
    assert not device.ssh.is_connected("eth0")
    assert fake_connect.conns["10.0.0.2"].closed


async def test_state_changes(device: Device, fake_connect: FakeConnect) -> None:
    conn = device.ssh["eth0"]
    states = [conn.state]
    await conn.connect()
    states.append(conn.state)
    await conn.disconnect()
    states.append(conn.state)
    assert states == [State.DISCONNECTED, State.CONNECTED, State.DISCONNECTED]


async def test_connection_methods(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show version"] = "Junos: 23.4R1"
    conn = device.ssh["lo0"]
    await conn.connect()
    assert device.ssh.is_connected("lo0")
    assert await conn.run("show version") == "Junos: 23.4R1"
    await conn.disconnect()
    assert not device.ssh.is_connected("lo0")
    assert fake_connect.conns["10.0.0.3"].closed


async def test_state_change_is_logged(
    device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="eznet.device.drivers.ssh")
    await device.ssh.connect("eth0")
    await device.ssh.connect("eth0")
    await device.ssh.disconnect("eth0")
    await device.ssh.disconnect("eth0")
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.INFO, "r1: ssh(eth0): CONNECTING"),
        (logging.INFO, "r1: ssh(eth0): CONNECTED"),
        (logging.INFO, "r1: ssh(eth0): DISCONNECTING"),
        (logging.INFO, "r1: ssh(eth0): DISCONNECTED"),
    ]


async def test_log_uses_ip_for_int_iface(
    device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="eznet.device.drivers.ssh")
    await device.ssh.connect()
    await device.ssh.disconnect()
    assert [r.getMessage() for r in caplog.records] == [
        "r1: ssh(0): CONNECTING",  # ip is not resolved yet
        "r1: ssh(10.0.0.1): CONNECTED",
        "r1: ssh(10.0.0.1): DISCONNECTING",
        "r1: ssh(10.0.0.1): DISCONNECTED",
    ]


async def test_log_uses_resolved_ip(fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="eznet.device.drivers.ssh")
    await Device("r1").ssh.connect()
    assert [r.getMessage() for r in caplog.records] == [
        "r1: ssh(0): CONNECTING",
        "r1: ssh(192.0.2.1): CONNECTED",
    ]


@pytest.mark.parametrize(
    ("host", "expected_ip"),
    [
        ("10.0.0.1", "10.0.0.1"),
        ("2001:db8::2", "2001:db8::2"),
        ("r1", "192.0.2.1"),
        ("r1-mgmt", "2001:db8::1"),
    ],
)
async def test_connect_resolves_ip(fake_connect: FakeConnect, host: str, expected_ip: str) -> None:
    device = Device("r1", ip={"mgmt": host})
    await device.ssh.connect("mgmt")
    assert device.ssh["mgmt"].ip == expected_ip
    assert fake_connect.calls[0]["host"] == expected_ip


async def test_connect_resolution_failure(fake_connect: FakeConnect) -> None:
    device = Device("r1", ip="unknown-host")
    with pytest.raises(ConnectionError, match=r"r1: ssh\(0\): gaierror: .*Name or service not known") as exc_info:
        await device.ssh.connect()
    assert isinstance(exc_info.value.__cause__, socket.gaierror)
    assert device.ssh[0].state is State.DISCONNECTED
    assert fake_connect.calls == []


@pytest.mark.parametrize(
    ("exc", "level", "message"),
    [
        (None, logging.INFO, "r1: ssh(eth0): DISCONNECTED"),
        (ConnectionResetError("reset by peer"), logging.ERROR, "r1: ssh(eth0): ConnectionResetError: reset by peer"),
    ],
)
async def test_connection_lost(
    device: Device,
    fake_connect: FakeConnect,
    caplog: pytest.LogCaptureFixture,
    exc: Exception | None,
    level: int,
    message: str,
) -> None:
    await device.ssh.connect("eth0")
    caplog.set_level(logging.INFO, logger="eznet.device.drivers.ssh")
    fake_connect.conns["10.0.0.2"].lose(exc)
    conn = device.ssh["eth0"]
    assert conn.state is State.DISCONNECTED
    assert conn.client is None
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [(level, message)]


async def test_reconnect_after_connection_lost(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect("eth0")
    fake_connect.conns["10.0.0.2"].lose(ConnectionResetError())
    await device.ssh.connect("eth0")
    assert device.ssh.is_connected("eth0")
    assert len(fake_connect.calls) == 2


async def test_disconnect_is_logged_once(
    device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture
) -> None:
    await device.ssh.connect("eth0")
    caplog.set_level(logging.INFO, logger="eznet.device.drivers.ssh")
    await device.ssh.disconnect("eth0")
    assert [r.getMessage() for r in caplog.records] == [
        "r1: ssh(eth0): DISCONNECTING",
        "r1: ssh(eth0): DISCONNECTED",
    ]


async def test_concurrent_connects_open_one_connection(device: Device, fake_connect: FakeConnect) -> None:
    await asyncio.gather(device.ssh.connect("eth0"), device.ssh.connect("eth0"))
    assert device.ssh.is_connected("eth0")
    assert len(fake_connect.calls) == 1


async def test_disconnect_waits_for_connect(device: Device, fake_connect: FakeConnect) -> None:
    await asyncio.gather(device.ssh.connect("eth0"), device.ssh.disconnect("eth0"))
    assert not device.ssh.is_connected("eth0")
    assert device.ssh["eth0"].client is None
    assert fake_connect.conns["10.0.0.2"].closed


async def test_state_is_connecting_during_connect(device: Device, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[State] = []

    async def connect(host: str, **kwargs: Any) -> None:
        seen.append(device.ssh["eth0"].state)
        raise ConnectionRefusedError("refused")

    monkeypatch.setattr(asyncssh, "connect", connect)
    with pytest.raises(ConnectionError):
        await device.ssh.connect("eth0")
    assert seen == [State.CONNECTING]


async def test_state_is_disconnecting_during_disconnect(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect("eth0")
    fake = fake_connect.conns["10.0.0.2"]
    seen: list[State] = []
    close = fake.close

    def record_and_close() -> None:
        seen.append(device.ssh["eth0"].state)
        close()

    fake.close = record_and_close  # type: ignore[method-assign]
    await device.ssh.disconnect("eth0")
    assert seen == [State.DISCONNECTING]
    assert device.ssh["eth0"].state is State.DISCONNECTED


@pytest.mark.parametrize(
    ("exc", "expected_type", "level"),
    [
        (PermissionError("denied"), PermissionError, logging.ERROR),
        (asyncssh.PermissionDenied("denied"), PermissionError, logging.ERROR),
        (socket.gaierror("denied"), ConnectionError, logging.ERROR),
        (TimeoutError("denied"), ConnectionError, logging.ERROR),
        (ConnectionRefusedError("denied"), ConnectionError, logging.ERROR),
        (OSError("denied"), ConnectionError, logging.ERROR),
        (asyncssh.ConnectionLost("denied"), ConnectionError, logging.ERROR),
        (ValueError("denied"), ValueError, logging.CRITICAL),
    ],
)
async def test_connect_failure(
    device: Device,
    fake_connect: FakeConnect,
    caplog: pytest.LogCaptureFixture,
    exc: Exception,
    expected_type: type[Exception],
    level: int,
) -> None:
    fake_connect.exc = exc
    name = exc.__class__.__name__
    caplog.set_level(logging.INFO, logger="eznet.device.drivers.ssh")
    with pytest.raises(expected_type) as exc_info:
        await device.ssh.connect("eth0")
    if expected_type is ValueError:
        assert exc_info.value is exc
    else:
        assert str(exc_info.value) == f"r1: ssh(eth0): {name}: denied"
        assert exc_info.value.__cause__ is exc
    conn = device.ssh["eth0"]
    assert conn.state is State.DISCONNECTED
    assert conn.client is None
    assert conn.error is exc
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.INFO, "r1: ssh(eth0): CONNECTING"),
        (level, f"r1: ssh(eth0): {name}: denied"),
    ]


async def test_connect_after_failure(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.exc = ConnectionRefusedError("refused")
    with pytest.raises(ConnectionError):
        await device.ssh.connect("eth0")
    assert device.ssh["eth0"].error is not None
    fake_connect.exc = None
    await device.ssh.connect("eth0")
    assert device.ssh.is_connected("eth0")
    assert device.ssh["eth0"].error is None


async def test_connect_cancelled(
    device: Device, fake_connect: FakeConnect, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def hang(host: str, **kwargs: Any) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(asyncssh, "connect", hang)
    caplog.set_level(logging.INFO, logger="eznet.device.drivers.ssh")
    task = asyncio.create_task(device.ssh.connect("eth0"))
    await asyncio.sleep(0.01)
    states = [device.ssh["eth0"].state]
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    states.append(device.ssh["eth0"].state)
    assert states == [State.CONNECTING, State.DISCONNECTED]
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.INFO, "r1: ssh(eth0): CONNECTING"),
        (logging.WARNING, "r1: ssh(eth0): CancelledError: "),
    ]

    monkeypatch.setattr(asyncssh, "connect", fake_connect)
    await device.ssh.connect("eth0")  # lock is released
    assert device.ssh.is_connected("eth0")


def test_error_is_none_initially(device: Device) -> None:
    assert device.ssh["eth0"].error is None


@pytest.mark.parametrize("exc", [None, ConnectionResetError("reset by peer")])
async def test_connection_lost_saves_error(device: Device, fake_connect: FakeConnect, exc: Exception | None) -> None:
    await device.ssh.connect("eth0")
    fake_connect.conns["10.0.0.2"].lose(exc)
    assert device.ssh["eth0"].error is exc


async def test_disconnect_keeps_no_error(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect("eth0")
    await device.ssh.disconnect("eth0")
    assert device.ssh["eth0"].error is None


async def test_cancelled_error_is_not_saved(device: Device, monkeypatch: pytest.MonkeyPatch) -> None:
    conn = device.ssh["eth0"]
    conn.error = ConnectionResetError("old error")

    async def hang(host: str, **kwargs: Any) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(asyncssh, "connect", hang)
    task = asyncio.create_task(conn.connect())
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert conn.error is None  # cleared on CONNECTING, CancelledError not saved
