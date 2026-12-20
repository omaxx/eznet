from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any, Literal
from xml.etree import ElementTree

from lxml import etree

from eznet import settings
from eznet.device.action import action

if TYPE_CHECKING:
    from eznet.device import Device

logger = logging.getLogger(__name__)


class CommandError(Exception):
    """Error reported by the device itself (as opposed to local or connection errors)."""


def _check_output_for_errors(device: Device, cmd: str, output: str, label: str = "cli_cmd") -> None:
    # Junos cli returns error in 2nd line of stdout as `error: syntax error, expecting <command>: ...`
    lines = output.splitlines()
    if len(lines) < 2:
        return
    status, sep, message = lines[1].partition(": ")
    if sep and status == "error":
        logger.warning(f"{device}: {label} `{cmd}`: ERROR: {message}")
        raise CommandError(message)


@action
async def cli_cmd(device: Device, cmd: str, timeout: float | None = None) -> str:
    result = await device.ssh.run(cmd, timeout=timeout)
    _check_output_for_errors(device, cmd, result.stdout)
    return result.stdout


@action
async def shell_cmd(
    device: Device,
    cmd: str,
    timeout: float | None = None,
    as_root: bool = False,
    re: Literal["re0", "re1"] | None = None,
) -> str:
    if not as_root:
        result = await device.ssh.run(f'start shell command "{cmd}"', timeout=timeout)
        output = result.stdout
    else:
        if device.root_pass is None:
            raise ValueError(f"{device}: shell_cmd: root_pass is not set")
        if re is None:
            result = await device.ssh.run(
                f'start shell user root command "{cmd}"',
                # stdin=device.root_pass,
                timeout=timeout,
            )
        else:
            result = await device.ssh.run(
                f"start shell user root command \"rsh -Ji {re} '{cmd}'\"",
                # stdin=device.root_pass,
                timeout=timeout,
            )
        output = result.stdout.removeprefix("Password:")
    _check_output_for_errors(device, cmd, output, label="shell_cmd")
    if stderr := result.stderr.strip():
        logger.warning(f"{device}: shell_cmd `{cmd}`: ERROR: {stderr}")
        raise CommandError(stderr)
    return output


@action
async def pfe_cmd(device: Device, cmd: str, fpc: int = 0, timeout: float | None = None) -> str:
    result = await device.ssh.run(f'request pfe execute target fpc{fpc} command "{cmd}" timeout 0', timeout=timeout)
    _check_output_for_errors(device, cmd, result.stdout, label="pfe_cmd")
    # output: `SENT: Ukern command: <cmd>`, status line, then command output
    parts = result.stdout.split("\n", 2)
    if len(parts) < 3:
        logger.warning(f"{device}: pfe_cmd `{cmd}`: ERROR: unexpected output: {result.stdout!r}")
        raise CommandError(f"unexpected output: {result.stdout!r}")
    _, error, output = parts
    error = error.rstrip("\r")
    if "error" in error:
        logger.warning(f"{device}: pfe_cmd `{cmd}`: ERROR: {error}")
        raise CommandError(error)
    return output


@action
async def re_cmd(
    device: Device,
    cmd: str,
    re: Literal["re0", "re1", "local", "other", "master", "backup", "both"],
    cli: bool = False,
    timeout: float | None = None,
) -> str:
    if re in ("re0", "re1"):
        cmd_re: str = re
    elif re in ("local", "other", "master", "backup", "both"):
        cmd_re = f"routing-engine {re}"
    else:
        raise ValueError(f"{device}: re_cmd: invalid re {re!r}")
    re_cmd_str = f"cli -c '{cmd}'" if cli else cmd
    result = await device.ssh.run(
        f'request routing-engine execute {cmd_re} command "{re_cmd_str}"',
        timeout=timeout,
    )
    _check_output_for_errors(device, cmd, result.stdout, label="re_cmd")
    return result.stdout


@action
async def host_cmd(device: Device, cmd: str, timeout: float | None = None) -> str:
    result = await device.ssh.run(f'request app-engine host-cmd "{cmd}"', timeout=timeout)
    _check_output_for_errors(device, cmd, result.stdout, label="host_cmd")
    return result.stdout


@action
async def xml_cmd(device: Device, cmd: str, timeout: float | None = None) -> ElementTree.Element:
    result = await device.ssh.run(f"{cmd} | display xml", timeout=timeout)

    # First check for junos error in stdout
    _check_output_for_errors(device, cmd, result.stdout, label="xml_cmd")

    output = result.stdout.replace(" xmlns=", " xmlnamespace=").replace("junos:", "")
    try:
        # device output is trusted; bundled expat protects against entity expansion attacks
        return ElementTree.fromstring(output)  # noqa: S314
    except ElementTree.ParseError as exc:
        logger.warning(f"{device}: xml_cmd `{cmd}`: ERROR: xml parse error: {exc}")
        raise CommandError(f"xml parse error: {exc}") from exc


def parse_lxml(output: str) -> etree._Element:
    """Parse `| display xml` output with lxml: namespaces removed by text replacement, entities not resolved.

    Raises `etree.XMLSyntaxError`.
    """
    output = output.replace(" xmlns=", " xmlnamespace=").replace("junos:", "")
    parser = etree.XMLParser(resolve_entities=False)
    # device output is trusted; entities are not resolved
    return etree.fromstring(output.encode(settings.DEFAULT_ENCODING), parser)


@action
async def lxml_cmd(device: Device, cmd: str, timeout: float | None = None) -> etree._Element:
    result = await device.ssh.run(f"{cmd} | display xml", timeout=timeout)

    # First check for junos error in stdout
    _check_output_for_errors(device, cmd, result.stdout, label="lxml_cmd")

    try:
        return parse_lxml(result.stdout)
    except etree.XMLSyntaxError as exc:
        logger.warning(f"{device}: lxml_cmd `{cmd}`: ERROR: xml parse error: {exc}")
        raise CommandError(f"xml parse error: {exc}") from exc


@action
async def json_cmd(device: Device, cmd: str, timeout: float | None = None) -> dict[str, Any]:
    result = await device.ssh.run(f"{cmd} | display json", timeout=timeout)

    # First check for junos error in stdout
    _check_output_for_errors(device, cmd, result.stdout, label="json_cmd")

    try:
        json_output = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        logger.warning(f"{device}: json_cmd `{cmd}`: ERROR: json parse error: {exc}")
        raise CommandError(f"json parse error: {exc}") from exc
    if not isinstance(json_output, dict):
        logger.warning(f"{device}: json_cmd `{cmd}`: ERROR: unexpected json type: {type(json_output).__name__}")
        raise CommandError(f"unexpected json type: {type(json_output).__name__}")

    return json_output
