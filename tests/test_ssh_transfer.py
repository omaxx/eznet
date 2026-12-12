import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import asyncssh
import pytest
from fakes import FakeConnect

from eznet.device import Device
from eznet.device.drivers.ssh import FileTransfer

LOGGER = "eznet.device.drivers.ssh"


@dataclass
class FakeScp:
    """Fake asyncssh.scp: reports progress for `files` as (src, dst, size), in `chunks` steps per file."""

    files: list[tuple[str, str, int]] = field(default_factory=list)
    chunks: int = 2
    error: Exception | None = None
    hang: bool = False
    calls: list[dict[str, Any]] = field(default_factory=list)
    on_progress: Callable[[], None] | None = None

    async def __call__(self, src: Any, dst: Any, *, progress_handler: Any, **kwargs: Any) -> None:
        self.calls.append({"src": src, "dst": dst, **kwargs})
        for src_file, dst_file, size in self.files:
            steps = [size * (i + 1) // self.chunks for i in range(self.chunks)] if size else [0]
            for received in steps:
                progress_handler(src_file.encode(), dst_file.encode(), received, size)
                if self.on_progress is not None:
                    self.on_progress()
                await asyncio.sleep(0)
        if self.hang:
            await asyncio.Event().wait()
        if self.error is not None:
            raise self.error


@pytest.fixture
def fake_scp(monkeypatch: pytest.MonkeyPatch) -> FakeScp:
    fake = FakeScp()
    monkeypatch.setattr(asyncssh, "scp", fake)
    return fake


def fake_clock(monkeypatch: pytest.MonkeyPatch, *times: float) -> None:
    clock = iter(times)
    monkeypatch.setattr("eznet.device.drivers.ssh.monotonic", lambda: next(clock))


def transfers(device: Device) -> list[FileTransfer]:
    """Running transfers; fails if executions has anything else."""
    result = [e for e in device.ssh.executions if isinstance(e, FileTransfer)]
    assert len(result) == len(device.ssh.executions)
    return result


def messages(caplog: pytest.LogCaptureFixture) -> list[tuple[int, str]]:
    return [(r.levelno, r.getMessage()) for r in caplog.records]


async def test_download(device: Device, fake_connect: FakeConnect, fake_scp: FakeScp) -> None:
    fake_scp.files = [("/var/log/messages", "/tmp/messages", 100)]
    await device.ssh.connect()
    files = await device.ssh.download("/var/log/messages", "/tmp/messages")
    assert files == ["/tmp/messages"]
    client = fake_connect.conns["10.0.0.1"]
    assert fake_scp.calls == [
        {"src": (client, "/var/log/messages"), "dst": "/tmp/messages", "preserve": True, "recurse": True}
    ]


async def test_upload(device: Device, fake_connect: FakeConnect, fake_scp: FakeScp) -> None:
    fake_scp.files = [("/tmp/junos.tgz", "/var/tmp/junos.tgz", 100)]
    await device.ssh.connect("eth0")
    files = await device.ssh.upload("/tmp/junos.tgz", "/var/tmp/junos.tgz", "eth0")
    assert files == ["/var/tmp/junos.tgz"]
    client = fake_connect.conns["10.0.0.2"]
    assert fake_scp.calls[0]["src"] == "/tmp/junos.tgz"
    assert fake_scp.calls[0]["dst"] == (client, "/var/tmp/junos.tgz")


@pytest.mark.parametrize("method", ["download", "upload"])
async def test_transfer_when_not_connected_fails(device: Device, fake_scp: FakeScp, method: str) -> None:
    with pytest.raises(RuntimeError, match=r"r1: ssh\(0\): not connected"):
        await getattr(device.ssh, method)("/a", "/b")
    assert fake_scp.calls == []


async def test_recursive_download_tracks_all_files(
    device: Device, fake_connect: FakeConnect, fake_scp: FakeScp
) -> None:
    fake_scp.files = [("/logs/a", "/tmp/logs/a", 10), ("/logs/b", "/tmp/logs/b", 0)]
    seen: list[list[str]] = []
    fake_scp.on_progress = lambda: seen.append([t.file_name for t in transfers(device)])
    await device.ssh.connect()
    files = await device.ssh.download("/logs", "/tmp/logs")
    assert files == ["/tmp/logs/a", "/tmp/logs/b"]
    assert seen == [["/logs/a"], ["/logs/a"], ["/logs/b"]]  # one FileTransfer, replaced per file
    assert device.ssh.executions == []


async def test_transfer_in_executions_while_running(
    device: Device, fake_connect: FakeConnect, fake_scp: FakeScp
) -> None:
    fake_scp.hang = True
    await device.ssh.connect()
    task = asyncio.create_task(device.ssh.download("/var/log/messages", "/tmp/"))
    await asyncio.sleep(0.01)
    [transfer] = transfers(device)
    assert transfer.file_name == "/var/log/messages"
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert device.ssh.executions == []


async def test_transfer_progress_fields(device: Device, fake_connect: FakeConnect, fake_scp: FakeScp) -> None:
    fake_scp.files = [("/f", "/tmp/f", 3000)]
    states: list[tuple[int, int]] = []
    fake_scp.on_progress = lambda: states.append(
        (transfers(device)[0].received_bytes, transfers(device)[0].total_bytes)
    )
    await device.ssh.connect()
    await device.ssh.download("/f", "/tmp/f")
    assert states == [(1500, 3000), (3000, 3000)]


async def test_transfer_logs_done_with_speed(
    device: Device,
    fake_connect: FakeConnect,
    fake_scp: FakeScp,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_scp.files = [("/f", "/tmp/f", 2000)]
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger=LOGGER)
    fake_clock(monkeypatch, 0, 5, 20)  # start, then one tick per chunk
    await device.ssh.download("/f", "/tmp/f")
    assert messages(caplog) == [
        (logging.INFO, "r1: ssh(10.0.0.1): download `/f`: 2,000 of 2,000: 100% at 100 Bps"),
        (logging.INFO, "r1: ssh(10.0.0.1): download `/f` --> `/tmp/f`: DONE"),
    ]


async def test_transfer_logs_progress_of_long_transfer(
    device: Device,
    fake_connect: FakeConnect,
    fake_scp: FakeScp,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_scp.files = [("/f", "/tmp/f", 2000)]
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger=LOGGER)
    fake_clock(monkeypatch, 0, 11, 20)
    await device.ssh.upload("/f", "/tmp/f")
    assert messages(caplog)[:2] == [
        (logging.INFO, "r1: ssh(10.0.0.1): uploading `/f`: 1,000 of 2,000: 50% at 91 Bps"),
        (logging.INFO, "r1: ssh(10.0.0.1): upload `/f`: 2,000 of 2,000: 100% at 100 Bps"),
    ]


async def test_transfer_empty_file(
    device: Device, fake_connect: FakeConnect, fake_scp: FakeScp, caplog: pytest.LogCaptureFixture
) -> None:
    fake_scp.files = [("/empty", "/tmp/empty", 0)]
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger=LOGGER)
    assert await device.ssh.download("/empty", "/tmp/empty") == ["/tmp/empty"]
    assert messages(caplog)[0][1].endswith("download `/empty`: 0 of 0: 100% at 0 Bps")


async def test_transfer_non_ascii_file_name(device: Device, fake_connect: FakeConnect, fake_scp: FakeScp) -> None:
    fake_scp.files = [("/café", "/tmp/café", 10)]
    await device.ssh.connect()
    assert await device.ssh.download("/café", "/tmp/") == ["/tmp/caf��"]


@pytest.mark.parametrize(
    "error",
    [asyncssh.SFTPFailure("scp failed"), asyncssh.SFTPNoSuchFile("no such file"), FileNotFoundError("no such file")],
)
async def test_transfer_error(
    device: Device, fake_connect: FakeConnect, fake_scp: FakeScp, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    fake_scp.error = error
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger=LOGGER)
    with pytest.raises(type(error)) as exc_info:
        await device.ssh.download("/a", "/b")
    assert exc_info.value is error
    assert messages(caplog) == [
        (logging.ERROR, f"r1: ssh(10.0.0.1): download `/a` --> `/b`: {error.__class__.__name__}: {error}")
    ]
    assert device.ssh.executions == []


async def test_transfer_cancelled_is_logged_as_warning(
    device: Device, fake_connect: FakeConnect, fake_scp: FakeScp, caplog: pytest.LogCaptureFixture
) -> None:
    fake_scp.hang = True
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger=LOGGER)
    task = asyncio.create_task(device.ssh.upload("/a", "/b"))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert messages(caplog) == [(logging.WARNING, "r1: ssh(10.0.0.1): upload `/a` --> `/b`: CancelledError: ")]


@pytest.mark.parametrize(
    ("received", "total", "speed", "expected"),
    [
        (1500, 3000, 1234.4, "/f\t1,500\tof\t3,000\t[ 50% ]\tat 1,234 Bps"),
        (0, 0, 0, "/f\t0\tof\t0\t[ 100% ]\tat 0 Bps"),
    ],
)
def test_file_transfer_repr(received: int, total: int, speed: float, expected: str) -> None:
    transfer = FileTransfer("/f")
    transfer.received_bytes, transfer.total_bytes, transfer.speed = received, total, speed
    assert repr(transfer) == expected
