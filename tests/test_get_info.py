import pytest
from click.testing import CliRunner
from fakes import FakeConnect, FakeReply
from get_info import main, parse_value
from test_jnpr_get import ALARMS, SYSTEM_INFORMATION

INFO_CMD = "show system information | display xml"
ALARMS_CMD = "show system alarms | display xml"


@pytest.fixture
def replies(fake_connect: FakeConnect) -> FakeConnect:
    fake_connect.outputs[INFO_CMD] = FakeReply(stdout=SYSTEM_INFORMATION)
    fake_connect.outputs[ALARMS_CMD] = FakeReply(stdout=ALARMS)
    fake_connect.outputs["show system alarms detail | display xml"] = FakeReply(stdout=ALARMS)
    return fake_connect


def test_system_info(replies: FakeConnect) -> None:
    result = CliRunner().invoke(main, ["--ip", "10.0.0.9", "--user", "admin", "--pass", "secret", "system.info"])
    assert result.exit_code == 0, result.output
    assert "Info(" in result.output
    assert "hostname='r1'" in result.output
    assert "hw_model='mx960'" in result.output
    assert replies.calls[0] == {"host": "10.0.0.9", "username": "admin", "password": "secret"}
    assert replies.conns["10.0.0.9"].closed  # disconnected after


def test_system_alarms(replies: FakeConnect) -> None:
    result = CliRunner().invoke(main, ["--ip", "10.0.0.9", "system.alarms"])
    assert result.exit_code == 0, result.output
    assert "Alarms(" in result.output
    assert "alarm_short_description='no-rescue'" in result.output


def test_keyword_arg(fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show chassis fpc pic-status | display xml"] = FakeReply(
        stdout=b"<rpc-reply><fpc-information/></rpc-reply>"
    )
    result = CliRunner().invoke(main, ["--ip", "10.0.0.9", "chassis.fpc", "pic_status=true"])
    assert result.exit_code == 0, result.output
    assert fake_connect.conns["10.0.0.9"].commands == ["show chassis fpc pic-status | display xml"]


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["chassis.fpc", "pic_status=yes"], "fpc(): pic_status='yes': expected bool"),
        (["chassis.fpc", "nope=true"], "unexpected keyword argument 'nope'"),
        (["interfaces.terse", "ge*", "lo0"], "too many positional arguments"),
    ],
)
def test_invalid_args(fake_connect: FakeConnect, args: list[str], message: str) -> None:
    result = CliRunner().invoke(main, ["--ip", "10.0.0.9", *args])
    assert result.exit_code == 2
    assert message in result.output
    assert fake_connect.calls == []


def test_args_for_action_without_args(replies: FakeConnect) -> None:
    result = CliRunner().invoke(main, ["--ip", "10.0.0.9", "system.info", "detail"])
    assert result.exit_code == 2
    assert "too many positional arguments" in result.output
    assert replies.calls == []


def test_ask_password(replies: FakeConnect) -> None:
    result = CliRunner().invoke(main, ["system.info", "--ip", "10.0.0.9", "--pass"], input="typed\n")
    assert result.exit_code == 0, result.output
    assert replies.calls[0]["password"] == "typed"


@pytest.mark.parametrize(
    ("info", "message"),
    [
        ("info", "expected <module>.<action>"),
        ("nope.info", "unknown module: nope"),
        ("system.nope", "unknown action: system.nope"),
        ("system.Info", "unknown action: system.Info"),  # a class, not an action
        ("system._private", "unknown action: system._private"),
        ("system.fetch", "unknown action: system.fetch"),  # imported helper
        ("system.dataclass", "unknown action: system.dataclass"),
    ],
)
def test_unknown_info(replies: FakeConnect, info: str, message: str) -> None:
    result = CliRunner().invoke(main, ["--ip", "10.0.0.9", info])
    assert result.exit_code == 2
    assert message in result.output
    assert replies.calls == []


def test_device_error(fake_connect: FakeConnect) -> None:
    fake_connect.outputs[INFO_CMD] = FakeReply(stdout=b"<rpc-reply><cli/></rpc-reply>")
    result = CliRunner().invoke(main, ["--ip", "10.0.0.9", "system.info"])
    assert result.exit_code == 1
    assert "show system information | display xml: unexpected reply" in result.output


def test_connection_error(fake_connect: FakeConnect) -> None:
    fake_connect.exc = ConnectionRefusedError("refused")
    result = CliRunner().invoke(main, ["--ip", "10.0.0.9", "system.info"])
    assert result.exit_code == 1
    assert "ConnectionRefusedError: refused" in result.output


def test_args_passed_as_name(fake_connect: FakeConnect) -> None:
    fake_connect.outputs["show interfaces terse ge* | display xml"] = FakeReply(
        stdout=b"<rpc-reply><interface-information/></rpc-reply>"
    )
    result = CliRunner().invoke(main, ["--ip", "10.0.0.9", "interfaces.terse", "ge*"])
    assert result.exit_code == 0, result.output
    assert fake_connect.conns["10.0.0.9"].commands == ["show interfaces terse ge* | display xml"]


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("true", True),
        ("False", False),
        ("none", None),
        ("10", 10),
        ("1.5", 1.5),
        ("ge*", "ge*"),
        ("pic-status", "pic-status"),
    ],
)
def test_parse_value(text: str, value: object) -> None:
    assert parse_value(text) == value
    assert type(parse_value(text)) is type(value)
