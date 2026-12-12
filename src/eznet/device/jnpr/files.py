from __future__ import annotations

import secrets
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal

from eznet.device.command import command

from .run import cli_cmd

if TYPE_CHECKING:
    from eznet.device import Device

type RE = Literal["re0", "re1", "both"]

FILE_CMD_TIMEOUT = 300.0
TMP_FOLDER = "/tmp"  # noqa: S108  # folder on the device, not a local temp folder


def _selected_res(re: RE) -> tuple[str, ...]:
    return ("re0", "re1") if re == "both" else (re,)


def _tmp_name(file_name: str) -> str:
    return f"{secrets.token_hex(2)}.{file_name}"


@command
async def download(
    device: Device,
    remote_path: PurePosixPath | str,
    local_path: Path | str = ".",
    re: RE | None = None,
    host: bool = False,
    tmp_folder: str = TMP_FOLDER,
) -> None:
    """Download `remote_path` to `local_path` directory; with `re`, from that RE (files get `<re>.` prefix)."""
    remote_path = PurePosixPath(remote_path)
    if host:
        if not remote_path.is_relative_to("/var"):
            raise ValueError(f"{device}: download: host path must be under /var: {remote_path}")
        remote_path = PurePosixPath("/hostvar") / remote_path.relative_to("/var")
    local_path = Path(local_path)
    local_path.mkdir(parents=True, exist_ok=True)
    file_name = remote_path.name

    if re is None:
        await device.ssh.download(str(remote_path), local_path / file_name)
        return

    tmp_name = _tmp_name(file_name)
    for re_name in _selected_res(re):
        tmp_file = f"{tmp_folder}/{re_name}.{tmp_name}"
        await device.run(cli_cmd(f"file copy {re_name}:{remote_path} {tmp_file}", timeout=FILE_CMD_TIMEOUT))
        try:
            await device.ssh.download(tmp_file, local_path / f"{re_name}.{file_name}")
        finally:
            await device.run(cli_cmd(f"file delete {tmp_file}"))


@command
async def download_tar(
    device: Device,
    remote_path: PurePosixPath | str,
    local_path: Path | str = ".",
    re: RE | None = None,
    tmp_folder: str = TMP_FOLDER,
) -> None:
    """Pack `remote_path` (may contain `*`) into .tgz on the device and download it to `local_path` directory."""
    remote_path = PurePosixPath(remote_path)
    local_path = Path(local_path)
    local_path.mkdir(parents=True, exist_ok=True)

    relative = remote_path.relative_to("/") if remote_path.is_absolute() else remote_path
    file_name = str(relative).replace("/", ".").replace("*", "") + ".tgz"
    tmp_name = _tmp_name(file_name)
    tmp_file = f"{tmp_folder}/{tmp_name}"

    re_command = {"re0": " re0", "re1": " re1", "both": " routing-engine both", None: ""}[re]
    await device.run(
        cli_cmd(
            f'request routing-engine execute command "tar -czf {tmp_file} {remote_path}"{re_command}',
            timeout=FILE_CMD_TIMEOUT,
        )
    )

    if re is None:
        try:
            await device.ssh.download(tmp_file, local_path / file_name)
        finally:
            await device.run(cli_cmd(f"file delete {tmp_file}"))
        return

    for re_name in _selected_res(re):
        re_tmp_file = f"{tmp_folder}/{re_name}.{tmp_name}"
        await device.run(cli_cmd(f"file rename {re_name}:{tmp_file} {re_tmp_file}", timeout=FILE_CMD_TIMEOUT))
        try:
            await device.ssh.download(re_tmp_file, local_path / f"{re_name}.{file_name}")
        finally:
            await device.run(cli_cmd(f"file delete {re_tmp_file}"))
