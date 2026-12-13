"""Collect `| display xml` outputs of Junos `show` commands into markdown files.

Usage:
    get_outputs.py -i outputs/commands.yaml -o outputs/ --ip <host> [--user <name>] [--pass [<password>]]
                   [--skip | --rewrite | --append]

Commands file:
    commands:              # files in the output folder: <name>.md
      - name: interfaces   # `show interfaces`, then `show interfaces <arg>` for each arg
        args: ["terse", "brief"]
    sections:              # subfolders: <section>/<name>.md
      - name: chassis
        commands:
          - name: fpc      # `show chassis fpc`, `show chassis fpc pic-status`
            args: ["pic-status"]
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Literal

import click
import yaml

from eznet.device import Device
from eznet.device.drivers import ssh
from eznet.device.jnpr import CommandError, cli_cmd

type Mode = Literal["skip", "rewrite", "append"]


def build_plan(config: dict[str, Any]) -> dict[Path, list[str]]:
    """Map output file (relative to output folder) -> `show` commands, from the commands file."""
    plan: dict[Path, list[str]] = {}

    def add(folder: Path, prefix: str, commands: list[dict[str, Any]]) -> None:
        for entry in commands:
            name = str(entry["name"])
            base = f"{prefix} {name}"
            plan[folder / f"{name}.md"] = [base] + [f"{base} {arg}" for arg in entry.get("args") or []]

    add(Path(), "show", config.get("commands") or [])
    for section in config.get("sections") or []:
        add(Path(section["name"]), f"show {section['name']}", section.get("commands") or [])
    return plan


def render(outputs: dict[str, str]) -> str:
    """Markdown with one `## <command> | display xml` section per command."""
    return "\n".join(f"## {cmd} | display xml\n```xml\n{output}```\n" for cmd, output in outputs.items())


async def collect(device: Device, plan: dict[Path, list[str]], output_dir: Path, mode: Mode) -> int:
    """Run commands and write files; return number of failed commands."""
    failed = 0
    await device.do(ssh.connect())
    try:
        for rel_path, commands in plan.items():
            path = output_dir / rel_path
            if mode == "skip" and path.exists():
                click.echo(f"skip {rel_path}: file exists")
                continue
            outputs: dict[str, str] = {}
            for cmd in commands:
                try:
                    outputs[cmd] = await device.do(cli_cmd(f"{cmd} | display xml"))
                except (CommandError, RuntimeError) as exc:
                    click.echo(f"FAIL {cmd}: {exc}", err=True)
                    failed += 1
                else:
                    click.echo(f"ok   {cmd}: {len(outputs[cmd]):,} bytes")
            if not outputs:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            if mode == "append" and path.exists() and path.stat().st_size > 0:
                with path.open("a") as file:
                    file.write("\n" + render(outputs))
            else:
                path.write_text(render(outputs))
    finally:
        await device.do(ssh.disconnect())
    return failed


@click.command(help="Collect `| display xml` outputs of Junos show commands into markdown files.")
@click.option("-i", "--i", "--input", "input_file", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("-o", "--output", "output_dir", required=True, type=click.Path(file_okay=False))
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
@click.option("--skip", "mode", flag_value="skip", help="Keep existing files, don't run their commands.")
@click.option("--rewrite", "mode", flag_value="rewrite", default=True, help="Overwrite existing files (default).")
@click.option("--append", "mode", flag_value="append", help="Append to existing files.")
def main(input_file: str, output_dir: str, ip: str, user_name: str | None, user_pass: str | None, mode: Mode) -> None:
    config = yaml.safe_load(Path(input_file).read_text()) or {}
    plan = build_plan(config)
    device = Device(ip, ip=ip, user_name=user_name, user_pass=user_pass)
    try:
        failed = asyncio.run(collect(device, plan, Path(output_dir), mode))
    except (ConnectionError, PermissionError) as exc:
        raise click.ClickException(str(exc)) from exc
    if failed:
        click.echo(f"{failed} command(s) failed", err=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
