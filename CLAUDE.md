# CLAUDE.md

Conventions and rules for working on eznet: an async Python library for testing network devices (Junos first).

## Workflow

- Work in **small steps**: one change per step, verify it, then suggest a single next step. Don't bundle unrequested changes.
- Items the user postpones ("later", "ignore") go to `PLAN.md`; don't raise them again every step.
- **Porting old code:** before implementing, review it and ask for every helper, class, setting or function it references that wasn't pasted. Port only after they arrive (or after the user says how to replace them).
- Review pasted old code first: list bugs found, then what will change, then implement.
- Design questions: give options with pros / cons and a recommendation; implement after the user decides. "Don't code now" means discussion only.
- When a change contradicts an earlier decision, say so and ask before doing it.

## Tooling

- Python 3.13, managed with `uv` (`uv add`, `uv add --dev`, `uv run`).
- **Checks before every commit** (all must pass):
  ```
  uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest
  ```
- **ruff:** line length 120; rules `E, W, F, I, UP, B, SIM, RUF, PT, S`. In tests `S101, S105, S106, S108` are allowed.
- **mypy:** always strict (`strict = true` in `pyproject.toml`), checks `src`, `tests`, `scripts`.
- `# type: ignore` / `# noqa` only with a specific code, and a reason when not obvious. Prefer fixing the type (`cast`, `isinstance`, `Literal` parameters) over ignoring it; deliberately wrong calls in tests are the exception.
- **pytest:** `asyncio_mode = "auto"`, `pythonpath = ["scripts"]`. Tests never touch the network: `tests/fakes.py` (fake asyncssh connect / channel / scp) and fixtures in `tests/conftest.py` (`fake_dns` autouse, `fake_connect`, `fake_scp`, `device`).
- Dev dependencies stay dev-only unless the package itself needs them (`click`, `pyyaml` are for `scripts/`).

## Git

- Commit and push **only when asked**. Branch: `main`.
- **No `Co-Authored-By: Claude` trailer** or any other Claude attribution in commits or PRs.
- Every commit gets a `WORKLOG.md` section (see below), added in the same commit.
- Use `git mv` for renames.
- Push: `SSH_AUTH_SOCK=~/.ssh/ssh_auth_sock git push`. Force push only with explicit approval (`--force-with-lease`).

## Documents

- **`PLAN.md`:** what is left to do (features, open decisions, known issues), grouped `# Project` / `# Device` / `## Facts storage` / `## SSH` / `## Junos`. Remove items when done; record decisions as "Decided: ...".
- **`WORKLOG.md`:** what is done, one `#` section per commit. Per item: what was added, **bugs found in old code**, what was changed, "Not changed (in `PLAN.md`)". Describe the end result of a step, not intermediate attempts. Never log that `PLAN.md` was updated.
- Cross-references between the two are fine.
- **All repo documents are impersonal:** no "I", "you", "we", "our". The user's earlier implementation is "old code".

## Terminology

- **settings:** data the application uses to work with a device (address, proxy, user / password).
- **vars:** device data for configuring and testing it: how the device is expected to be configured and running (to be designed).
- **facts:** runtime info from a device as `Fact` dataclasses; a `Fact` class holds the rules how to run its command and process the output (XML or plain text).
- **action:** any operation (or set of operations) running on a device: `device.do(action)`, `group.do(action)`.
- **fetch action:** an action returning a `Fact` that is kept for further processing (stored, compared, tables).
- Don't use "info" for these concepts: it clashes with `get.<module>.info()` actions.

## Architecture

```
Device (settings, vars, facts, drivers) / DeviceGroup
  action / fetch_action   run on one device or a group; fetch actions are hashable keys for stored facts
  Fact (jnpr.get)         atomic operation: build command from arguments, run it, parse output into a dataclass
  module (jnpr.run, ...)  combine commands into actions, check outputs (CommandError)
  driver (ssh)            run operations, transport errors, only collect exit code
```

- **Device** (`src/eznet/device/device.py`): dataclass with settings (`name`, `ip`, `user_name`, `user_pass`, `root_pass`, `site`); `ips` built from `ip` (str / list / dict); `id` = `name` or `<site>.<name>`; `str(device)` = `id`; drivers as cached properties (`device.ssh`); `do(action)`.
- **DeviceGroup** (`group.py`): `group[id]`, `group(site=...)`, `do(action)` runs in parallel, independently: `{id: result | Exception}` (only `Exception` is caught; cancellation propagates).
- **Actions** (`action.py`):
  - `@action`: plain wrapper `f(device, *args)` -> `f(*args)` returning a callable for `do()`.
  - `@fetch_action` -> `FetchAction(func, args)`: frozen, hashable, arguments normalized with defaults, readable `repr`. Fixed arguments only (no `*args` / `**kwargs`), every parameter typed with simple types (`str`, `int`, `float`, `bool`, `None`, `Literal`, unions, `type` aliases); checked at import and at creation: wrong type -> `TypeError`, wrong value -> `ValueError`.
- **Execution options** (`eznet/context.py`): `with eznet.options(console=...)`; kept in a `ContextVar`, inherited by nested calls and tasks, never part of action keys, never function parameters. `Connection.run` reads them in the caller's context.
- **Driver ssh** (`drivers/ssh.py`): one `Connection` per interface (created on start), states `DISCONNECTED` / `CONNECTING` / `CONNECTED` / `DISCONNECTING`, lock for connect / disconnect, state + log changes in `connection_lost`, `run` -> `CmdExec` (stdout / stderr bytes, exit code), scp `download` / `upload`; module-level actions with the same names (`ssh.run(...)`).
- **Module jnpr** (`device/jnpr/`): `run.py` (`cli_cmd`, `shell_cmd`, `pfe_cmd`, `re_cmd`, `host_cmd`, `xml_cmd`, `lxml_cmd`, `json_cmd`, `parse_lxml`, `CommandError`), `files.py` (`download`, `download_tar`), `get/` (facts).
- **Facts** (`jnpr/get/base.py`):
  - `Fact` (ABC): `CMD` (checked by `__init_subclass__`), `cmd()`, abstract `parse(cmd, output)`, classmethod `fetch(device, *args, **kwargs)`.
  - `XmlFact`: `TAG` (checked), abstract `from_xml`, `cmd(...)` = `_cmd(...)` + ` | display xml`; arguments -> override `_cmd` (without the suffix), only arguments with defaults.
  - `TextFact`: abstract `from_text`; arguments -> override `cmd`.
  - Shared bases without a command: `abstract=True`.
  - Facts are frozen dataclasses with plain `list` / `dict` fields; by convention stored facts are never modified.
  - Top-level fact class named after its action (`info()` -> `Info`, `fpc()` -> `Fpc`), used through its module (`get.system.Info`); nested classes are plain frozen dataclasses, renamed on clashes (`FpcSlot`).
  - Public `get` exports: modules + `FactError`; `raise_error`, `Fact` bases are internal (`get.base`).
- **Commands are never built from free-form text** in fetch actions: arguments are declared, typed, validated (e.g. interface names `^[A-Za-z0-9*/._:-]+$`). `jnpr.run.*_cmd` and `ssh.run` are the deliberate "run exactly this" layer.

## Code conventions

- **Exceptions:** built-ins for local / connection errors (`ConnectionError`, `PermissionError`, `RuntimeError`, `ValueError`, `TypeError`, `KeyError`); custom only for device-reported errors: `CommandError`, `FactError(CommandError)`. Keep the original as `__cause__` (`raise ... from exc`).
- **Logging:** module loggers (`logging.getLogger(__name__)`), **f-strings** (messages capture state at log time). Format: `<device>: <message>`, `<device>: <driver>: <message>`, `<device>: ssh(<iface>)` for str interfaces / `ssh(<ip>)` for int ones; errors `<ExcClass>: <message>`. State changes INFO, failures ERROR, cancel WARNING, unexpected CRITICAL.
- `try / except / else` for the success path; `asyncio.CancelledError` handled explicitly where state must be reset.
- Prefer inline code over tiny private helpers; walrus one-liners are fine (`v.strip() if (v := xml.findtext("x")) is not None else None`).
- Timeouts default to `None` and read `eznet.settings` at call time (not in signatures).
- Default encoding: ASCII (`settings.DEFAULT_ENCODING`), decoding with `errors="ignore"`.
- Remote paths: `PurePosixPath`.
- Interactive use (IPython) matters: keep frequently used names short (`do`, `run`).

## Scripts and samples

- `scripts/get_outputs.py`: collect `| display xml` outputs from a device into `outputs/` (from `outputs/commands.yaml`).
- `scripts/generate_fact_class.py` (+ `.yaml` rules): generate a draft fact module from **one** outputs file. Workflow: generate -> review (manually or with an LLM) -> adjust the `.py` -> adjust rules for next runs. Generated code must pass ruff and `mypy --strict`.
- `scripts/get_info.py`: run a `get` fetch action on a device and print it (`get_info.py --ip r1 chassis.fpc pic_status=true`).
- `outputs/`: real samples (vMX lab), committed; tests read them (one generator test per file). Values that change between collections (CPU, load, uptime) are tested by type only.
