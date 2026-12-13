from pathlib import Path
from typing import Any

import pytest
import yaml
from click.testing import CliRunner
from fakes import FakeConnect, FakeReply
from get_outputs import build_plan, collect, main, render

from eznet.device import Device

CONFIG = """
commands:
  - name: interfaces
    args: ["terse", "ge*"]
sections:
  - name: chassis
    commands:
      - name: alarms
      - name: fpc
        args: ["pic-status"]
  - name: system
    commands:
      - name: information
"""

XML = "<rpc-reply>\n    <ok/>\n</rpc-reply>\n"


@pytest.fixture
def config() -> dict[str, Any]:
    result: dict[str, Any] = yaml.safe_load(CONFIG)
    return result


@pytest.fixture
def replies(fake_connect: FakeConnect) -> FakeConnect:
    for cmd in [
        "show interfaces",
        "show interfaces terse",
        "show interfaces ge*",
        "show chassis alarms",
        "show chassis fpc",
        "show chassis fpc pic-status",
        "show system information",
    ]:
        fake_connect.outputs[f"{cmd} | display xml"] = FakeReply(
            stdout=f"<rpc-reply><cmd>{cmd}</cmd></rpc-reply>\n".encode()
        )
    return fake_connect


def test_build_plan(config: dict[str, Any]) -> None:
    assert build_plan(config) == {
        Path("interfaces.md"): ["show interfaces", "show interfaces terse", "show interfaces ge*"],
        Path("chassis/alarms.md"): ["show chassis alarms"],
        Path("chassis/fpc.md"): ["show chassis fpc", "show chassis fpc pic-status"],
        Path("system/information.md"): ["show system information"],
    }


def test_build_plan_empty() -> None:
    assert build_plan({}) == {}
    assert build_plan({"commands": None, "sections": [{"name": "chassis", "commands": None}]}) == {}


def test_render() -> None:
    assert render({"show chassis fpc": XML, "show chassis fpc pic-status": XML}) == (
        f"## show chassis fpc | display xml\n```xml\n{XML}```\n"
        "\n"
        f"## show chassis fpc pic-status | display xml\n```xml\n{XML}```\n"
    )


async def test_collect(device: Device, replies: FakeConnect, config: dict[str, Any], tmp_path: Path) -> None:
    failed = await collect(device, build_plan(config), tmp_path, "rewrite")
    assert failed == 0
    assert sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*.md")) == [
        "chassis/alarms.md",
        "chassis/fpc.md",
        "interfaces.md",
        "system/information.md",
    ]
    fpc = (tmp_path / "chassis/fpc.md").read_text()
    assert fpc == render(
        {
            "show chassis fpc": "<rpc-reply><cmd>show chassis fpc</cmd></rpc-reply>\n",
            "show chassis fpc pic-status": "<rpc-reply><cmd>show chassis fpc pic-status</cmd></rpc-reply>\n",
        }
    )
    assert not device.ssh.is_connected()


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("rewrite", "NEW"),
        ("skip", "OLD"),
        ("append", "OLD\nNEW"),
    ],
)
async def test_collect_existing_file(
    device: Device, replies: FakeConnect, tmp_path: Path, mode: Any, expected: str
) -> None:
    plan = {Path("system/information.md"): ["show system information"]}
    path = tmp_path / "system/information.md"
    path.parent.mkdir()
    path.write_text("OLD\n")
    await collect(device, plan, tmp_path, mode)
    new = render({"show system information": "<rpc-reply><cmd>show system information</cmd></rpc-reply>\n"})
    assert path.read_text() == expected.replace("OLD", "OLD\n").replace("NEW", new)
    if mode == "skip":
        assert replies.conns["10.0.0.1"].commands == []


async def test_collect_failed_command(device: Device, replies: FakeConnect, tmp_path: Path) -> None:
    replies.outputs["show chassis fpc pic-status | display xml"] = FakeReply(
        stdout=b"show chassis fpc pic-status\nerror: syntax error\n"
    )
    plan = {Path("chassis/fpc.md"): ["show chassis fpc", "show chassis fpc pic-status"]}
    assert await collect(device, plan, tmp_path, "rewrite") == 1
    assert (tmp_path / "chassis/fpc.md").read_text() == render(
        {"show chassis fpc": "<rpc-reply><cmd>show chassis fpc</cmd></rpc-reply>\n"}
    )


async def test_collect_all_commands_failed_writes_no_file(
    device: Device, fake_connect: FakeConnect, tmp_path: Path
) -> None:
    fake_connect.outputs["show x | display xml"] = FakeReply(stdout=b"show x\nerror: syntax error\n")
    assert await collect(device, {Path("x.md"): ["show x"]}, tmp_path, "rewrite") == 1
    assert not (tmp_path / "x.md").exists()


def test_main(replies: FakeConnect, config: dict[str, Any], tmp_path: Path) -> None:
    commands = tmp_path / "commands.yaml"
    commands.write_text(CONFIG)
    out = tmp_path / "out"
    args = ["--i", str(commands), "-o", str(out), "--ip", "10.0.0.9", "--user", "admin", "--pass", "secret"]
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 0, result.output
    assert (out / "chassis/fpc.md").exists()
    assert replies.calls[0] == {"host": "10.0.0.9", "username": "admin", "password": "secret"}
    assert "ok   show chassis fpc pic-status" in result.output


def test_main_without_user_and_pass(replies: FakeConnect, tmp_path: Path) -> None:
    commands = tmp_path / "commands.yaml"
    commands.write_text("sections:\n  - name: system\n    commands:\n      - name: information\n")
    result = CliRunner().invoke(main, ["-i", str(commands), "-o", str(tmp_path / "out"), "--ip", "10.0.0.9"])
    assert result.exit_code == 0, result.output
    assert replies.calls[0] == {"host": "10.0.0.9", "username": None, "password": None}


def test_main_failed_command_exit_code(fake_connect: FakeConnect, tmp_path: Path) -> None:
    fake_connect.outputs["show x | display xml"] = FakeReply(stdout=b"show x\nerror: syntax error\n")
    commands = tmp_path / "commands.yaml"
    commands.write_text("commands:\n  - name: x\n")
    result = CliRunner().invoke(main, ["-i", str(commands), "-o", str(tmp_path / "out"), "--ip", "10.0.0.9"])
    assert result.exit_code == 1
    assert "1 command(s) failed" in result.output


def test_main_connection_error(fake_connect: FakeConnect, tmp_path: Path) -> None:
    fake_connect.exc = ConnectionRefusedError("refused")
    commands = tmp_path / "commands.yaml"
    commands.write_text("commands:\n  - name: x\n")
    result = CliRunner().invoke(main, ["-i", str(commands), "-o", str(tmp_path / "out"), "--ip", "10.0.0.9"])
    assert result.exit_code == 1
    assert "ConnectionRefusedError: refused" in result.output


def test_main_asks_for_password(replies: FakeConnect, tmp_path: Path) -> None:
    commands = tmp_path / "commands.yaml"
    commands.write_text("sections:\n  - name: system\n    commands:\n      - name: information\n")
    args = ["-i", str(commands), "-o", str(tmp_path / "out"), "--ip", "10.0.0.9", "--user", "admin", "--pass"]
    result = CliRunner().invoke(main, args, input="typed-secret\n")
    assert result.exit_code == 0, result.output
    assert "Password: " in result.output
    assert "typed-secret" not in result.output  # hidden input
    assert replies.calls[0] == {"host": "10.0.0.9", "username": "admin", "password": "typed-secret"}


def test_main_pass_before_other_option_asks_for_password(replies: FakeConnect, tmp_path: Path) -> None:
    commands = tmp_path / "commands.yaml"
    commands.write_text("sections:\n  - name: system\n    commands:\n      - name: information\n")
    args = ["--pass", "-i", str(commands), "-o", str(tmp_path / "out"), "--ip", "10.0.0.9"]
    result = CliRunner().invoke(main, args, input="typed-secret\n")
    assert result.exit_code == 0, result.output
    assert replies.calls[0]["password"] == "typed-secret"
