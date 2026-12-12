import asyncio
import io
import logging
import socket
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import asyncssh
import pytest
from rich.console import Console

from eznet.device import Device
from eznet.device.drivers.ssh import CmdExec, State


@dataclass
class FakeReply:
    stdout: bytes = b""
    stderr: bytes = b""
    exit_code: int | None = 0
    hang: bool = False
    error: Exception | None = None


@dataclass
class FakeChannel:
    session: asyncssh.SSHClientSession[bytes]
    reply: FakeReply
    stdin: bytearray = field(default_factory=bytearray)
    eof: bool = False
    closed: bool = False

    def write(self, data: bytes) -> None:
        self.stdin.extend(data)

    def write_eof(self) -> None:
        self.eof = True

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        if self.reply.hang:
            await asyncio.Event().wait()
        # deliver output in two chunks to check that it is accumulated
        for data, datatype in ((self.reply.stdout, None), (self.reply.stderr, asyncssh.EXTENDED_DATA_STDERR)):
            half = len(data) // 2
            for chunk in (data[:half], data[half:]):
                if chunk:
                    self.session.data_received(chunk, datatype)
        if self.reply.exit_code is not None:
            self.session.exit_status_received(self.reply.exit_code)
        self.closed = True


@dataclass
class FakeConnection:
    host: str
    outputs: dict[str, FakeReply]
    client: asyncssh.SSHClient
    commands: list[str] = field(default_factory=list)
    channels: list[FakeChannel] = field(default_factory=list)
    closed: bool = False

    async def create_session(
        self, session_factory: Callable[[], asyncssh.SSHClientSession[bytes]], cmd: str, encoding: str | None
    ) -> tuple[FakeChannel, asyncssh.SSHClientSession[bytes]]:
        assert encoding is None
        self.commands.append(cmd)
        reply = self.outputs.get(cmd, FakeReply())
        if reply.error is not None:
            raise reply.error
        session = session_factory()
        self.channels.append(FakeChannel(session, reply))
        return self.channels[-1], session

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
    outputs: dict[str, FakeReply] = field(default_factory=dict)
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
        assert conn.executions is device.ssh.executions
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


async def test_run_returns_cmd_exec(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show version"] = FakeReply(stdout=b"Junos: 23.4R1\n")
    await device.ssh.connect()
    result = await device.ssh.run("show version")
    assert isinstance(result, CmdExec)
    assert result.cmd == "show version"
    assert result.stdout == "Junos: 23.4R1\n"
    assert result.stdout_bytes == b"Junos: 23.4R1\n"
    assert result.stderr == ""
    assert result.exit_code == 0
    assert result
    assert fake_connect.conns["10.0.0.1"].commands == ["show version"]


async def test_run_over_interface(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect()
    await device.ssh.connect("lo0")
    await device.ssh.run("show version", "lo0")
    assert fake_connect.conns["10.0.0.3"].commands == ["show version"]
    assert fake_connect.conns["10.0.0.1"].commands == []


async def test_run_separates_stdout_and_stderr(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["ls /nope"] = FakeReply(stdout=b"out", stderr=b"No such file", exit_code=2)
    await device.ssh.connect()
    result = await device.ssh.run("ls /nope")
    assert result.stdout == "out"
    assert result.stderr == "No such file"
    assert result.exit_code == 2
    assert not result


async def test_run_without_exit_code_is_false(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["cmd"] = FakeReply(exit_code=None)  # e.g. killed by signal
    await device.ssh.connect()
    result = await device.ssh.run("cmd")
    assert result.exit_code is None
    assert not result


async def test_run_ignores_invalid_utf8(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["cmd"] = FakeReply(stdout=b"ok\xff!")
    await device.ssh.connect()
    assert (await device.ssh.run("cmd")).stdout == "ok!"


async def test_run_with_stdin(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect()
    await device.ssh.run("cat", stdin="hello")
    chan = fake_connect.conns["10.0.0.1"].channels[0]
    assert chan.stdin == b"hello"
    assert chan.eof


async def test_run_without_stdin(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect()
    await device.ssh.run("cmd")
    chan = fake_connect.conns["10.0.0.1"].channels[0]
    assert chan.stdin == b""
    assert not chan.eof


async def test_run_timeout(device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture) -> None:
    fake_connect.outputs["hang"] = FakeReply(hang=True)
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger="eznet.device.drivers.ssh")
    with pytest.raises(RuntimeError, match=r"r1: ssh\(10.0.0.1\): execute `hang`: TimeoutError") as exc_info:
        await device.ssh.run("hang", timeout=0.01)
    assert isinstance(exc_info.value.__cause__, TimeoutError)
    assert fake_connect.conns["10.0.0.1"].channels[0].closed
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.INFO, "r1: ssh(10.0.0.1): execute `hang`"),
        (logging.ERROR, "r1: ssh(10.0.0.1): execute `hang`: TimeoutError: "),
    ]


async def test_run_default_timeout(device: Device, fake_connect: FakeConnect, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("eznet.settings.DEFAULT_CMD_TIMEOUT", 0.01)
    fake_connect.outputs["hang"] = FakeReply(hang=True)
    await device.ssh.connect()
    with pytest.raises(RuntimeError, match="TimeoutError"):
        await device.ssh.run("hang")


async def test_run_ssh_error(device: Device, fake_connect: FakeConnect) -> None:
    error = asyncssh.ChannelOpenError(asyncssh.OPEN_CONNECT_FAILED, "open failed")
    fake_connect.outputs["cmd"] = FakeReply(error=error)
    await device.ssh.connect()
    with pytest.raises(RuntimeError, match=r"execute `cmd`: ChannelOpenError: open failed") as exc_info:
        await device.ssh.run("cmd")
    assert exc_info.value.__cause__ is error


async def test_run_cancelled(device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture) -> None:
    fake_connect.outputs["hang"] = FakeReply(hang=True)
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger="eznet.device.drivers.ssh")
    task = asyncio.create_task(device.ssh.run("hang"))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert fake_connect.conns["10.0.0.1"].channels[0].closed
    assert caplog.records[-1].levelno == logging.WARNING
    assert caplog.records[-1].getMessage() == "r1: ssh(10.0.0.1): execute `hang`: CancelledError: "


async def test_run_logs(device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture) -> None:
    fake_connect.outputs["show version"] = FakeReply(stdout=b"Junos", stderr=b"warn", exit_code=0)
    await device.ssh.connect()
    caplog.set_level(logging.DEBUG, logger="eznet.device.drivers.ssh")
    await device.ssh.run("show version")
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.INFO, "r1: ssh(10.0.0.1): execute `show version`"),
        (logging.INFO, "r1: ssh(10.0.0.1): execute `show version`: DONE: exit code 0: got reply: 5 bytes / 4 bytes"),
        (logging.DEBUG, "r1: ssh(10.0.0.1): execute `show version`: stdout:\nJunos"),
        (logging.DEBUG, "r1: ssh(10.0.0.1): execute `show version`: stderr:\nwarn"),
    ]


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
    fake_connect.outputs["show version"] = FakeReply(stdout=b"Junos: 23.4R1")
    conn = device.ssh["lo0"]
    await conn.connect()
    assert device.ssh.is_connected("lo0")
    assert (await conn.run("show version")).stdout == "Junos: 23.4R1"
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


def make_console() -> tuple[Console, io.StringIO]:
    out = io.StringIO()
    return Console(file=out, force_terminal=False, width=200), out


async def test_run_prints_to_console(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show version"] = FakeReply(stdout=b"Junos: 23.4R1\n", stderr=b"warning\n")
    console, out = make_console()
    await device.ssh.connect()
    await device.ssh.run("show version", console=console)
    assert out.getvalue() == "show version\nJunos: 23.4R1\nwarning\n"


async def test_run_console_keeps_split_multibyte_chars(
    device: Device, fake_connect: FakeConnect, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("eznet.settings.DEFAULT_ENCODING", "utf-8")
    fake_connect.outputs["cmd"] = FakeReply(stdout="é".encode())  # fake splits it into b"\xc3" + b"\xa9"
    console, out = make_console()
    await device.ssh.connect()
    await device.ssh.run("cmd", console=console)
    assert out.getvalue() == "cmd\né"


async def test_run_console_does_not_parse_markup(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show [edit]"] = FakeReply(stdout=b"[edit]\nuser@r1# set [/foo] x\n")
    console, out = make_console()
    await device.ssh.connect()
    await device.ssh.run("show [edit]", console=console)
    assert out.getvalue() == "show [edit]\n[edit]\nuser@r1# set [/foo] x\n"


async def test_run_without_console_prints_nothing(
    device: Device, fake_connect: FakeConnect, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_connect.outputs["cmd"] = FakeReply(stdout=b"out")
    await device.ssh.connect()
    await device.ssh.run("cmd")
    assert capsys.readouterr().out == ""


async def test_executions_while_running(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["hang"] = FakeReply(hang=True)
    await device.ssh.connect()
    await device.ssh.connect("eth0")
    tasks = [asyncio.create_task(device.ssh.run("hang")), asyncio.create_task(device.ssh.run("hang", "eth0"))]
    await asyncio.sleep(0.01)
    assert [e.cmd for e in device.ssh.executions] == ["hang", "hang"]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    assert device.ssh.executions == []


async def test_executions_empty_after_run(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect()
    await device.ssh.run("cmd")
    assert device.ssh.executions == []


async def test_executions_empty_after_failure(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["hang"] = FakeReply(hang=True)
    fake_connect.outputs["bad"] = FakeReply(error=asyncssh.ChannelOpenError(asyncssh.OPEN_CONNECT_FAILED, "x"))
    await device.ssh.connect()
    for cmd in ("hang", "bad"):
        with pytest.raises(RuntimeError):
            await device.ssh.run(cmd, timeout=0.01)
    assert device.ssh.executions == []


def test_executions_are_per_device() -> None:
    assert Device("r1").ssh.executions is not Device("r2").ssh.executions


def test_default_encoding_is_ascii() -> None:
    from eznet import settings

    assert settings.DEFAULT_ENCODING == "ascii"


async def test_run_drops_non_ascii(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["cmd"] = FakeReply(stdout="descr: café\n".encode(), stderr="ошибка!".encode())
    console, out = make_console()
    await device.ssh.connect()
    result = await device.ssh.run("cmd", console=console)
    assert result.stdout == "descr: caf\n"
    assert result.stderr == "!"
    assert result.stdout_bytes == "descr: café\n".encode()  # raw bytes are kept
    assert out.getvalue() == "cmd\ndescr: caf\n!"


async def test_run_non_ascii_stdin_fails_before_opening_session(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect()
    with pytest.raises(UnicodeEncodeError):
        await device.ssh.run("cat", stdin="café")
    assert fake_connect.conns["10.0.0.1"].commands == []
    assert device.ssh.executions == []


def fake_clock(monkeypatch: pytest.MonkeyPatch, *times: float) -> None:
    clock = iter(times)
    monkeypatch.setattr("eznet.device.drivers.ssh.monotonic", lambda: next(clock))


def running_logs(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if "RUNNING" in r.getMessage()]


async def test_run_logs_progress_of_long_command(
    device: Device, fake_connect: FakeConnect, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # fake delivers 4 chunks: stdout b"aa" + b"aa", stderr b"b" + b"b"
    fake_connect.outputs["cmd"] = FakeReply(stdout=b"aaaa", stderr=b"bb")
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger="eznet.device.drivers.ssh")
    fake_clock(monkeypatch, 0, 5, 11, 12, 25)  # session start, then one tick per chunk
    await device.ssh.run("cmd")
    assert running_logs(caplog) == [
        "r1: ssh(10.0.0.1): execute `cmd`: RUNNING: received 4 bytes in 11 sec",
        "r1: ssh(10.0.0.1): execute `cmd`: RUNNING: received 6 bytes in 25 sec",
    ]


async def test_run_progress_formats_bytes(
    device: Device, fake_connect: FakeConnect, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    fake_connect.outputs["cmd"] = FakeReply(stdout=b"a" * 2000)
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger="eznet.device.drivers.ssh")
    fake_clock(monkeypatch, 0, 11, 12)
    await device.ssh.run("cmd")
    assert running_logs(caplog) == ["r1: ssh(10.0.0.1): execute `cmd`: RUNNING: received 1,000 bytes in 11 sec"]


async def test_run_short_command_has_no_progress_log(
    device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture
) -> None:
    fake_connect.outputs["cmd"] = FakeReply(stdout=b"aaaa", stderr=b"bb")
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger="eznet.device.drivers.ssh")
    await device.ssh.run("cmd")
    assert running_logs(caplog) == []
