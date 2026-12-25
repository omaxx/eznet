# Add junos commands to device.jnpr.run

Module: `src/eznet/device/jnpr/run.py`. Exported from `eznet.device.jnpr`: `CommandError`, `cli_cmd`, `shell_cmd`, `pfe_cmd`, `re_cmd`, `host_cmd`, `xml_cmd`, `lxml_cmd`, `json_cmd`.

Tests: `tests/test_jnpr_run.py`, 56 tests. All Junos output samples in the tests are made up; checking them against real devices is tracked in `PLAN.md` → `## Junos`.

## `CommandError`

- **Added:** `class CommandError(Exception)`, for errors reported by the device itself.
  - It is deliberately a custom exception and not a subclass of `RuntimeError`, so device errors stay separate from local and connection errors. Those still raise built-ins: `RuntimeError` from `run`, `ConnectionError` / `PermissionError` from `connect`.

## `_check_output_for_errors(device, cmd, output, label="cli_cmd")`

Checks whether line 2 of stdout has the form `error: <message>`. If so, it logs a WARNING (`<device>: <label> `<cmd>`: ERROR: <message>`) and raises `CommandError(<message>)`.

**Bugs found in old code**
- `split("\n")` leaves a `\r` at the end of the message when the device sends `\r\n` line endings.
- `if device is not None and cmd is not None` is always true, since neither parameter can be `None` according to its type.
- `try/except IndexError` covers more than intended. It is there for output with fewer than 2 lines, but it also hides the case where line 2 is exactly `error` with no `: `.
- `device.logger` doesn't exist; `Device` has no logger.

**Changed**
- `splitlines()` instead of `split("\n")`.
- A length check and `partition(": ")` instead of `try/except IndexError`. The behaviour is the same: `error` without `: ` is still not an error.
- The always-true `None` check is removed.
- A module logger (`eznet.device.jnpr.run`) replaces `device.logger`.
- New `label` parameter, so each command function logs under its own name. Previously every error was logged as `cli_cmd`.

## `cli_cmd(device, cmd, timeout=None) -> str`

Runs `cmd`, checks for a CLI error, and returns stdout.

**Changed**
- `timeout: float | None = None` instead of `timeout: int = DEFAULT_CMD_TIMEOUT`. A default in the signature is fixed when the module is imported, so later changes to `settings.DEFAULT_CMD_TIMEOUT` were ignored. With `None`, `ssh.run` reads the current setting.
- The log label is `cli_cmd` instead of `run_cli`, to match the function name.

## `shell_cmd(device, cmd, timeout=None, as_root=False, re=None) -> str`

- As a normal user: `start shell command "<cmd>"`.
- As root: `start shell user root command "<cmd>"`, or with `re`, `start shell user root command "rsh -Ji <re> '<cmd>'"`.

**Bugs found in old code**
- `root_pass` is required but never sent: the `stdin=root_pass` lines are commented out.
- `stdout[9:]` always cuts 9 characters, assuming a `Password:` prompt. If the prompt is missing or worded differently, real output is lost.
- A missing `root_pass` raises `CommandError()`, with no message, although it's a local configuration problem, not a device error.
- `result.stderr is not None` is always true: `stderr` is always a `str`.
- The stderr warning was logged as `run_shell_cmd` and didn't include the command.

**Changed**
- `removeprefix("Password:")` instead of `stdout[9:]`.
- A missing `root_pass` raises `ValueError("<device>: shell_cmd: root_pass is not set")`, before anything is sent.
- The stderr check is simplified to `if stderr := result.stderr.strip()`. Whitespace-only stderr is not an error.
- The stderr warning: `<device>: shell_cmd `<cmd>`: ERROR: <stderr>`.
- `timeout=None`, and `label="shell_cmd"` for the CLI error check.

**Not changed (in `PLAN.md`)**
- The root password is still not sent; how `start shell user root` logs in needs checking on a real device.
- Quoting: a `cmd` containing `"`, or `'` with `re`, breaks the CLI command.
- Any non-empty stderr counts as an error, and the shell command's exit code is ignored.

## `pfe_cmd(device, cmd, fpc=0, timeout=None) -> str`

Runs `request pfe execute target fpc<fpc> command "<cmd>" timeout 0` and returns the output after the first two lines (the `SENT:` line and the status line).

**Bugs found in old code**
- `except ValueError: raise CommandError()`: output with fewer than 3 lines raises a `CommandError` with no message and no link to the cause.
- `"error" in error` is a case-sensitive substring check: `GOT: no errors` counts as an error, and `Error:` does not.
- `split("\n", 2)` leaves a `\r` at the end of the status line.
- The first line is assigned to `command`, which is never used.

**Changed**
- A length check: fewer than 3 lines logs a WARNING and raises `CommandError("unexpected output: '<stdout>'")`.
- `\r` is stripped from the status line.
- The unused first line is assigned to `_`.
- The log label is `pfe_cmd` instead of `run_pfe_cmd`, and includes the command.
- `timeout=None`, and `label="pfe_cmd"` for the CLI error check.

**Not changed (in `PLAN.md`)**
- The substring check for `error` is kept until real PFE output can be checked.
- Quoting of `cmd`.

## `re_cmd(device, cmd, re, cli=False, timeout=None) -> str`

Runs `request routing-engine execute <target> command "<cmd>"`.
- `<target>` is `re0`/`re1` as given, or `routing-engine <re>` for `local`, `other`, `master`, `backup` or `both`.
- With `cli=True`, `cmd` is wrapped as `cli -c '<cmd>'`.

**Bugs found in old code**
- An invalid `re` raises a bare `TypeError()`. The value has the right type (`str`) but isn't allowed, and the `Literal` type only helps callers that use a type checker.
- With `cli=True`, `cmd` is overwritten with the `cli -c '...'` wrapper, so log lines show the wrapper instead of the original command.

**Changed**
- An invalid `re` raises `ValueError("<device>: re_cmd: invalid re '<re>'")`, before anything is sent.
- The wrapped command is built in a separate variable; logs show the original `cmd`.
- `timeout=None`, and `label="re_cmd"`.
- The `cmd_re: str` annotation from the old code is kept. Without it, mypy narrows the variable to `Literal["re0", "re1"]` and rejects the `routing-engine ...` value.

**Not changed (in `PLAN.md`)**
- Quoting: `"cli -c '<cmd>'"` nests three levels deep.
- stderr is not checked, unlike in `shell_cmd`.
- The `request routing-engine execute` syntax and the output format with `both` need checking on a real device.

## `host_cmd(device, cmd, timeout=None) -> str`

Runs `request app-engine host-cmd "<cmd>"`, checks for a CLI error, and returns stdout.

**Bugs found in old code**
- The return type is `str | None`, but the function always returns a `str`.

**Changed**
- The return type is `str`.
- `timeout=None`, and `label="host_cmd"`.

## `xml_cmd(device, cmd, timeout=None) -> ElementTree.Element`

Runs `<cmd> | display xml`, checks for a CLI error, removes ` xmlns=` and `junos:` by text replacement, and parses with `xml.etree.ElementTree`.

**Bugs found in old code**
- The text replacement applies to the whole output, element text included: `<description>uplink junos: core</description>` becomes `uplink  core`.
- Errors the command itself reports are probably returned inside the XML (`<xnm:error>`, `<rpc-error>`), not as an `error:` line, so they come back as a normal result.
- `ParseError` is turned into `CommandError("xml parse error")` without the parse error's details and without `from exc`.
- The log label is `run_xml_cmd`, without the command.

**Changed**
- `CommandError(f"xml parse error: {exc}") from exc`; the details are included in the WARNING log line.
- The log label is `xml_cmd` and includes the command.
- `# noqa: S314` on `ElementTree.fromstring`, with a comment: the data is trusted device output, and Python's bundled expat protects against entity-expansion attacks.
- `timeout=None`, and `label="xml_cmd"`.

**Not changed (in `PLAN.md`)**
- The namespace text replacement is kept; a test pins down its effect on element text.
- Errors reported inside the XML.

## `lxml_cmd(device, cmd, timeout=None) -> etree._Element`

The same as `xml_cmd`, but parsed with lxml.

- **Added:** `lxml` 6.2.1 as a runtime dependency, and `lxml-stubs` as a dev dependency, because lxml has no type hints of its own and `mypy --strict` needs them.

**Bugs found in old code**
- It is the method version (`self.ssh.execute`, `self.check_output_for_errors`), named `run_lxml_cmd`.
- lxml's default parser expands entities defined inside the document.
- lxml rejects a `str` that starts with an `<?xml ... encoding=...?>` declaration.
- `XMLSyntaxError` is turned into `CommandError("xml parse error")` without details and without `from exc`.

**Changed**
- Ported as a function, `lxml_cmd(device, cmd, timeout=None)`, named to match `xml_cmd`.
- `etree.XMLParser(resolve_entities=False)`, plus `# noqa: S320` with a comment.
- The output is passed to lxml as bytes, so a leading XML declaration works.
- `CommandError(f"xml parse error: {exc}") from exc`, with a WARNING log line.
- The return type is `etree._Element`, lxml's element class (`etree.Element` is a factory function, not a type).

## `json_cmd(device, cmd, timeout=None) -> dict[str, Any]`

Runs `<cmd> | display json`, checks for a CLI error, and parses with `json.loads`.

**Bugs found in old code**
- `json.JSONDecodeError` from invalid output is not caught, so it reaches the caller as a raw error with no log line.
- Valid JSON that isn't an object is reported as "json parse error", which is misleading.
- The return type is `dict[Any, Any]`, although JSON keys are always strings.

**Changed**
- Invalid JSON logs a WARNING and raises `CommandError(f"json parse error: {exc}") from exc`.
- A value that isn't an object raises `CommandError("unexpected json type: <type>")`, e.g. `list`.
- The return type is `dict[str, Any]`.
- `timeout=None`, and `label="json_cmd"`.

**Not changed (in `PLAN.md`)**
- Errors reported inside the JSON.

# Add `Device.run` and `device.jnpr.files`

## `@command` decorator and `Device.run`

- **Added:** `src/eznet/device/command.py`.
  - `command` turns `async def f(device, *args, **kwargs) -> R` into `f(*args, **kwargs) -> Command[R]`. Calling the decorated function runs nothing; the returned command runs when passed to `Device.run`.
  - `type Command[R] = Callable[[Device], Awaitable[R]]`.
  - It uses `ParamSpec` and `Concatenate`, so arguments of decorated functions keep their exact types, e.g. `cli_cmd("show version", timeout=10)`.
  - It uses `functools.wraps`, so `__name__` and `__doc__` are kept.
  - A command object can be run on several devices.
- **Added:** `Device.run(cmd: Command[R]) -> R`. It replaces `Device.__call__()` from old code.
- **Changed:** all 8 functions in `device.jnpr.run` are decorated with `@command`. Calls change from `await cli_cmd(device, "show version")` to `await device.run(cli_cmd("show version"))`.

Tests: `tests/test_command.py` (4 tests), and all 40 calls in `tests/test_jnpr_run.py` converted to `device.run(...)`.

## `device.jnpr.files`

Module: `src/eznet/device/jnpr/files.py`. Exported from `eznet.device.jnpr`: `download`, `download_tar`. Both are decorated with `@command`.

Constants: `TMP_FOLDER = "/tmp"` (the default temp folder on the device; `# noqa: S108`, since it isn't a local temp folder) and `FILE_CMD_TIMEOUT = 300.0`.

### `download(remote_path, local_path=".", re=None, host=False, tmp_folder=TMP_FOLDER) -> None`

- Without `re`: scp `remote_path` to `local_path/<name>`.
- With `re`: for each selected RE, `file copy <re>:<remote_path> <tmp_folder>/<re>.<token>.<name>`, then scp to `local_path/<re>.<name>`, then `file delete` of the temp file.
- With `host=True`: `/var/...` becomes `/hostvar/...`.

**Bugs found in old code**
- `file delete` runs only if the download succeeds: a failed or cancelled download leaves the temp file on the device.
- `Path` is used for remote paths; it follows the local OS rules, so on Windows it would produce `\var\log\...`.
- `host=True` with a path outside `/var` fails with a raw `ValueError` from `relative_to`.
- `if not local_path.exists(): local_path.mkdir(...)`: if `local_path` exists as a file, the error shows up later at download time, and the check-then-create can race.
- The `re0` and `re1` blocks are duplicated.
- Old API: `await device(cli_cmd(...))`.

**Changed**
- The temp file is deleted in `finally`.
- Remote paths use `PurePosixPath`.
- `host=True` with a path outside `/var` raises `ValueError("<device>: download: host path must be under /var: <path>")` before anything runs.
- `local_path.mkdir(parents=True, exist_ok=True)`: an existing file at `local_path` raises `FileExistsError` before anything runs.
- `re: Literal["re0", "re1", "both"] | None = None` instead of `""` for the current RE.
- One loop over the selected REs (`_selected_res`); local paths are built with `/` (`local_path / name`).
- Temp names use `secrets.token_hex(2)` instead of `random.choices` (`_tmp_name`).
- `await device.run(cli_cmd(...))`.

**Not changed (in `PLAN.md`)**
- The return value is still `None`.

### `download_tar(remote_path, local_path=".", re=None, tmp_folder=TMP_FOLDER) -> None`

- Runs `request routing-engine execute command "tar -czf <tmp_folder>/<token>.<name>.tgz <remote_path>"`, with ` re0` / ` re1` / ` routing-engine both` appended for `re`.
- Without `re`: scp the archive to `local_path/<name>.tgz`, then `file delete`.
- With `re`: for each selected RE, `file rename <re>:<tmp> <tmp_folder>/<re>.<token>.<name>.tgz`, then scp to `local_path/<re>.<name>.tgz`, then `file delete`.
- The archive name is `remote_path` without a leading `/`, with `/` replaced by `.`, `*` removed, and `.tgz` added.

**Bugs found in old code**
- The same as `download`: no cleanup on failure, `Path` for remote paths, the local folder check, duplicated RE blocks, the old API.

**Changed**
- The same fixes as `download`: cleanup in `finally`, `PurePosixPath`, `mkdir(exist_ok=True)`, `re=None`, one loop over REs, `secrets.token_hex`, `device.run(...)`.

**Not changed (in `PLAN.md`)**
- The tar command puts the RE target last, unlike `re_cmd`, which puts it first.
- `file rename` across REs (`download` uses `file copy`).
- The double dot in archive names: `/var/log/*` -> `var.log..tgz`.
- The fixed timeouts, unchecked `tar` errors on stderr, the `/tmp` default, and a cleanup error replacing the original error.
- The return value is still `None`.

Tests: `tests/test_jnpr_files.py`, 16 tests, with a fixed temp token.

## Tests

- `FakeScp` moved from `tests/test_ssh_transfer.py` to `tests/fakes.py`, and the `fake_scp` fixture to `tests/conftest.py`, so the SSH and jnpr tests share them.

# Add `device.jnpr.info`

Package: `src/eznet/device/jnpr/info/`. Tests: `tests/test_jnpr_info.py`, 10 tests.

## `InfoError` and `Info` (`info/__init__.py`)

- **Added:** `class InfoError(CommandError)`, raised when the device returns no expected data for an `Info` class. As a subclass of `CommandError`, it is caught together with all other device-reported errors.
- **Added:** `@dataclass class Info(ABC)` with abstract class methods `from_xml(xml) -> Self` and `fetch(device) -> Self`, and `raise_error(xml) -> NoReturn`.
  - `raise_error` raises `InfoError(<stripped text of <output>>)`, or `InfoError("<ClassName>: unexpected reply")` when `<output>` is missing, empty or whitespace only.

**Bugs found in old code**
- `metaclass=ABCMeta` without abstract methods has no effect.
- `raise InfoError()` has no message.
- An empty or whitespace-only `<output>` raises `InfoError("")`.

**Changed**
- `ABC` with abstract `from_xml` and `fetch`: an `Info` subclass without them can't be instantiated.
- The error message names the class: `SysInfo: unexpected reply`.
- `<output>` is read with `findtext(...)` and `strip()`; an empty message falls back to "unexpected reply".

## `SysInfo` (`info/system.py`)

- **Added:** `@dataclass class SysInfo(Info)` with `hostname`, `sw_family`, `sw_version`, `hw_model`, `hw_sn` (all `str | None`).
  - `from_xml` reads `host-name`, `os-name`, `os-version`, `hardware-model`, `serial-number`: stripped text, `""` for an empty element, `None` for a missing one.
  - `await SysInfo.fetch(device)` runs `device.run(lxml_cmd("show system information"))` and parses `<system-information>`, or calls `raise_error`.

**Bugs found in old code**
- `from_xml` returns `SysInfo(...)` instead of `cls(...)`, so subclasses get a `SysInfo` back.
- Old API: `device.junos.run_lxml_cmd(...)`, `eznet.Device`.
- Uses a `text(element, path)` helper that wasn't part of the ported code.

**Changed**
- `from_xml` returns `cls(...)` and is typed `-> Self`.
- `Optional[str]` -> `str | None`.
- `device.run(lxml_cmd(...))`, `eznet.device.Device`.
- No `text()` helper: each field reads `v.strip() if (v := xml.findtext(...)) is not None else None`.
- `SysInfo` is imported from `eznet.device.jnpr.info.system`; it isn't re-exported from `jnpr.info`, because that would make `info/__init__.py` and `system.py` import each other.

**Not changed (in `PLAN.md`)**
- Which commands report errors in `<output>`, and whether multi-RE or virtual-chassis systems wrap `<system-information>`, need checking on real devices.

# Add `Device.site`, `Device.id` and `DeviceGroup`

## `Device`

- **Added:** `site: str | None = None`.
- **Added:** property `id`: `name`, or `<site>.<name>` when `site` is set (e.g. `lab1.r1`).
- **Changed:** `str(device)` returns `id` instead of `name`, so logs and error messages tell apart devices with the same name in different sites. Devices without a site look the same as before.

## `DeviceGroup` (`src/eznet/device/group.py`)

Exported from `eznet.device`. Tests: `tests/test_group.py`, 12 tests.

- `DeviceGroup(devices)`: devices keyed by `id`; a duplicate `id` raises `ValueError("duplicate device id: <id>")`.
- `group[id]` -> `Device`; an unknown `id` raises `KeyError("unknown device: <id>")`.
- `group(site=<site>)` -> a new `DeviceGroup` with the devices of that site (the same `Device` objects, not copies). `site` is keyword-only, so more filters can be added the same way.
- `len(group)` and `for device in group`.
- `await group.run(cmd)` -> `dict[str, R | Exception]`:
  - Runs `device.run(cmd)` on all devices in parallel, independently: a failed device gets its exception as its result, and the others keep running.
  - Only `Exception` is caught. `asyncio.CancelledError`, `KeyboardInterrupt` and `SystemExit` propagate. Cancelling `group.run()` cancels all devices, and the tasks run inside an `asyncio.TaskGroup`, so none are left running.
  - `asyncio.gather(..., return_exceptions=True)` is not used: it would also return `CancelledError` / `KeyboardInterrupt` as results, and is typed `R | BaseException`.

Tests check real parallel execution with an `asyncio.Barrier`, which only lets devices through once all have arrived.

# Add SSH actions; rename `command` -> `action`, `run` -> `do`

## SSH actions (`device/drivers/ssh.py`)

- **Added:** module-level actions matching the public methods of `SSH`, so they can be used with `Device.do` and `DeviceGroup.do`:
  - `is_connected(iface=0) -> bool` (an `async` wrapper; actions must be awaitable)
  - `connect(iface=0)`, `disconnect(iface=0)`
  - `run(cmd, iface=0, *, stdin=None, console=None, timeout=None) -> CmdExec`
  - `download(src, dst, iface=0)`, `upload(src, dst, iface=0) -> list[str]`
- `ssh[iface]` and `async with device.ssh(iface)` have no action version: they don't return a value for `do`.
- Usage: `await device.do(ssh.run("show version"))`, `await devices(site="sp").do(ssh.run("show version"))`.

Tests: `tests/test_ssh_actions.py`, 6 tests, including a site-filtered group where only the selected devices are contacted, and a group where one device isn't connected and gets `RuntimeError` as its result.

## Rename

The same words were used for device commands (`"show version"`) and for library operations performed on a device. After the rename, a **cmd** is executed on the device, and an **action** is done by `do`.

| Before | After |
|---|---|
| `eznet/device/command.py`, `@command`, `Command[R]` | `eznet/device/action.py`, `@action`, `Action[R]` |
| `Device.run(cmd)` | `Device.do(action)` |
| `DeviceGroup.run(cmd)` | `DeviceGroup.do(action)` |

Not renamed: `ssh.run` (function), `SSH.run` / `Connection.run` (methods), `CmdExec`, the jnpr `*_cmd` actions. `do` is short for interactive use (IPython).

Tests: `tests/test_command.py` -> `tests/test_action.py`; `Device` / `DeviceGroup` calls changed from `.run(` to `.do(`.

# Rename `jnpr.info` -> `jnpr.get`, add `get.system.info()`

- **Changed:** package `device/jnpr/info/` renamed to `device/jnpr/get/`.
  - `InfoError` and `Info` moved from `info/__init__.py` to `get/base.py`, unchanged.
  - `get/__init__.py` imports `system` and re-exports `Info`, `InfoError`, so `get.system` is available after `from eznet.device.jnpr import get`. Keeping the base classes in `base.py` avoids `get/__init__.py` and `system.py` importing each other.
- **Added:** action `get.system.info() -> SysInfo` (`@action`, returns `SysInfo.fetch(device)`).
- **Changed:** `jnpr/__init__.py` exposes the modules `files`, `get`, `run`; function exports (`cli_cmd`, `download`, `CommandError`, ...) stay.

Usage:

```python
from eznet.device.jnpr import get, run

await device.do(run.cli_cmd("show system information"))
await device.do(get.system.info())
```

Tests: `tests/test_jnpr_info.py` -> `tests/test_jnpr_get.py`, 3 new tests for `get.system.info()` and the `run` / `get` module usage.

# Add `scripts/get_outputs.py`

Script outside the package (`scripts/`), to collect real Junos outputs for tests and examples.

```
uv run python scripts/get_outputs.py -i outputs/commands.yaml -o outputs/ --ip <host> [--user <name>] [--pass [<password>]]
                                     [--skip | --rewrite | --append]
```

- **Commands file** (YAML):
  - `commands`: files in the output folder, `<name>.md`.
  - `sections`: subfolders, `<section>/<name>.md`.
  - Each entry runs `show [<section>] <name>`, then `show [<section>] <name> <arg>` for each of `args`.
- **Output files:** one section per command: `## <command> | display xml`, then the output in an `xml` code block; sections are separated by a blank line.
- **Options:**
  - `-i` / `--i` / `--input`: commands file; `-o` / `--output`: output folder; `--ip`: host name or IP address.
  - `--user`, `--pass`: optional; without them the local user name and SSH keys / agent are used. `--pass` without a value asks for the password, with hidden input.
  - Existing files: `--rewrite` (default) overwrites, `--skip` keeps the file and doesn't run its commands, `--append` adds sections at the end.
- **Behaviour:**
  - One SSH connection for all files, closed at the end, also on errors.
  - Each command runs as `cli_cmd("<cmd> | display xml")`, so CLI errors are detected.
  - A failed command prints `FAIL <cmd>: <error>` and the script continues; a file whose commands all failed is not written; exit code 1 if any command failed.
  - Connection and login errors are printed as a click error, without a traceback.

Functions `build_plan(config)` (YAML -> file -> commands), `render(outputs)` (markdown) and `collect(device, plan, output_dir, mode)` are importable for tests.

## Other changes

- **Dev dependencies:** `click`, `pyyaml`, `types-PyYAML`. Dev-only, since `scripts/` isn't part of the package.
- **`pyproject.toml`:** mypy checks `scripts/` too; pytest `pythonpath = ["scripts"]`.
- **`drivers/ssh.py`:** the `DSA is deprecated` warning from asyncssh with cryptography >= 51 is ignored only while `asyncssh` is imported (`warnings.catch_warnings()`), so scripts don't start with warning lines; global warning filters are unchanged.

Tests: `tests/test_get_outputs.py`, 15 tests.

# Add `scripts/generate_info_class.py`; `jnpr.get` classes keep command and XML tag

## `scripts/generate_info_class.py`

Generates a draft `jnpr.get` module from **one** outputs file (`## <command> | display xml` sections, as written by `get_outputs.py`). Workflow: generate -> review the `.py` file (manually or with an LLM) -> adjust it -> adjust rules for next runs.

```
uv run python scripts/generate_info_class.py outputs/chassis/fpc.md [-o fpc.py] [--rules scripts/generate_info_class.yaml] [--no-format]
```

- **All sections of the file are merged** into one schema: fields seen in only some outputs (e.g. `fpc` vs `fpc pic-status`) become optional.
- **Classes and fields, 1:1 with Junos:**
  - an element with child elements -> `@dataclass(frozen=True)` class with `from_xml`; an element with text only -> field
  - names: `fpc-information` -> `FpcInformation`, `cpu-1min-avg` -> `cpu_1min_avg`
- **Repeated elements** (seen more than once under one parent, or listed in rules `repeated`) -> `list`; `dict` if every item has a unique key from rules `keys` (e.g. `fpc: dict[int, Fpc]`, `physical_interface: dict[str, PhysicalInterface]`).
- **Types:** `int` / `float` if all sample values parse as such, else `str`; an empty marker element -> `bool`; XML attributes -> extra fields (`temperature_celsius`, `up_time_seconds`, `style`).
- **Optional fields:** every field is `| None = None` (or an empty list / dict), except dict keys, so new hardware with missing elements still parses.
- **Top-level classes** get `CMD` (first command of the file) and `TAG` (element under `<rpc-reply>`) as `ClassVar`s, plus an `@action` named after the file: `fpc(args="")` -> `fetch(device, FpcInformation, args)`. Several top-level elements in one file get one action each (`<file>_<element>` after the first).
- **Output** is formatted with `ruff format` (unless `--no-format`).

**Rules file** `scripts/generate_info_class.yaml`: `keys` (dict keys, in order of preference), `repeated`, `ignore_elements` (`cli`), `ignore_attributes` (`xmlnamespace`, `emit`), `types` (overrides by `element` or `element@attribute`). Initial values: `repeated: [route-engine]` (one RE on vMX), `types: {temperature: str}` (vMX returns `Testing`).

**Known limits:** one class per element name within a file; text of elements that also have child elements and attributes of repeated leaf elements are ignored; a missing dict key becomes `""` (or `ValueError` for an `int` key).

Code generated from all 8 files in `outputs/` passes ruff and `mypy --strict`, and parses all their sections.

Tests: `tests/test_generate_info_class.py`, 19 tests, including one test per file in `outputs/` (generate, import, parse all sections), so new samples add tests automatically.

## `jnpr.get`: command, XML tag and parsing in one class

- **Removed:** `Info(ABC)` base class with abstract `from_xml` / `fetch` and `raise_error`: its abstract methods enforced nothing useful (nested classes don't inherit it), and `fetch` duplicated the actions. As a non-frozen dataclass it also prevented frozen subclasses.
- **Added** (`get/base.py`):
  - `XmlInfo` `Protocol`: `CMD: ClassVar[str]`, `TAG: ClassVar[str]`, `from_xml(xml) -> Self`. Structural, no inheritance needed.
  - `fetch(device, cls, args="") -> T`: runs `cls.CMD` (+ `args`), finds `cls.TAG` in the reply, parses it with `cls.from_xml`; typed by `cls`. mypy rejects classes without `CMD` / `TAG` / `from_xml`.
  - `raise_error(cmd, xml)`: raises `InfoError` with the device message from `<output>`, or `<cmd>: unexpected reply`.
- **Changed:** `system.SysInfo` renamed to `system.Info`, now `@dataclass(frozen=True)` with `CMD = "show system information"` and `TAG = "system-information"`. `get.system.info()` returns `await fetch(device, Info)`.
- `get` exports `InfoError`, `XmlInfo`, `fetch`, `raise_error`, `system`.

# Add `get.system.alarms()`, `get.chassis.*`, shared alarm classes and `scripts/get_info.py`

All classes generated with `scripts/generate_info_class.py` from `outputs/`, then reviewed. Naming rule: a top-level class is named after its action (`info()` -> `Info`, `fpc()` -> `Fpc`) and is used through its module (`get.system.Info`, `get.chassis.Fpc`).

## `get.alarms` (shared) and `get.system.alarms()`

- `get/alarms.py`: `AlarmInformation` (`TAG = "alarm-information"`, no `CMD`), `AlarmSummary` (`active_alarm_count`, `no_active_alarms`), `AlarmDetail` (`alarm_time`, `alarm_time_seconds`, `alarm_class`, `alarm_description`, `alarm_short_description`, `alarm_type`). Shared by `show system alarms` and `show chassis alarms`.
- `system.Alarms(AlarmInformation)` with `CMD = "show system alarms"`; action `get.system.alarms(args="")`.
- **Review changes:** `AlarmInformation` (generated top-level name) renamed to `Alarms` for the subclasses; `no_active_alarms: bool` added by hand (not in the `system/alarms.md` sample, which has 2 alarms; seen in `chassis/alarms.md`).

## `get.chassis`

| Action | Returns | Structure |
|---|---|---|
| `alarms()` | `Alarms` | `AlarmInformation` subclass, `CMD = "show chassis alarms"` |
| `firmware()` | `Firmware` | `chassis: FirmwareChassis` -> `chassis_module: dict[str, FirmwareModule]` -> `firmware: list[FirmwareVersion]` |
| `fpc(args="")` | `Fpc` | `fpc: dict[int, FpcSlot]` -> `pic: dict[int, Pic]` |
| `hardware()` | `Hardware` | `chassis: Chassis` -> `chassis_module` -> `chassis_sub_module` -> `chassis_sub_sub_module` (dicts by name) |
| `routing_engine()` | `RoutingEngine` | `route_engine: dict[int, RoutingEngineSlot]` |

**Review changes:**
- Top-level classes named after actions: `FirmwareInformation` -> `Firmware`, `FpcInformation` -> `Fpc`, `ChassisInventory` -> `Hardware`, `RouteEngineInformation` -> `RoutingEngine`.
- Renamed to avoid clashes in one module: firmware's `Chassis` / `ChassisModule` -> `FirmwareChassis` / `FirmwareModule` (same element names as in hardware, different fields); item classes `Firmware` -> `FirmwareVersion`, `Fpc` -> `FpcSlot`, `RouteEngine` -> `RoutingEngineSlot`.

## Generator rules

`scripts/generate_info_class.yaml` -> `repeated`: added `alarm-detail`, `chassis-module`, `chassis-sub-module`, `chassis-sub-sub-module`, `pic` (seen once in some vMX samples, repeated on real hardware).

## `scripts/get_info.py`

```
uv run python scripts/get_info.py --ip <host> [--user <name>] [--pass [<password>]] <module.action> [<args>...]
```

- `INFO` is a `jnpr.get` action as `<module>.<action>` (`system.info`, `chassis.fpc`); only `@action` functions defined in that module are accepted (not imported helpers like `fetch`, classes or private names).
- `ARGS` (optional, several words) are joined and passed as `args`; actions without an `args` parameter reject them before connecting.
- Connects, runs the action, disconnects (also on errors), prints the result with rich `Console().print()`.
- `--pass` without a value asks for the password; it takes the next word as its value, so it goes last or before another option.
- Device, connection and login errors -> click error, exit code 1; invalid action or args -> exit code 2.

Tests: `tests/test_get_info.py` (14), `tests/test_jnpr_get_chassis.py` (10, with the real files from `outputs/chassis/`), 4 new alarm tests in `tests/test_jnpr_get.py`.

# Add `get.interfaces`

Generated with `scripts/generate_info_class.py` from `outputs/interfaces.md` (all six sections: `show interfaces`, `terse`, `brief`, `detail`, `extensive`, `ge*`), then reviewed.

## Actions

| Action | Command |
|---|---|
| `info(name=None)` | `show interfaces [<name>]` |
| `terse(name=None)` | `show interfaces terse [<name>]` |
| `brief(name=None)` | `show interfaces brief [<name>]` |
| `detail(name=None)` | `show interfaces detail [<name>]` |
| `extensive(name=None)` | `show interfaces extensive [<name>]` |

- `name` filters interfaces, e.g. `ge*`, `ae0`, `lo0`.
- All actions return `get.interfaces.Info`: all levels were merged into one schema, so each level fills its subset of fields and leaves the rest empty (e.g. `input_error_list` only with `extensive`).

## Classes

36 frozen dataclasses, 1:1 with Junos XML: `Info` -> `physical_interface: dict[str, PhysicalInterface]` -> `logical_interface: dict[str, LogicalInterface]` -> `address_family: dict[str, AddressFamily]` -> `interface_address: list[InterfaceAddress]`, plus statistics, flags (`bool` fields), CoS and error-counter classes.

Types inferred from the samples: e.g. `mtu` is `str` (values include `Unlimited`, `Not-Applicable`), counters and indexes are `int`.

**Review changes:**
- `InterfaceInformation` renamed to `Info` (as `system.Info`).
- Generated `interfaces(args)` action replaced by one action per level with a `name` filter; they share a private `_fetch(device, level, name)`.

## Generator rules

`keys`: added `address-family-name`, so address families are a dict: `unit.address_family["inet"]`.

## `scripts/get_info.py`

- `ARGS` are passed to the first parameter of the action (`args`, `name`, ...) instead of only to `args`: `get_info.py --ip r1 interfaces.terse "ge*"`.
- Actions without parameters still reject `ARGS`; the check skips `device`, because `inspect.signature` follows `functools.wraps` to the original function.

Tests: `tests/test_jnpr_get_interfaces.py` (18, with the real outputs), 1 new test in `tests/test_get_info.py`.

# Add `InfoAction`; info classes build their own commands; `XmlInfo` base class

## `InfoAction` / `@info_action` (`eznet/device/action.py`)

- **Added:** `@info_action`, used by all public `jnpr.get` actions; returns an `InfoAction` instead of a closure.
- `InfoAction(func, args)`: frozen dataclass, **hashable** (to be used as a key for stored results).
  - Arguments are normalized against the signature, defaults included: `terse("ge*") == terse(name="ge*")`, same hash.
  - `repr`: `get.interfaces.terse(name='ge*')`, `get.chassis.fpc(pic_status=False)`.
  - Also a plain `Action`: `device.do(...)` / `group.do(...)` run it unchanged.
- **Fixed arguments only**, checked when the module is imported: no `*args` / `**kwargs`, every parameter typed; allowed types `str`, `int`, `float`, `bool`, `None`, `Literal[...]`, unions and `type` aliases of them (all hashable).
- **Runtime checks** when an action is created: wrong type -> `TypeError` (`fpc(pic_status="yes")`, `count=True` for `int`), right type but not allowed -> `ValueError` (value outside a `Literal`). mypy catches most of them while coding; the runtime check also catches `bool` passed as `int`.
- `@action` (plain closure) is unchanged and still used by `ssh.*`, `jnpr.run.*`, `jnpr.files.*`.

## Commands built by info classes

**Bug found:** `fetch(device, cls, args: str)` appended free-form text to `CMD`, and every generated `get` action exposed `args: str`: `get.chassis.fpc("| save /var/tmp/x")` sent the text to the CLI.

**Changed:**
- No free-form `args`: each class builds its own command, and only the public actions are protected (their arguments are fixed and checked by `@info_action`).
- Actions without arguments: `system.info()`, `system.alarms()`, `chassis.alarms()`, `chassis.firmware()`, `chassis.routing_engine()`.
- `chassis.fpc(pic_status: bool = False)` -> `Fpc.cmd(pic_status=...)`; `chassis.hardware(extensive: bool = False)` -> `Hardware.cmd(extensive=...)`.
- `interfaces.Info.cmd(level, name)`: `level` checked against `Level` (`terse`, `brief`, `detail`, `extensive`), `name` against `^[A-Za-z0-9*/._:-]+$`; invalid values raise `ValueError` before anything is sent (e.g. `terse("ge* | save /var/tmp/x")`).
- `fetch(device, cls, cmd: str | None = None)` in `get/base.py` is internal: `fetch`, `raise_error`, `XmlInfo` are no longer exported from `eznet.device.jnpr.get`, which exports only `InfoError` and the modules `alarms`, `chassis`, `interfaces`, `system`.

## `XmlInfo` base class (`get/base.py`)

- **Changed:** the `XmlInfo` `Protocol` became an ABC, base of all top-level info classes.
  - `CMD: ClassVar[str]`, `TAG: ClassVar[str]`, checked by `__init_subclass__` when a subclass is defined (`TypeError` if missing or not `str`); shared bases without a command use `abstract=True` (`alarms.AlarmInformation`).
  - `cmd()` returns `CMD`; subclasses override it adding only arguments with defaults (`Fpc.cmd(*, pic_status=False)`, `interfaces.Info.cmd(level=None, name=None)`), so `cmd()` without arguments always gives a valid command. mypy rejects overrides with required arguments.
  - `from_xml` is abstract.
- `fetch` uses `cls.cmd()` by default. It stays a module-level internal function, not a classmethod: a public `XmlInfo.fetch(device, cmd)` would be a second way to fetch that bypasses `InfoAction` and accepts arbitrary commands, and would tie data classes to device access (`from_xml` works on saved XML without a device).
- Nested classes (`FpcSlot`, `PhysicalInterface`, ...) stay plain frozen dataclasses.

## Generator

- Top-level classes: `class X(XmlInfo):` with `CMD = "..."`; actions use `@info_action`.
- A file with one command: action without arguments, no `cmd()`.
- A file with several commands (e.g. `fpc`, `fpc pic-status`): typed `cmd(variant: Literal[...] | None = None)`, also checked at run time, and `action(variant=...)`. Filters (`ge*`) can't be told from keywords, so review turns them into validated arguments (as in `get/interfaces.py`).

## `scripts/get_info.py`

- `ARGS`: `value` -> positional argument, `name=value` -> keyword argument; `true` / `false` / `none` and numbers are converted (`chassis.fpc pic_status=true`).
- `TypeError` / `ValueError` from the action -> click error, exit code 2.

Tests: 67 new (`InfoAction` checks and signatures, `XmlInfo` subclass checks, command building and rejected interface names, generator variants, `get_info.py` arguments, public `get` exports, all public `get` actions return `XmlInfo` subclasses).

# Terminology: facts and fetch actions; `Fact` / `XmlFact` / `TextFact`

## Terms

Defined in `PLAN.md` -> `# Device`: **settings** (data the application uses to work with a device: address, proxy, user / password), **vars** (data for configuring and testing a device; module to be designed), **facts** (runtime info from a device as `Fact` dataclasses, with rules how to run a command and process its output, XML or plain text), **action** (any operation running on a device), **fetch action** (an action returning a `Fact` kept for further processing).

## Renamed

| Before | After |
|---|---|
| `XmlInfo` (base class) | `Fact` (with `XmlFact` / `TextFact`, below) |
| `InfoAction` / `@info_action` | `FetchAction` / `@fetch_action` |
| `InfoError` | `FactError` (subclass of `CommandError`) |
| `scripts/generate_info_class.py` / `.yaml` | `scripts/generate_fact_class.py` / `.yaml` |
| `tests/test_generate_info_class.py` | `tests/test_generate_fact_class.py` |
| `src/eznet/device/info/` (placeholder) | `src/eznet/device/facts/` |

Reason: "info" is already used by `get.<module>.info()` actions and `Info` classes; facts follow the Ansible term.

## `Fact` / `XmlFact` / `TextFact` (`get/base.py`)

- **`Fact`** (ABC): `CMD` (checked by `__init_subclass__`), `cmd()` returns `CMD`, abstract `parse(cmd, output) -> Self`. Facts are not XML-only.
- **`XmlFact(Fact)`:** `TAG` (also checked), abstract `from_xml`.
  - `cmd(...)` = `_cmd(...)` + ` | display xml`; `_cmd()` returns `CMD`. Facts whose command takes arguments override `_cmd` (without the suffix), adding only arguments with defaults: `Fpc._cmd(*, pic_status=False)`, `Hardware._cmd(*, extensive=False)`, `interfaces.Info._cmd(level=None, name=None)`.
  - `parse`: lxml (namespaces removed), find `TAG` -> `from_xml`, else `raise_error`; XML syntax error -> `FactError("<cmd>: xml parse error: ...")`.
- **`TextFact(Fact)`:** abstract `from_text`; `parse` = `from_text(output)`. A text fact with arguments overrides `cmd()`.
- `XmlFact`, `TextFact` and `alarms.AlarmInformation` are `abstract=True` (no `CMD` required).
- **`fetch(device, cls, cmd=None)`:** runs `cli_cmd(cmd or cls.cmd())` (CLI errors -> `CommandError`) and returns `cls.parse(cmd, output)`. Error messages contain the full command, e.g. `show system information | display xml: unexpected reply`.
- `parse` works on saved output without a device (`system.Info.parse(cmd, output)`), for XML and text.
- `jnpr.run.parse_lxml(output)`: XML parsing shared by `lxml_cmd` and `XmlFact.parse`.
- All existing facts inherit `XmlFact`; the generator emits `class X(XmlFact):` and `_cmd(variant=...)` for files with several commands.

**Trade-off:** `XmlFact.cmd(*args, **kwargs)` forwards arguments to `_cmd`, so mypy doesn't check arguments passed to `cmd()`; public calls are still checked by the action signatures and `@fetch_action` at run time, and values by `_cmd`.

Tests: 8 new (`TextFact` fetch / unexpected reply / CLI error with a test `Version` fact, `CMD` / `TAG` checks per base, abstract parsers, parsing without a device, XML parse error); existing tests updated for the full commands in `cmd()` and error messages.

# Move `fetch` into `Fact`

- **Changed:** the module-level `fetch(device, cls, cmd=None)` in `get/base.py` became a classmethod: `Fact.fetch(device, *args, **kwargs) -> Self`.
  - Builds the command with `cls.cmd(*args, **kwargs)` (`XmlFact`: `_cmd(...)` + ` | display xml`), runs it with `cli_cmd` (CLI errors -> `CommandError`), parses the output with `cls.parse`.
  - No raw command parameter: the command is always built and validated by the class. `system.Info.fetch(device, "... | save ...")` -> `TypeError` (`_cmd()` takes no arguments); `interfaces.Info.fetch(device, "terse", "ge* | save ...")` -> `ValueError`; nothing is sent.
  - Works for `XmlFact` and `TextFact`.
- **Changed:** fetch actions are one line: `return await Fpc.fetch(device, pic_status=pic_status)`, `return await Info.fetch(device, "terse", name)`. The generator emits `Cls.fetch(device)` / `Cls.fetch(device, variant)`.
- Two ways to get a fact: the fetch action (`device.do(get.chassis.fpc(pic_status=True))`: works with `do()`, groups and the planned store; arguments type-checked at run time) and the direct classmethod (`await chassis.Fpc.fetch(device, pic_status=True)`), like `ssh.run(...)` next to `device.ssh.run(...)`.

Tests: fetching with arguments and the full command in error messages, command built from arguments only (`TypeError` / `ValueError`, nothing sent), direct `fetch` equal to the fetch action.

# Execution options: `console` via `eznet.options(...)`

- **Added:** `src/eznet/context.py`, exported as `eznet.options` / `eznet.Options`.
  - `Options(console=None)`: frozen dataclass kept in a `ContextVar`.
  - `options(console=...)`: context manager setting options for everything run inside the block, including direct `Fact.fetch(...)` calls, actions with `do()` and `group.do()` (asyncio tasks inherit the context). Options not given keep their outer value; `console=None` turns the console off; previous values are restored on exit, also after an error.
  - `current()`: options in effect.
  - Module named `context` so that re-exporting the `options` function does not hide the module.
  - Options are set only with the context manager, not as arguments of `do()` / `Fact.fetch()`, and are never part of action keys.

  ```python
  with options(console=Console()):
      await chassis.Fpc.fetch(device, pic_status=True)
      await devices(site="sp").do(ssh.run("show version"))
  ```
- **Changed:** `console=` parameter removed from `Connection.run`, `SSH.run` and the `ssh.run(...)` action. `Connection.run` reads `current().console` once in the caller's context and passes it to the session (asyncssh session callbacks don't run in that context).

Tests: `tests/test_context.py` (10: defaults, restore, nesting, restore after error, direct `Fact.fetch` and action printing, no console, group tasks inherit options, parallel blocks independent, `console` no longer a parameter); console tests in `tests/test_ssh.py` use `with options(console=...)`.

# Topology: load devices from yaml / json / jsonnet

- **Added:** `src/eznet/topology.py`, exported as `eznet.Topology`.
  - `Topology(devices: DeviceGroup)`: dataclass, empty group by default.
  - `Topology.from_dict(data)`: decoded with mashumaro (`BasicDecoder`); `devices` is a list of devices turned into a `DeviceGroup` (duplicate ids -> `ValueError`); unknown keys -> `ExtraKeysError`, in the topology and in each device.
  - `Topology.load(path)`: `from_dict(read(path))`.

  ```yaml
  devices:
    - name: r1
      ip: [192.168.0.1, 10.0.0.1]
    - name: r2
      ip: {fxp0: 192.168.0.2, lo0: 10.0.0.2}
    - name: r3
      ip: 10.0.0.3
  ```
  ```python
  topology = Topology.load("topology.yaml")
  await topology.devices.do(get.system.info())
  ```
- **Added:** `src/eznet/utils.py`: `read(path) -> dict` for `.yaml` / `.yml`, `.json`, `.jsonnet` (with jsonnet imports relative to the file); unknown suffix -> `ValueError`, top level not a mapping -> `TypeError`. Shared by any structure loaded from a file.
- **Changed:** `Device.ip`.
  - mashumaro decodes unions by trying each type in order and dropping errors: a dict `ip` became the list of its keys, a wrong value turned silently into a string or `None`. `ip` is passed through unchanged (`field_options(deserialize=pass_through)`) and checked in `__post_init__`, including list / dict elements and keys.
  - Wrong `ip` type -> `TypeError("<name>: ip: expected str, list[str] or dict[int | str, str], got ...")` instead of a bare `ValueError()`.
  - `Device.Config` (mashumaro): `forbid_extra_keys` (also rejects `ips`).
- **Dependencies:** `mashumaro` added and `pyyaml` moved to runtime; `jsonnet` is an optional extra (`eznet[jsonnet]`), imported only when a `.jsonnet` file is read (missing -> `ModuleNotFoundError` naming the extra, original `ImportError` as cause); `jsonnet` and `types-jsonnet` in the dev group.

Not changed (in `PLAN.md`): error messages from nested fields (the real reason is only the `__context__` of mashumaro's `InvalidFieldValue`), scalars converted to `str` (`name: 123` -> `"123"`), more topology content, jsonnet external variables, saving.

Tests: `tests/test_topology.py` (loading per format, empty topology, scalar conversion, unknown keys, invalid devices), `tests/test_utils.py` (each format, jsonnet import, jsonnet not installed, unknown suffix, not a mapping), `tests/test_device.py` (valid and wrong `ip` values).
