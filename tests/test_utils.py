import sys
from pathlib import Path

import pytest

from eznet.utils import read

DATA = {"devices": [{"name": "r1", "ip": ["10.0.0.1"]}, {"name": "r2"}]}


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("data.yaml", "devices:\n  - name: r1\n    ip: [10.0.0.1]\n  - name: r2\n"),
        ("data.yml", "devices:\n  - name: r1\n    ip: [10.0.0.1]\n  - name: r2\n"),
        ("data.json", '{"devices": [{"name": "r1", "ip": ["10.0.0.1"]}, {"name": "r2"}]}'),
        ("data.jsonnet", "local d(name) = { name: name }; { devices: [d('r1') + { ip: ['10.0.0.1'] }, d('r2')] }"),
    ],
)
def test_read(tmp_path: Path, name: str, text: str) -> None:
    path = tmp_path / name
    path.write_text(text)
    assert read(path) == DATA
    assert read(str(path)) == DATA


def test_read_jsonnet_import(tmp_path: Path) -> None:
    (tmp_path / "routers.libsonnet").write_text("[{ name: 'r1', ip: ['10.0.0.1'] }, { name: 'r2' }]")
    path = tmp_path / "data.jsonnet"
    path.write_text("{ devices: import 'routers.libsonnet' }")
    assert read(path) == DATA


def test_read_jsonnet_not_installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "_jsonnet", None)  # makes `import _jsonnet` raise ImportError
    path = tmp_path / "data.jsonnet"
    path.write_text("{}")
    with pytest.raises(ModuleNotFoundError, match=r"install eznet\[jsonnet\]") as exc_info:
        read(path)
    assert isinstance(exc_info.value.__cause__, ImportError)


def test_read_unknown_suffix(tmp_path: Path) -> None:
    path = tmp_path / "data.toml"
    path.write_text("")
    with pytest.raises(ValueError, match="unknown file format"):
        read(path)


@pytest.mark.parametrize(("name", "text"), [("data.yaml", "- name: r1\n"), ("data.json", "[]"), ("data.yaml", "")])
def test_read_not_a_mapping(tmp_path: Path, name: str, text: str) -> None:
    path = tmp_path / name
    path.write_text(text)
    with pytest.raises(TypeError, match="expected a mapping"):
        read(path)
