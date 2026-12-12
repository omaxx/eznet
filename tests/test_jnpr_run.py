import logging
from typing import Literal

import pytest
from fakes import FakeConnect, FakeReply

from eznet.device import Device
from eznet.device.jnpr import (
    CommandError,
    cli_cmd,
    host_cmd,
    json_cmd,
    lxml_cmd,
    pfe_cmd,
    re_cmd,
    shell_cmd,
    xml_cmd,
)

LOGGER = "eznet.device.jnpr.run"
SYNTAX_ERROR = b"                 ^\nerror: syntax error, expecting <command>: versio\n"


async def test_cli_cmd_returns_stdout(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show version"] = FakeReply(stdout=b"Hostname: r1\nModel: mx960\n")
    await device.ssh.connect()
    assert await device.run(cli_cmd("show version")) == "Hostname: r1\nModel: mx960\n"


async def test_cli_cmd_error(device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture) -> None:
    fake_connect.outputs["show versio"] = FakeReply(stdout=SYNTAX_ERROR)
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger=LOGGER)
    with pytest.raises(CommandError) as exc_info:
        await device.run(cli_cmd("show versio"))
    assert str(exc_info.value) == "syntax error, expecting <command>: versio"
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.WARNING, "r1: cli_cmd `show versio`: ERROR: syntax error, expecting <command>: versio"),
    ]


async def test_cli_cmd_error_with_crlf(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show versio"] = FakeReply(stdout=SYNTAX_ERROR.replace(b"\n", b"\r\n"))
    await device.ssh.connect()
    with pytest.raises(CommandError) as exc_info:
        await device.run(cli_cmd("show versio"))
    assert str(exc_info.value) == "syntax error, expecting <command>: versio"


@pytest.mark.parametrize(
    "stdout",
    [
        b"",
        b"error: only one line\n",
        b"first line\nerror\n",  # no `: ` after error
        b"first line\nsecond line: error: x\n",
        b"first line\nsecond line\nerror: third line\n",  # only 2nd line is checked
    ],
)
async def test_cli_cmd_no_error(device: Device, fake_connect: FakeConnect, stdout: bytes) -> None:
    fake_connect.outputs["cmd"] = FakeReply(stdout=stdout)
    await device.ssh.connect()
    assert await device.run(cli_cmd("cmd")) == stdout.decode()


async def test_cli_cmd_connection_errors_are_not_command_errors(device: Device, fake_connect: FakeConnect) -> None:
    with pytest.raises(RuntimeError, match="not connected"):
        await device.run(cli_cmd("show version"))


async def test_cli_cmd_timeout(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["hang"] = FakeReply(hang=True)
    await device.ssh.connect()
    with pytest.raises(RuntimeError, match="TimeoutError"):
        await device.run(cli_cmd("hang", timeout=0.01))


def test_command_error_is_not_runtime_error() -> None:
    assert not issubclass(CommandError, RuntimeError)


@pytest.fixture
def root_device() -> Device:
    return Device("r1", ip="10.0.0.1", user_name="admin", user_pass="secret", root_pass="root-secret")


async def test_shell_cmd(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs['start shell command "ls /var/tmp"'] = FakeReply(stdout=b"junos.tgz\n")
    await device.ssh.connect()
    assert await device.run(shell_cmd("ls /var/tmp")) == "junos.tgz\n"


async def test_shell_cmd_as_root(root_device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs['start shell user root command "id"'] = FakeReply(stdout=b"Password:uid=0(root)\n")
    await root_device.ssh.connect()
    assert await root_device.run(shell_cmd("id", as_root=True)) == "uid=0(root)\n"
    # root password is not sent yet (stdin is commented out in old code)
    assert fake_connect.conns["10.0.0.1"].channels[0].stdin == b""


async def test_shell_cmd_as_root_without_password_prompt(root_device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs['start shell user root command "id"'] = FakeReply(stdout=b"uid=0(root)\n")
    await root_device.ssh.connect()
    assert await root_device.run(shell_cmd("id", as_root=True)) == "uid=0(root)\n"


@pytest.mark.parametrize("re", ["re0", "re1"])
async def test_shell_cmd_as_root_on_re(
    root_device: Device, fake_connect: FakeConnect, re: Literal["re0", "re1"]
) -> None:
    fake_connect.outputs[f"start shell user root command \"rsh -Ji {re} 'id'\""] = FakeReply(stdout=b"Password:uid=0\n")
    await root_device.ssh.connect()
    assert await root_device.run(shell_cmd("id", as_root=True, re=re)) == "uid=0\n"


async def test_shell_cmd_as_root_without_root_pass(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect()
    with pytest.raises(ValueError, match="r1: shell_cmd: root_pass is not set"):
        await device.run(shell_cmd("id", as_root=True))
    assert fake_connect.conns["10.0.0.1"].commands == []


async def test_shell_cmd_stderr_is_error(
    device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture
) -> None:
    fake_connect.outputs['start shell command "ls /nope"'] = FakeReply(
        stderr=b"ls: /nope: No such file or directory\n", exit_code=1
    )
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger=LOGGER)
    with pytest.raises(CommandError) as exc_info:
        await device.run(shell_cmd("ls /nope"))
    assert str(exc_info.value) == "ls: /nope: No such file or directory"
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.WARNING, "r1: shell_cmd `ls /nope`: ERROR: ls: /nope: No such file or directory"),
    ]


async def test_shell_cmd_whitespace_stderr_is_not_error(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs['start shell command "true"'] = FakeReply(stdout=b"ok\n", stderr=b" \n")
    await device.ssh.connect()
    assert await device.run(shell_cmd("true")) == "ok\n"


async def test_shell_cmd_cli_error(device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture) -> None:
    fake_connect.outputs['start shell command "ls"'] = FakeReply(stdout=SYNTAX_ERROR)
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger=LOGGER)
    with pytest.raises(CommandError, match="syntax error"):
        await device.run(shell_cmd("ls"))
    assert caplog.records[0].getMessage().startswith("r1: shell_cmd `ls`: ERROR: syntax error")


PFE_OUTPUT = b"SENT: Ukern command: show jnh 0 pool usage\nGOT:\nGOT: Pool usage: 10%\nLOCAL: End of file\n"


async def test_pfe_cmd(device: Device, fake_connect: FakeConnect) -> None:
    cmd = 'request pfe execute target fpc0 command "show jnh 0 pool usage" timeout 0'
    fake_connect.outputs[cmd] = FakeReply(stdout=PFE_OUTPUT)
    await device.ssh.connect()
    assert await device.run(pfe_cmd("show jnh 0 pool usage")) == "GOT: Pool usage: 10%\nLOCAL: End of file\n"


async def test_pfe_cmd_on_fpc(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect()
    fake_connect.outputs['request pfe execute target fpc3 command "show nvram" timeout 0'] = FakeReply(
        stdout=b"SENT: Ukern command: show nvram\nGOT:\nGOT: ok\n"
    )
    assert await device.run(pfe_cmd("show nvram", fpc=3)) == "GOT: ok\n"


async def test_pfe_cmd_error(device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture) -> None:
    fake_connect.outputs['request pfe execute target fpc0 command "show foo" timeout 0'] = FakeReply(
        stdout=b"SENT: Ukern command: show foo\r\nGOT: error: unknown command\r\nLOCAL: End of file\r\n"
    )
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger=LOGGER)
    with pytest.raises(CommandError) as exc_info:
        await device.run(pfe_cmd("show foo"))
    assert str(exc_info.value) == "GOT: error: unknown command"
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.WARNING, "r1: pfe_cmd `show foo`: ERROR: GOT: error: unknown command"),
    ]


async def test_pfe_cmd_cli_error(device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture) -> None:
    fake_connect.outputs['request pfe execute target fpc9 command "show nvram" timeout 0'] = FakeReply(
        stdout=b"request pfe execute target fpc9\nerror: fpc9 is not online\n"
    )
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger=LOGGER)
    with pytest.raises(CommandError, match="fpc9 is not online"):
        await device.run(pfe_cmd("show nvram", fpc=9))
    assert caplog.records[0].getMessage() == "r1: pfe_cmd `show nvram`: ERROR: fpc9 is not online"


@pytest.mark.parametrize("stdout", [b"", b"one line", b"SENT: Ukern command: x\nGOT:"])
async def test_pfe_cmd_unexpected_output(device: Device, fake_connect: FakeConnect, stdout: bytes) -> None:
    fake_connect.outputs['request pfe execute target fpc0 command "x" timeout 0'] = FakeReply(stdout=stdout)
    await device.ssh.connect()
    with pytest.raises(CommandError, match="unexpected output"):
        await device.run(pfe_cmd("x"))


RE = Literal["re0", "re1", "local", "other", "master", "backup", "both"]


@pytest.mark.parametrize(
    ("re", "target"),
    [
        ("re0", "re0"),
        ("re1", "re1"),
        ("local", "routing-engine local"),
        ("other", "routing-engine other"),
        ("master", "routing-engine master"),
        ("backup", "routing-engine backup"),
        ("both", "routing-engine both"),
    ],
)
async def test_re_cmd(device: Device, fake_connect: FakeConnect, re: RE, target: str) -> None:
    fake_connect.outputs[f'request routing-engine execute {target} command "uptime"'] = FakeReply(stdout=b"up 3 days\n")
    await device.ssh.connect()
    assert await device.run(re_cmd("uptime", re)) == "up 3 days\n"


async def test_re_cmd_cli(device: Device, fake_connect: FakeConnect) -> None:
    cmd = "request routing-engine execute re1 command \"cli -c 'show version'\""
    fake_connect.outputs[cmd] = FakeReply(stdout=b"Junos: 23.4R1\n")
    await device.ssh.connect()
    assert await device.run(re_cmd("show version", "re1", cli=True)) == "Junos: 23.4R1\n"


async def test_re_cmd_error_logs_original_cmd(
    device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture
) -> None:
    cmd = "request routing-engine execute re1 command \"cli -c 'show versio'\""
    fake_connect.outputs[cmd] = FakeReply(stdout=SYNTAX_ERROR)
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger=LOGGER)
    with pytest.raises(CommandError, match="syntax error"):
        await device.run(re_cmd("show versio", "re1", cli=True))
    assert caplog.records[0].getMessage().startswith("r1: re_cmd `show versio`: ERROR: syntax error")


async def test_re_cmd_invalid_re(device: Device, fake_connect: FakeConnect) -> None:
    await device.ssh.connect()
    with pytest.raises(ValueError, match="r1: re_cmd: invalid re 're2'"):
        await device.run(re_cmd("uptime", "re2"))  # type: ignore[arg-type]
    assert fake_connect.conns["10.0.0.1"].commands == []


async def test_host_cmd(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs['request app-engine host-cmd "uname -a"'] = FakeReply(stdout=b"Linux host 4.8.28\n")
    await device.ssh.connect()
    assert await device.run(host_cmd("uname -a")) == "Linux host 4.8.28\n"


async def test_host_cmd_error(device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture) -> None:
    fake_connect.outputs['request app-engine host-cmd "uname"'] = FakeReply(stdout=SYNTAX_ERROR)
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger=LOGGER)
    with pytest.raises(CommandError, match="syntax error"):
        await device.run(host_cmd("uname"))
    assert caplog.records[0].getMessage().startswith("r1: host_cmd `uname`: ERROR: syntax error")


XML_OUTPUT = b"""<rpc-reply xmlns:junos="http://xml.juniper.net/junos/23.4R1/junos">
    <software-information>
        <host-name>r1</host-name>
        <product-model>mx960</product-model>
        <junos-version>23.4R1</junos-version>
    </software-information>
    <cli>
        <banner></banner>
    </cli>
</rpc-reply>
"""

XML_WITH_NAMESPACES = b"""<rpc-reply xmlns:junos="http://xml.juniper.net/junos/23.4R1/junos">
    <interface-information xmlns="http://xml.juniper.net/junos/23.4R1/junos-interface" junos:style="terse">
        <physical-interface>
            <name>ge-0/0/0</name>
            <oper-status>up</oper-status>
        </physical-interface>
    </interface-information>
</rpc-reply>
"""


async def test_xml_cmd(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show version | display xml"] = FakeReply(stdout=XML_OUTPUT)
    await device.ssh.connect()
    xml = await device.run(xml_cmd("show version"))
    assert xml.tag == "rpc-reply"
    assert xml.findtext("software-information/host-name") == "r1"
    assert xml.findtext("software-information/junos-version") == "23.4R1"


async def test_xml_cmd_strips_namespaces(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show interfaces terse | display xml"] = FakeReply(stdout=XML_WITH_NAMESPACES)
    await device.ssh.connect()
    xml = await device.run(xml_cmd("show interfaces terse"))
    info = xml.find("interface-information")
    assert info is not None
    assert info.get("style") == "terse"  # `junos:style` -> `style`
    assert info.findtext("physical-interface/name") == "ge-0/0/0"  # tags without `{namespace}` prefix


async def test_xml_cmd_cli_error(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show versio | display xml"] = FakeReply(stdout=SYNTAX_ERROR)
    await device.ssh.connect()
    with pytest.raises(CommandError, match="syntax error"):
        await device.run(xml_cmd("show versio"))


async def test_xml_cmd_parse_error(device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture) -> None:
    fake_connect.outputs["show version | display xml"] = FakeReply(stdout=b"<rpc-reply><unclosed></rpc-reply>")
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger=LOGGER)
    with pytest.raises(CommandError, match="xml parse error: mismatched tag") as exc_info:
        await device.run(xml_cmd("show version"))
    assert exc_info.value.__cause__ is not None
    assert caplog.records[0].levelno == logging.WARNING
    assert (
        caplog.records[0].getMessage().startswith("r1: xml_cmd `show version`: ERROR: xml parse error: mismatched tag")
    )


async def test_xml_cmd_replaces_junos_prefix_in_text(device: Device, fake_connect: FakeConnect) -> None:
    """Documents old-code behaviour: `junos:` is removed from text too (see PLAN.md)."""
    stdout = b"<rpc-reply><description>uplink junos: core</description></rpc-reply>"
    fake_connect.outputs["show x | display xml"] = FakeReply(stdout=stdout)
    await device.ssh.connect()
    assert (await device.run(xml_cmd("show x"))).findtext("description") == "uplink  core"


async def test_lxml_cmd(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show version | display xml"] = FakeReply(stdout=XML_OUTPUT)
    await device.ssh.connect()
    xml = await device.run(lxml_cmd("show version"))
    assert xml.tag == "rpc-reply"
    assert xml.findtext("software-information/host-name") == "r1"
    assert xml.xpath("string(//junos-version)") == "23.4R1"


async def test_lxml_cmd_strips_namespaces(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show interfaces terse | display xml"] = FakeReply(stdout=XML_WITH_NAMESPACES)
    await device.ssh.connect()
    xml = await device.run(lxml_cmd("show interfaces terse"))
    info = xml.find("interface-information")
    assert info is not None
    assert info.get("style") == "terse"
    assert info.findtext("physical-interface/name") == "ge-0/0/0"


async def test_lxml_cmd_with_xml_declaration(device: Device, fake_connect: FakeConnect) -> None:
    stdout = b'<?xml version="1.0" encoding="UTF-8"?>\n<rpc-reply><name>r1</name></rpc-reply>\n'
    fake_connect.outputs["show x | display xml"] = FakeReply(stdout=stdout)
    await device.ssh.connect()
    assert (await device.run(lxml_cmd("show x"))).findtext("name") == "r1"


async def test_lxml_cmd_does_not_resolve_entities(device: Device, fake_connect: FakeConnect) -> None:
    stdout = b'<!DOCTYPE r [<!ENTITY e "expanded">]><rpc-reply><name>&e;</name></rpc-reply>'
    fake_connect.outputs["show x | display xml"] = FakeReply(stdout=stdout)
    await device.ssh.connect()
    name = (await device.run(lxml_cmd("show x"))).find("name")
    assert name is not None
    assert name.text != "expanded"


async def test_lxml_cmd_cli_error(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show versio | display xml"] = FakeReply(stdout=SYNTAX_ERROR)
    await device.ssh.connect()
    with pytest.raises(CommandError, match="syntax error"):
        await device.run(lxml_cmd("show versio"))


async def test_lxml_cmd_parse_error(
    device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture
) -> None:
    fake_connect.outputs["show version | display xml"] = FakeReply(stdout=b"<rpc-reply><unclosed></rpc-reply>")
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger=LOGGER)
    with pytest.raises(CommandError, match="xml parse error") as exc_info:
        await device.run(lxml_cmd("show version"))
    assert exc_info.value.__cause__ is not None
    assert caplog.records[0].levelno == logging.WARNING
    assert caplog.records[0].getMessage().startswith("r1: lxml_cmd `show version`: ERROR: xml parse error")


JSON_OUTPUT = b"""
{
    "software-information" : [
    {
        "host-name" : [{"data" : "r1"}],
        "junos-version" : [{"data" : "23.4R1"}]
    }
    ]
}
"""


async def test_json_cmd(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show version | display json"] = FakeReply(stdout=JSON_OUTPUT)
    await device.ssh.connect()
    data = await device.run(json_cmd("show version"))
    assert data["software-information"][0]["host-name"][0]["data"] == "r1"


async def test_json_cmd_cli_error(device: Device, fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show versio | display json"] = FakeReply(stdout=SYNTAX_ERROR)
    await device.ssh.connect()
    with pytest.raises(CommandError, match="syntax error"):
        await device.run(json_cmd("show versio"))


async def test_json_cmd_parse_error(
    device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture
) -> None:
    fake_connect.outputs["show version | display json"] = FakeReply(stdout=b'{"software-information": [')
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger=LOGGER)
    with pytest.raises(CommandError, match="json parse error") as exc_info:
        await device.run(json_cmd("show version"))
    assert exc_info.value.__cause__ is not None
    assert caplog.records[0].levelno == logging.WARNING
    assert caplog.records[0].getMessage().startswith("r1: json_cmd `show version`: ERROR: json parse error")


@pytest.mark.parametrize(("stdout", "type_name"), [(b"[1, 2]", "list"), (b'"text"', "str"), (b"42", "int")])
async def test_json_cmd_not_object(
    device: Device, fake_connect: FakeConnect, caplog: pytest.LogCaptureFixture, stdout: bytes, type_name: str
) -> None:
    fake_connect.outputs["show x | display json"] = FakeReply(stdout=stdout)
    await device.ssh.connect()
    caplog.set_level(logging.INFO, logger=LOGGER)
    with pytest.raises(CommandError, match=f"unexpected json type: {type_name}"):
        await device.run(json_cmd("show x"))
    assert caplog.records[0].getMessage() == f"r1: json_cmd `show x`: ERROR: unexpected json type: {type_name}"
