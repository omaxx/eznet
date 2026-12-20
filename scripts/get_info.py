"""Get info from a Junos device with a `jnpr.get` action and print it.

Usage:
    get_info.py --ip <host> [--user <name>] [--pass [<password>]] <module.action> [<args>...]

Examples:
    get_info.py --ip r1 --user admin system.info
    get_info.py --ip r1 --user admin system.alarms
    get_info.py --ip r1 --user admin interfaces.terse "ge*"
    get_info.py --ip r1 --user admin chassis.fpc pic_status=true
    get_info.py system.info --ip r1 --user admin --pass      # asks for the password

`--pass` without a value takes the next word as its value, so put it last (or before another option).
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
from collections.abc import Callable
from typing import Any, cast

import click
from rich.console import Console

from eznet.device import Device
from eznet.device.action import Action
from eznet.device.drivers import ssh
from eznet.device.jnpr import CommandError

GET_PACKAGE = "eznet.device.jnpr.get"


def find_action(name: str) -> Callable[..., Action[Any]]:
    """`system.info` -> `eznet.device.jnpr.get.system.info`."""
    module_name, _, action_name = name.rpartition(".")
    if not module_name or not action_name:
        raise click.BadParameter(f"expected <module>.<action>, e.g. system.info: {name!r}", param_hint="INFO")
    try:
        module = importlib.import_module(f"{GET_PACKAGE}.{module_name}")
    except ModuleNotFoundError:
        raise click.BadParameter(f"unknown module: {module_name}", param_hint="INFO") from None
    target = getattr(module, action_name, None)
    # only `@action` functions defined in the module itself (not imported helpers like `fetch`, or classes)
    is_action = (
        inspect.isfunction(target)
        and hasattr(target, "__wrapped__")
        and target.__module__ == module.__name__
        and not action_name.startswith("_")
    )
    if not is_action:
        raise click.BadParameter(f"unknown action: {name}", param_hint="INFO")
    return cast("Callable[..., Action[Any]]", target)


def parse_value(text: str) -> str | int | float | bool | None:
    """Command line text -> value: `true` / `false` -> bool, `none` -> None, numbers -> int / float, else str."""
    match text.lower():
        case "true":
            return True
        case "false":
            return False
        case "none":
            return None
    for convert in (int, float):
        try:
            return convert(text)
        except ValueError:
            pass
    return text


def make_action(target: Callable[..., Action[Any]], args: tuple[str, ...]) -> Action[Any]:
    """ARGS: `value` -> positional argument, `name=value` -> keyword argument (values converted by `parse_value`)."""
    positional = [parse_value(arg) for arg in args if "=" not in arg]
    keywords = {name: parse_value(value) for name, _, value in (arg.partition("=") for arg in args if "=" in arg)}
    try:
        return target(*positional, **keywords)
    except (TypeError, ValueError) as exc:
        raise click.BadParameter(str(exc), param_hint="ARGS") from exc


async def get(device: Device, action: Action[Any]) -> Any:
    await device.do(ssh.connect())
    try:
        return await device.do(action)
    finally:
        await device.do(ssh.disconnect())


@click.command(help="Get info from a Junos device with a jnpr.get action (e.g. system.info) and print it.")
@click.option("--ip", required=True, help="Host name or IP address of the device.")
@click.option("--user", "user_name", help="User name (default: local user).")
@click.option(
    "--pass",
    "user_pass",
    prompt="Password",
    prompt_required=False,
    hide_input=True,
    default=None,
    help="Password; `--pass` without a value asks for it (default: SSH keys / agent).",
)
@click.argument("info")
@click.argument("args", nargs=-1)
def main(ip: str, user_name: str | None, user_pass: str | None, info: str, args: tuple[str, ...]) -> None:
    action = make_action(find_action(info), args)
    device = Device(ip, ip=ip, user_name=user_name, user_pass=user_pass)
    try:
        result = asyncio.run(get(device, action))
    except (ConnectionError, PermissionError, CommandError, RuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc
    Console().print(result)


if __name__ == "__main__":
    main()
