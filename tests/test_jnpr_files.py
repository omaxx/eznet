from pathlib import Path
from typing import Literal

import asyncssh
import pytest
from fakes import FakeConnect, FakeReply, FakeScp

from eznet.device import Device
from eznet.device.jnpr import CommandError, download, download_tar


@pytest.fixture(autouse=True)
def fixed_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("eznet.device.jnpr.files.secrets.token_hex", lambda nbytes: "abcd")


@pytest.fixture
async def connected(device: Device, fake_connect: FakeConnect) -> Device:
    await device.ssh.connect()
    return device


def cli_commands(fake_connect: FakeConnect) -> list[str]:
    return fake_connect.conns["10.0.0.1"].commands


def scp_calls(fake_scp: FakeScp) -> list[tuple[str, str]]:
    return [(call["src"][1], str(call["dst"])) for call in fake_scp.calls]


async def test_download(connected: Device, fake_connect: FakeConnect, fake_scp: FakeScp, tmp_path: Path) -> None:
    await connected.run(download("/var/log/messages", tmp_path))
    assert cli_commands(fake_connect) == []
    assert scp_calls(fake_scp) == [("/var/log/messages", f"{tmp_path}/messages")]


async def test_download_creates_local_folder(connected: Device, fake_scp: FakeScp, tmp_path: Path) -> None:
    local = tmp_path / "logs" / "r1"
    await connected.run(download("/var/log/messages", local))
    assert local.is_dir()


async def test_download_local_path_is_file(connected: Device, fake_scp: FakeScp, tmp_path: Path) -> None:
    local = tmp_path / "file"
    local.write_text("")
    with pytest.raises(FileExistsError):
        await connected.run(download("/var/log/messages", local))
    assert fake_scp.calls == []


async def test_download_from_host(connected: Device, fake_scp: FakeScp, tmp_path: Path) -> None:
    await connected.run(download("/var/log/messages", tmp_path, host=True))
    assert scp_calls(fake_scp) == [("/hostvar/log/messages", f"{tmp_path}/messages")]


async def test_download_from_host_outside_var(connected: Device, fake_scp: FakeScp, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="r1: download: host path must be under /var: /etc/passwd"):
        await connected.run(download("/etc/passwd", tmp_path, host=True))
    assert fake_scp.calls == []


async def test_download_from_re(
    connected: Device, fake_connect: FakeConnect, fake_scp: FakeScp, tmp_path: Path
) -> None:
    await connected.run(download("/var/log/messages", tmp_path, re="re1"))
    assert cli_commands(fake_connect) == [
        "file copy re1:/var/log/messages /tmp/re1.abcd.messages",
        "file delete /tmp/re1.abcd.messages",
    ]
    assert scp_calls(fake_scp) == [("/tmp/re1.abcd.messages", f"{tmp_path}/re1.messages")]


async def test_download_from_both_res(
    connected: Device, fake_connect: FakeConnect, fake_scp: FakeScp, tmp_path: Path
) -> None:
    await connected.run(download("/var/log/messages", tmp_path, re="both", tmp_folder="/var/tmp"))
    assert cli_commands(fake_connect) == [
        "file copy re0:/var/log/messages /var/tmp/re0.abcd.messages",
        "file delete /var/tmp/re0.abcd.messages",
        "file copy re1:/var/log/messages /var/tmp/re1.abcd.messages",
        "file delete /var/tmp/re1.abcd.messages",
    ]
    assert scp_calls(fake_scp) == [
        ("/var/tmp/re0.abcd.messages", f"{tmp_path}/re0.messages"),
        ("/var/tmp/re1.abcd.messages", f"{tmp_path}/re1.messages"),
    ]


async def test_download_deletes_tmp_file_on_failure(
    connected: Device, fake_connect: FakeConnect, fake_scp: FakeScp, tmp_path: Path
) -> None:
    fake_scp.error = asyncssh.SFTPFailure("scp failed")
    with pytest.raises(asyncssh.SFTPFailure):
        await connected.run(download("/var/log/messages", tmp_path, re="re0"))
    assert cli_commands(fake_connect)[-1] == "file delete /tmp/re0.abcd.messages"


async def test_download_copy_error(
    connected: Device, fake_connect: FakeConnect, fake_scp: FakeScp, tmp_path: Path
) -> None:
    fake_connect.outputs["file copy re0:/nope /tmp/re0.abcd.nope"] = FakeReply(
        stdout=b"file copy re0:/nope\nerror: could not resolve file: /nope\n"
    )
    with pytest.raises(CommandError, match="could not resolve file"):
        await connected.run(download("/nope", tmp_path, re="re0"))
    assert fake_scp.calls == []


TAR = 'request routing-engine execute command "tar -czf /tmp/abcd.var.log.messages.tgz /var/log/messages"'


async def test_download_tar(connected: Device, fake_connect: FakeConnect, fake_scp: FakeScp, tmp_path: Path) -> None:
    await connected.run(download_tar("/var/log/messages", tmp_path))
    assert cli_commands(fake_connect) == [TAR, "file delete /tmp/abcd.var.log.messages.tgz"]
    assert scp_calls(fake_scp) == [("/tmp/abcd.var.log.messages.tgz", f"{tmp_path}/var.log.messages.tgz")]


async def test_download_tar_from_both_res(
    connected: Device, fake_connect: FakeConnect, fake_scp: FakeScp, tmp_path: Path
) -> None:
    await connected.run(download_tar("/var/log/messages", tmp_path, re="both"))
    assert cli_commands(fake_connect) == [
        TAR + " routing-engine both",
        "file rename re0:/tmp/abcd.var.log.messages.tgz /tmp/re0.abcd.var.log.messages.tgz",
        "file delete /tmp/re0.abcd.var.log.messages.tgz",
        "file rename re1:/tmp/abcd.var.log.messages.tgz /tmp/re1.abcd.var.log.messages.tgz",
        "file delete /tmp/re1.abcd.var.log.messages.tgz",
    ]
    assert [dst for _, dst in scp_calls(fake_scp)] == [
        f"{tmp_path}/re0.var.log.messages.tgz",
        f"{tmp_path}/re1.var.log.messages.tgz",
    ]


@pytest.mark.parametrize(("re", "suffix"), [("re0", " re0"), ("re1", " re1")])
async def test_download_tar_from_re(
    connected: Device,
    fake_connect: FakeConnect,
    fake_scp: FakeScp,
    tmp_path: Path,
    re: Literal["re0", "re1"],
    suffix: str,
) -> None:
    await connected.run(download_tar("/var/log/messages", tmp_path, re=re))
    assert cli_commands(fake_connect)[0] == TAR + suffix
    assert [dst for _, dst in scp_calls(fake_scp)] == [f"{tmp_path}/{re}.var.log.messages.tgz"]


@pytest.mark.parametrize(
    ("remote_path", "file_name"),
    [
        ("/var/log/*", "var.log..tgz"),  # old-code behaviour, see PLAN.md
        ("log/messages", "log.messages.tgz"),
    ],
)
async def test_download_tar_file_name(
    connected: Device, fake_scp: FakeScp, tmp_path: Path, remote_path: str, file_name: str
) -> None:
    await connected.run(download_tar(remote_path, tmp_path))
    assert scp_calls(fake_scp)[0][1] == f"{tmp_path}/{file_name}"


async def test_download_tar_deletes_tmp_file_on_failure(
    connected: Device, fake_connect: FakeConnect, fake_scp: FakeScp, tmp_path: Path
) -> None:
    fake_scp.error = asyncssh.SFTPFailure("scp failed")
    with pytest.raises(asyncssh.SFTPFailure):
        await connected.run(download_tar("/var/log/messages", tmp_path))
    assert cli_commands(fake_connect)[-1] == "file delete /tmp/abcd.var.log.messages.tgz"
