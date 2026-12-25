Postponed things: features to add, open decisions, known issues and housekeeping.

# Project

- [ ] `README.md` is empty, and `description` in `pyproject.toml` is still the template text.
- [ ] **CLI entry point.** `pyproject.toml` declares `eznet = "eznet:main"`, but `eznet/__init__.py` has no `main`, so the `eznet` command fails. Add `main()` or remove `[project.scripts]`.
- [ ] **CI (GitHub Actions):** run `ruff check`, `ruff format --check`, `mypy` and `pytest` on push. Add a job that tests against the newest dependency versions (`uv lock --upgrade`) to catch breakage early.
- [ ] Add `license = "MIT"` to `pyproject.toml` to match `LICENSE`.
- [ ] **`requires-python = ">=3.13"`.** Lowering it to 3.11 or 3.12 would let the library run on more lab and CI machines.
- [ ] **More custom exceptions**, only if needed. Errors reported by the device itself raise `jnpr.CommandError`. Local and connection errors raise built-ins: `PermissionError` and `ConnectionError` from `connect`, `RuntimeError` from `run`, `download` and `upload`, and `KeyError` for an unknown interface.
  - If added, local and connection exceptions should subclass the built-ins (e.g. `class ExecutionError(RuntimeError)`) so existing `except` clauses keep working.

# Device

Terms:
- **settings:** data used by the application itself to work with a device: address to connect to, proxy, user name / password.
- **vars:** device data used to configure the device and run tests: how the device is expected to be configured and running (module to be designed later).
- **facts:** runtime info received from a device, as `Fact` dataclasses. A `Fact` class holds the rules how to run its command on the device and how to process the output (XML or plain text).
- **action:** any operation (or set of operations) running on a device: `device.do(action)`, `group.do(action)`.
- **fetch action:** an action returning a `Fact`, which is kept for further processing (stored, compared, shown as tables).

- [ ] **Duplicate `Device` class names:** `device.Device`, `device.facts.Device` and `device.vars.Device` (to review). Possible names: `DeviceInfo`, `DeviceVars`. Also, `info/__init__.py` and `vars/__init__.py` export nothing.
- [ ] **Passwords in `repr`:** the dataclass `repr` of `Device` includes `user_pass` and `root_pass`, so they show up in logs and test output. Fix: `field(repr=False)`.
- [ ] **`ips` is computed once,** in `__post_init__`. Changing `device.ip` later doesn't update `ips`.
- [ ] **`__post_init__` cleanup:**
  - The dict comprehensions can be `dict(enumerate(...))` and `dict(...)`.
  - `ips` could be `field(init=False, repr=False, compare=False)`.
- [ ] **`DeviceGroup` filters.** Only `group(site=...)` exists; other filters (e.g. by name or by a predicate) can be added the same way.

## Topology

Decided: decoding with mashumaro `BasicDecoder` (not `DataClassDictMixin`): `Topology` and `Device` stay plain dataclasses without `from_dict` / `to_dict` methods. File reading for any structure: `eznet.utils.read(path)`.

- [ ] **Error messages.** mashumaro wraps an error from a nested field into `InvalidFieldValue` ("Field "devices" ... has invalid value [...]") and keeps the real reason (missing / unknown key, wrong `ip`, duplicate id) only as `__context__`; the device index is not in the message. Possible fix: `Topology.from_dict` / `load` re-raises with the path and the reason.
- [ ] **More content:** links, sites, settings defaults (user / password for all devices), vars.
- [ ] **jsonnet external variables** (`ext_vars`, e.g. passwords from the environment) and import paths.
- [ ] **Save** (`to_dict` / dump to yaml / json), if needed.
- [ ] **Strict scalar types:** mashumaro converts scalars to `str` (`name: 123` -> `"123"`, convenient for numeric passwords); only `ip` is checked strictly.

## Facts storage

Goal: keep facts received from `jnpr.get` actions, to display it as tables and compare before/after (e.g. around an upgrade).

Decided: store results in `device.facts`, **keyed by action** (function + arguments). `get` actions only fetch and return facts; storing is a separate step.

Decided: facts stay frozen dataclasses with plain `list` / `dict` fields. Their contents can be changed in place (which would also change snapshots sharing the same objects); by convention, stored facts are never modified. Read-only containers (`tuple`, `MappingProxyType`) or deep-copied snapshots are not planned.

Rejected:
- **Cache inside `get` actions:** one value per action, so before/after still needs copies elsewhere; hidden state outside the device; tied to one vendor module.
- **Keyed by result class:** breaks when different actions return the same class (`system.core_dumps()` and `syslog.files()` both return `list[File]`), for partial results (`interfaces.brief(name="ae*")` would overwrite `interfaces()`), for the same action with different arguments, and for `list` / `dict` results.
- **Fixed container with one field per getter:** every new getter needs a container change; getters with arguments don't fit fields.

Done: `FetchAction` / `@fetch_action` (hashable, normalized and type-checked arguments) for all `jnpr.get` actions; see `WORKLOG.md`.

- [ ] **`device.facts` store**, accepting only `FetchAction` (a plain `Action` is a type error).
  - `await device.facts.fetch(action)`: do the action, store the result under the action, return it.
  - `await device.facts.get(action, max_age=...)`: stored result if fresh enough, else fetch.
  - `device.facts[action] -> R`: stored result only, typed by `FetchAction[R]`.
  - `device.facts.time(action)`, `device.facts.snapshot()` (shallow copy of all entries), `device.facts.clear(...)`.
  - A failed fetch keeps the previous value and raises.
  - `group.facts.fetch(...)` / `group.facts[...]`: per device, in parallel, like `group.do`.
  - The placeholder `device/facts/device.py` (duplicate `Device` class name) is replaced by this.
- [ ] **More execution options:** `timeout`, `iface` in `eznet.Options` (`console` is done: `with eznet.options(console=...)`, see `WORKLOG.md`). Options are set only with the `options(...)` context manager (not as arguments of `do()` / `Fact.fetch()`), passed down through a `ContextVar`, and never part of action keys; explicit arguments of a direct `ssh.run(...)` (`timeout`) still win.
- [ ] **Vendor-specific classes stay 1:1 with device output** (lossless, easy to check against real output). Generic tables and diff work on any dataclass via `dataclasses.fields()` / `asdict()`. A vendor-neutral model (or common properties) is added only when cross-vendor comparison is needed.
- [ ] **Tables:** columns from `dataclasses.fields()`, rows from stored results, for a device or a `DeviceGroup`.
- [ ] **Diff:** `diff(before, device.facts)` compares entries with the same key: dataclasses field by field, `dict` results by key, `list` results by an identifying field (e.g. `File` by path, via a small `key` protocol on facts).
- [ ] **Open questions:**
  - Partial vs full results (`interfaces.brief(...)` vs `interfaces()`) are separate entries; merging is not planned yet.
  - Only the latest result per key, or a timestamped history.
- [ ] **Raw output store (later addition):** keep raw `| display xml` output keyed by CLI command, to re-parse after parser fixes and to replay real output in tests (see `## Junos` → tests on real Juniper equipment).

## SSH

### Features

- [ ] **Semaphores** limiting concurrent work per device: `execute_semaphore` for `run`, and `download_semaphore` / `upload_semaphore` for scp, as in the old code.
  - Check "not connected" inside the semaphore, after waiting for it, so a connection dropped while waiting is detected.
- [ ] **Connect timeout.** A device that doesn't answer makes `connect()` hang until the TCP timeout, and `disconnect()` waits on the same lock for that long.
- [ ] **Transfer timeout:** optional `timeout=` for `download` and `upload`. A stalled scp currently hangs forever.
- [ ] **Transfer options:** expose `preserve` and `recurse`, both hard-coded to `True` today.
- [ ] **Progress for silent long commands.** RUNNING logs are only checked when output arrives, so a long command that prints nothing logs nothing. This would need a timer task.

### Open decisions

- [ ] **Host key checking.** asyncssh's default (`~/.ssh/known_hosts`) is used, which refuses connections when lab devices are rebuilt and their keys change. An option is a per-device setting to turn checking off (`known_hosts=None`), with checking on by default.
  - Connections use the resolved IP, so `known_hosts` entries saved under a hostname don't match. Passing the original name as `host_key_alias` would fix that.
- [ ] **Decoding errors:** `CmdExec.stdout` / `.stderr` use `errors="ignore"`, which silently drops bytes. `errors="replace"` shows them as `�`, which makes garbled device output easier to spot. With `DEFAULT_ENCODING = "ascii"`, every non-ASCII character is affected.
- [ ] **XML parsing library:** `xml_cmd` uses `xml.etree.ElementTree` (ruff `S314` suppressed: device output is trusted, bundled expat protects against entity expansion) and `lxml_cmd` uses `lxml` with `resolve_entities=False` (ruff `S320` suppressed). Decide whether both are needed, or keep only one.
- [ ] **Console in `_Session`:** it currently uses rich directly. The old code used `stdout_received_callback` / `stderr_received_callback`, which keep the session independent of rich.
- [ ] **Empty exception messages** produce a trailing colon, e.g. `CancelledError: `. Option: leave out `: <message>` when the message is empty.
- [ ] **`CONNECTING` log label:** for an int interface, the first `CONNECTING` line shows `ssh(0)` because the IP isn't resolved yet; later lines show the IP. Option: resolve before setting `CONNECTING`, but then a failed lookup happens outside the `try`.

### Known issues

- [ ] **`device.ssh` is created once,** on first access, with one `Connection` per interface in `ips` at that moment. Interfaces added later get no connection.
- [ ] **The `async with device.ssh(iface)` exit always disconnects,** even if the interface was already connected before the block. With nested blocks on the same interface, the inner block closes the connection the outer block is still using. Fix: count how many blocks use each `Connection`.
- [ ] **`connect()` exception list** includes `asyncio.exceptions.TimeoutError`, which is the same class as `TimeoutError` since Python 3.11.

## Junos

- [ ] **Tests on real Juniper equipment.** All current tests use fakes; the Junos-specific behaviour is assumed, not verified.
  - Capture real output of failed commands (syntax error, unknown command, missing argument) and use it in `tests/test_jnpr_run.py` instead of the made-up sample.
  - Verify that the error is always on the 2nd line of stdout, and whether it comes with `\r\n` line endings.
  - Check the exit code of failed commands; parsing stdout assumes Junos returns 0 even on errors.
  - Run `connect` / `run` / `download` / `upload` end to end against a real device.
  - Keep these tests separate from unit tests: a pytest marker (e.g. `@pytest.mark.device`), skipped unless device address and credentials are given via environment variables, so CI without lab access still passes.
- [ ] **`shell_cmd` as root: root password.** `root_pass` is required but not sent (`stdin=root_pass` is commented out in old code), and a `Password:` prefix is stripped from stdout. Verify how `start shell user root` authenticates on real devices, and send the password if needed.
- [ ] **`shell_cmd` / `pfe_cmd` / `re_cmd` / `host_cmd` quoting.** `cmd` is inserted into `"..."`, and for `rsh` and `re_cmd(cli=True)` also into `'...'`. Commands containing `"` (or `'` in those cases) break the CLI command. Check how Junos CLI escapes quotes, then escape or reject such commands.
- [ ] **`shell_cmd` error detection.** Any non-empty stderr raises `CommandError`, but some shell commands write warnings to stderr and still succeed. The exit code of the shell command is ignored; check whether `start shell command` passes it through.
- [ ] **`pfe_cmd` error detection.** An error is detected by the substring `error` anywhere in the 2nd line: case-sensitive (`Error:` is missed) and prone to false positives (`GOT: no errors`). Capture real `request pfe execute` output (success, unknown command, offline FPC) and tighten the check.
- [ ] **`re_cmd` behaviour.** Verify the `request routing-engine execute` syntax for `re0`/`re1` and `routing-engine <local|other|master|backup|both>`, the output format with `both` (two REs answering), and whether errors can appear on stderr (not checked, unlike `shell_cmd`).
- [ ] **`xml_cmd` / `lxml_cmd` namespaces.** `junos:` and ` xmlns=` are removed by text replacement over the whole output, which also changes element text (`uplink junos: core` -> `uplink  core`). Alternative: parse with namespaces and strip `{namespace}` from tags and attribute names; check first that real output never uses undeclared prefixes.
- [ ] **`xml_cmd` / `lxml_cmd` / `json_cmd` errors inside output.** Command errors are probably returned as `<xnm:error>` / `<rpc-error>` elements in XML (and the matching keys in JSON), not as an `error:` line, so they are returned as a normal result. Capture real output and raise `CommandError` for them.
- [ ] **`download` / `download_tar`: list of files.** Both return `None`. Check whether the list of downloaded files can be taken from command output (`file copy`, `tar`) or from scp, and return it.
- [ ] **`download_tar` syntax.** The tar command puts the RE target last (`request routing-engine execute command "tar ..." re0`), while `re_cmd` puts it first (`request routing-engine execute re0 command "..."`). Check which is correct and reuse `re_cmd`.
- [ ] **`download_tar` with `re`.** The archive is moved with `file rename re1:<tmp> <tmp>`; check that `file rename` works across REs (`download` uses `file copy`).
- [ ] **`download_tar` file names.** Removing `*` leaves a double dot: `/var/log/*` -> `var.log..tgz`.
- [ ] **`download` / `download_tar` details.** `FILE_CMD_TIMEOUT = 300` is fixed for `file copy` / `file rename` / `tar`, and the scp download has no timeout. `tar` errors on stderr are not checked. The default temp folder `/tmp` is often small on Junos; consider `/var/tmp`. If both the download and the cleanup `file delete` fail, the delete error replaces the original one.
- [ ] **`jnpr.get` classes on real devices.** Check which commands report errors in an `<output>` element (`get.base.raise_error`), and whether `show system information` on multi-RE or virtual-chassis systems wraps `<system-information>` in `<multi-routing-engine-results>` (currently reported as `show system information: unexpected reply`).
- [ ] **`get.interfaces` level + name.** Actions send `show interfaces <level> <name>` (e.g. `show interfaces terse ge*`); samples only cover a level or a name alone. Check the order on a device, and collect `terse ge*` style outputs.
