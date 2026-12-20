from __future__ import annotations

import asyncio
import codecs
import ipaddress
import logging
import socket
import warnings
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from enum import Enum, auto
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING

from eznet import settings
from eznet.context import current as current_options
from eznet.device.action import action

with warnings.catch_warnings():
    # asyncssh imports DSA from cryptography >= 51, which warns on import
    warnings.filterwarnings("ignore", message="DSA is deprecated")
    import asyncssh

if TYPE_CHECKING:
    from rich.console import Console

    from eznet.device import Device

logger = logging.getLogger(__name__)


class State(Enum):
    DISCONNECTED = auto()
    CONNECTING = auto()
    CONNECTED = auto()
    DISCONNECTING = auto()


async def resolve(host: str) -> str:
    """Return `host` if it is an IPv4/IPv6 address, otherwise resolve it to the first address."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
        return str(infos[0][4][0])
    return host


class CmdExec:
    def __init__(self, cmd: str) -> None:
        self.cmd = cmd
        self.stdout_bytes = bytearray()
        self.stderr_bytes = bytearray()
        self.exit_code: int | None = None

    @property
    def stdout(self) -> str:
        return self.stdout_bytes.decode(encoding=settings.DEFAULT_ENCODING, errors="ignore")

    @property
    def stderr(self) -> str:
        return self.stderr_bytes.decode(encoding=settings.DEFAULT_ENCODING, errors="ignore")

    def __bool__(self) -> bool:
        return self.exit_code == 0


class FileTransfer:
    def __init__(self, file_name: str) -> None:
        self.file_name = file_name
        self.received_bytes: int = 0
        self.total_bytes: int = 0
        self.speed: float = 0

    def __repr__(self) -> str:
        received_part = self.received_bytes / self.total_bytes if self.total_bytes > 0 else 1
        return (
            f"{self.file_name}\t"
            f"{self.received_bytes:,}\tof\t{self.total_bytes:,}\t"
            f"[ {received_part:.0%} ]\t"
            f"at {self.speed:,.0f} Bps"
        )


class _Session(asyncssh.SSHClientSession[bytes]):
    def __init__(self, conn: Connection, execution: CmdExec, console: Console | None = None) -> None:
        self.conn = conn
        self.execution = execution
        self.console = console
        self.start_time = self.log_time = monotonic()
        # incremental decoders keep multibyte characters split between packets
        self._stdout_decoder = codecs.getincrementaldecoder(settings.DEFAULT_ENCODING)(errors="ignore")
        self._stderr_decoder = codecs.getincrementaldecoder(settings.DEFAULT_ENCODING)(errors="ignore")

    def data_received(self, data: bytes, datatype: asyncssh.DataType) -> None:
        if datatype == asyncssh.EXTENDED_DATA_STDERR:  # pyright: ignore[reportPrivateImportUsage]
            self.execution.stderr_bytes.extend(data)
            decoder, style = self._stderr_decoder, "red italic"
        else:
            self.execution.stdout_bytes.extend(data)
            decoder, style = self._stdout_decoder, "italic"
        if self.console is not None and (text := decoder.decode(data)):
            self.console.print(text, end="", style=style, markup=False, highlight=False)
        current_time = monotonic()
        if current_time - self.log_time > settings.LONG_REQUEST_LOG_TIMEOUT:
            logger.info(
                f"{self.conn.device}: {self.conn}: execute `{self.execution.cmd}`: RUNNING: received "
                f"{len(self.execution.stdout_bytes) + len(self.execution.stderr_bytes):,} bytes"
                f" in {current_time - self.start_time:.0f} sec"
            )
            self.log_time = current_time

    def exit_status_received(self, status: int) -> None:
        self.execution.exit_code = status


def _decode_path(path: bytes) -> str:
    return path.decode(settings.DEFAULT_ENCODING, errors="replace")


class _Progress:
    """scp progress handler: tracks current FileTransfer in executions and logs progress."""

    def __init__(self, conn: Connection, label: str, transfer: FileTransfer) -> None:
        self.conn = conn
        self.label = label
        self.transfer = transfer
        self.tracked_files: list[str] = []
        self.file_start_time = self.log_time = monotonic()
        self.log_received = 0

    def __call__(self, src_path: bytes, dst_path: bytes, received: int, total: int) -> None:
        src_file, dst_file = _decode_path(src_path), _decode_path(dst_path)
        if dst_file not in self.tracked_files:
            self.tracked_files.append(dst_file)

        if self.transfer.file_name != src_file:
            self.conn.executions.remove(self.transfer)
            self.transfer = FileTransfer(src_file)
            self.conn.executions.append(self.transfer)

        self.transfer.received_bytes = received
        self.transfer.total_bytes = total

        current_time = monotonic()
        received_part = received / total if total > 0 else 1
        if received == total:
            t_delta = current_time - self.file_start_time
            speed = received / t_delta if t_delta > 0 else 0
            logger.info(
                f"{self.conn.device}: {self.conn}: {self.label} `{src_file}`: {received:,} of {total:,}:"
                f" {received_part:.0%} at {speed:,.0f} Bps"
            )
            self.file_start_time = self.log_time = current_time
            self.log_received = 0
            self.transfer.speed = speed
        elif (t_delta := current_time - self.log_time) > settings.LONG_REQUEST_LOG_TIMEOUT:
            speed = (received - self.log_received) / t_delta
            logger.info(
                f"{self.conn.device}: {self.conn}: {self.label}ing `{src_file}`: {received:,} of {total:,}:"
                f" {received_part:.0%} at {speed:,.0f} Bps"
            )
            self.log_time = current_time
            self.log_received = received
            self.transfer.speed = speed


class _Client(asyncssh.SSHClient):
    def __init__(self, on_connection_lost: Callable[[Exception | None], None]) -> None:
        self._on_connection_lost = on_connection_lost

    def connection_lost(self, exc: Exception | None) -> None:
        self._on_connection_lost(exc)


class Connection:
    def __init__(self, device: Device, iface: int | str, executions: list[CmdExec | FileTransfer]) -> None:
        self.device = device
        self.iface = iface
        self.executions = executions  # shared with SSH.executions
        self.ip: str | None = None
        self.client: asyncssh.SSHClientConnection | None = None
        self.state = State.DISCONNECTED
        self.error: Exception | None = None
        self.lock = asyncio.Lock()

    def __str__(self) -> str:
        if isinstance(self.iface, str) or self.ip is None:
            return f"ssh({self.iface})"
        return f"ssh({self.ip})"

    async def connect(self) -> None:
        async with self.lock:
            if self.client is not None:
                return
            self.state = State.CONNECTING
            self.error = None
            logger.info(f"{self.device}: {self}: CONNECTING")
            try:
                self.ip = await resolve(self.device.ips[self.iface])
                self.client = await asyncssh.connect(
                    self.ip,
                    username=self.device.user_name,
                    password=self.device.user_pass,
                    client_factory=lambda: _Client(self._connection_lost),
                )
            except (
                PermissionError,
                asyncssh.PermissionDenied,
            ) as exc:
                self.state = State.DISCONNECTED
                self.error = exc
                logger.error(f"{self.device}: {self}: {exc.__class__.__name__}: {exc}")
                raise PermissionError(f"{self.device}: {self}: {exc.__class__.__name__}: {exc}") from exc
            except (
                socket.gaierror,
                TimeoutError,
                asyncio.exceptions.TimeoutError,
                ConnectionError,
                OSError,  # Network unreachable
                asyncssh.Error,
            ) as exc:
                self.state = State.DISCONNECTED
                self.error = exc
                logger.error(f"{self.device}: {self}: {exc.__class__.__name__}: {exc}")
                raise ConnectionError(f"{self.device}: {self}: {exc.__class__.__name__}: {exc}") from exc
            except asyncio.CancelledError as exc:
                self.state = State.DISCONNECTED
                logger.warning(f"{self.device}: {self}: {exc.__class__.__name__}: {exc}")
                raise
            except Exception as exc:
                self.state = State.DISCONNECTED
                self.error = exc
                logger.critical(f"{self.device}: {self}: {exc.__class__.__name__}: {exc}")
                raise
            else:
                self.state = State.CONNECTED
                logger.info(f"{self.device}: {self}: CONNECTED")

    def _connection_lost(self, exc: Exception | None) -> None:
        if self.client is None:
            return
        self.client = None
        self.state = State.DISCONNECTED
        if exc is None:
            logger.info(f"{self.device}: {self}: DISCONNECTED")
        else:
            self.error = exc
            logger.error(f"{self.device}: {self}: {exc.__class__.__name__}: {exc}")

    async def disconnect(self) -> None:
        async with self.lock:
            if (client := self.client) is None:
                return
            self.state = State.DISCONNECTING
            logger.info(f"{self.device}: {self}: DISCONNECTING")
            client.close()
            await client.wait_closed()

    async def run(
        self,
        cmd: str,
        *,
        stdin: str | None = None,
        timeout: float | None = None,
    ) -> CmdExec:
        """Run `cmd`; prints the command and its output to `options(console=...)` if set."""
        timeout = timeout if timeout is not None else settings.DEFAULT_CMD_TIMEOUT
        # read here, in the caller's context: asyncssh session callbacks don't run in it
        console = current_options().console
        if (client := self.client) is None:
            raise RuntimeError(f"{self.device}: {self}: not connected")
        stdin_bytes = stdin.encode(settings.DEFAULT_ENCODING) if stdin is not None else None

        execution = CmdExec(cmd)
        self.executions.append(execution)
        chan: asyncssh.SSHClientChannel[bytes] | None = None
        if console is not None:
            console.print(cmd, style="bold", markup=False, highlight=False)
        logger.info(f"{self.device}: {self}: execute `{cmd}`")
        try:
            async with asyncio.timeout(timeout):
                chan, _ = await client.create_session(lambda: _Session(self, execution, console), cmd, encoding=None)
                if stdin_bytes is not None:
                    chan.write(stdin_bytes)
                    chan.write_eof()
                await chan.wait_closed()
        except (
            TimeoutError,
            asyncssh.Error,
        ) as exc:
            if chan is not None:
                chan.close()
            logger.error(f"{self.device}: {self}: execute `{cmd}`: {exc.__class__.__name__}: {exc}")
            raise RuntimeError(f"{self.device}: {self}: execute `{cmd}`: {exc.__class__.__name__}: {exc}") from exc
        except asyncio.CancelledError as exc:
            if chan is not None:
                chan.close()
            logger.warning(f"{self.device}: {self}: execute `{cmd}`: {exc.__class__.__name__}: {exc}")
            raise
        else:
            logger.info(
                f"{self.device}: {self}: execute `{cmd}`: DONE: exit code {execution.exit_code}: "
                f"got reply: {len(execution.stdout_bytes)} bytes / {len(execution.stderr_bytes)} bytes"
            )
            if execution.stdout:
                logger.debug(f"{self.device}: {self}: execute `{cmd}`: stdout:\n{execution.stdout}")
            if execution.stderr:
                logger.debug(f"{self.device}: {self}: execute `{cmd}`: stderr:\n{execution.stderr}")
            return execution
        finally:
            self.executions.remove(execution)

    async def download(self, src: str, dst: str | Path) -> list[str]:
        """Copy remote `src` to local `dst`, return list of local files written."""
        if (client := self.client) is None:
            raise RuntimeError(f"{self.device}: {self}: not connected")
        return await self._transfer("download", (client, src), dst, src)

    async def upload(self, src: str | Path, dst: str) -> list[str]:
        """Copy local `src` to remote `dst`, return list of remote files written."""
        if (client := self.client) is None:
            raise RuntimeError(f"{self.device}: {self}: not connected")
        return await self._transfer("upload", src, (client, dst), str(src))

    async def _transfer(
        self,
        label: str,
        scp_src: str | Path | tuple[asyncssh.SSHClientConnection, str],
        scp_dst: str | Path | tuple[asyncssh.SSHClientConnection, str],
        initial_file_name: str,
    ) -> list[str]:
        src_name = scp_src[1] if isinstance(scp_src, tuple) else scp_src
        dst_name = scp_dst[1] if isinstance(scp_dst, tuple) else scp_dst
        progress = _Progress(self, label, FileTransfer(initial_file_name))
        self.executions.append(progress.transfer)
        try:
            await asyncssh.scp(scp_src, scp_dst, progress_handler=progress, preserve=True, recurse=True)
        except (
            asyncssh.Error,
            OSError,
        ) as exc:
            logger.error(
                f"{self.device}: {self}: {label} `{src_name}` --> `{dst_name}`: {exc.__class__.__name__}: {exc}"
            )
            raise
        except asyncio.CancelledError as exc:
            logger.warning(
                f"{self.device}: {self}: {label} `{src_name}` --> `{dst_name}`: {exc.__class__.__name__}: {exc}"
            )
            raise
        else:
            logger.info(f"{self.device}: {self}: {label} `{src_name}` --> `{dst_name}`: DONE")
            return progress.tracked_files
        finally:
            self.executions.remove(progress.transfer)


class SSH:
    def __init__(self, device: Device) -> None:
        self.device = device
        self.executions: list[CmdExec | FileTransfer] = []  # commands and transfers running now, over all interfaces
        self._conns = {iface: Connection(device, iface, self.executions) for iface in device.ips}

    def __getitem__(self, iface: int | str) -> Connection:
        try:
            return self._conns[iface]
        except KeyError:
            raise KeyError(f"{self.device}: ssh({iface}): unknown interface") from None

    def is_connected(self, iface: int | str = 0) -> bool:
        return self[iface].state is State.CONNECTED

    async def connect(self, iface: int | str = 0) -> None:
        await self[iface].connect()

    async def disconnect(self, iface: int | str = 0) -> None:
        await self[iface].disconnect()

    async def run(
        self,
        cmd: str,
        iface: int | str = 0,
        *,
        stdin: str | None = None,
        timeout: float | None = None,
    ) -> CmdExec:
        return await self[iface].run(cmd, stdin=stdin, timeout=timeout)

    async def download(self, src: str, dst: str | Path, iface: int | str = 0) -> list[str]:
        return await self[iface].download(src, dst)

    async def upload(self, src: str | Path, dst: str, iface: int | str = 0) -> list[str]:
        return await self[iface].upload(src, dst)

    @asynccontextmanager
    async def __call__(self, iface: int | str = 0) -> AsyncGenerator[Connection]:
        conn = self[iface]
        await conn.connect()
        try:
            yield conn
        finally:
            await conn.disconnect()


# Actions for `Device.do` / `DeviceGroup.do`, e.g. `await device.do(ssh.run("show version"))`


@action
async def is_connected(device: Device, iface: int | str = 0) -> bool:
    return device.ssh.is_connected(iface)


@action
async def connect(device: Device, iface: int | str = 0) -> None:
    await device.ssh.connect(iface)


@action
async def disconnect(device: Device, iface: int | str = 0) -> None:
    await device.ssh.disconnect(iface)


@action
async def run(
    device: Device,
    cmd: str,
    iface: int | str = 0,
    *,
    stdin: str | None = None,
    timeout: float | None = None,
) -> CmdExec:
    return await device.ssh.run(cmd, iface, stdin=stdin, timeout=timeout)


@action
async def download(device: Device, src: str, dst: str | Path, iface: int | str = 0) -> list[str]:
    return await device.ssh.download(src, dst, iface)


@action
async def upload(device: Device, src: str | Path, dst: str, iface: int | str = 0) -> list[str]:
    return await device.ssh.upload(src, dst, iface)
