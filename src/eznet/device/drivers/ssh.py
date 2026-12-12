from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from enum import Enum, auto
from typing import TYPE_CHECKING

import asyncssh

if TYPE_CHECKING:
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


class _Client(asyncssh.SSHClient):
    def __init__(self, on_connection_lost: Callable[[Exception | None], None]) -> None:
        self._on_connection_lost = on_connection_lost

    def connection_lost(self, exc: Exception | None) -> None:
        self._on_connection_lost(exc)


class Connection:
    def __init__(self, device: Device, iface: int | str) -> None:
        self.device = device
        self.iface = iface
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

    async def run(self, cmd: str) -> str:
        if self.client is None:
            raise RuntimeError(f"{self.device}: {self}: not connected")
        result = await self.client.run(cmd)
        stdout = result.stdout
        if isinstance(stdout, bytes):
            return stdout.decode()
        return stdout or ""


class SSH:
    def __init__(self, device: Device) -> None:
        self.device = device
        self._conns = {iface: Connection(device, iface) for iface in device.ips}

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

    async def run(self, cmd: str, iface: int | str = 0) -> str:
        return await self[iface].run(cmd)

    @asynccontextmanager
    async def __call__(self, iface: int | str = 0) -> AsyncGenerator[Connection]:
        conn = self[iface]
        await conn.connect()
        try:
            yield conn
        finally:
            await conn.disconnect()
