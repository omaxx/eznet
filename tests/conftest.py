import socket
from typing import Any

import asyncssh
import pytest
from fakes import FakeConnect, FakeScp

from eznet.device import Device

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


@pytest.fixture
def fake_scp(monkeypatch: pytest.MonkeyPatch) -> FakeScp:
    fake = FakeScp()
    monkeypatch.setattr(asyncssh, "scp", fake)
    return fake
