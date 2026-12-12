"""Fake asyncssh objects for tests."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import asyncssh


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
