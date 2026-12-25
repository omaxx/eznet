import json
import re
from pathlib import Path

import pytest
from mashumaro.exceptions import ExtraKeysError, InvalidFieldValue

from eznet import Topology
from eznet.device import Device, DeviceGroup

YAML = """\
devices:
  - name: r1
    ip:
      - 192.168.0.1
      - 10.0.0.1
  - name: r2
    ip:
      fxp0: 192.168.0.2
      lo0: 10.0.0.2
  - name: r3
    ip: 10.0.0.3
    site: lab
"""

DATA = {
    "devices": [
        {"name": "r1", "ip": ["192.168.0.1", "10.0.0.1"]},
        {"name": "r2", "ip": {"fxp0": "192.168.0.2", "lo0": "10.0.0.2"}},
        {"name": "r3", "ip": "10.0.0.3", "site": "lab"},
    ]
}

JSONNET = """\
local router(name, ip) = { name: name, ip: ip };
{
  devices: [
    router('r1', ['192.168.0.1', '10.0.0.1']),
    router('r2', { fxp0: '192.168.0.2', lo0: '10.0.0.2' }),
    router('r3', '10.0.0.3') + { site: 'lab' },
  ],
}
"""


def check(topology: Topology) -> None:
    assert isinstance(topology.devices, DeviceGroup)
    assert [device.id for device in topology.devices] == ["r1", "r2", "lab.r3"]
    assert topology.devices["r1"].ips == {0: "192.168.0.1", 1: "10.0.0.1"}
    assert topology.devices["r2"].ips == {"fxp0": "192.168.0.2", "lo0": "10.0.0.2"}
    assert topology.devices["lab.r3"].ips == {0: "10.0.0.3"}


def test_from_dict() -> None:
    check(Topology.from_dict(DATA))


@pytest.mark.parametrize("suffix", [".yaml", ".yml"])
def test_load_yaml(tmp_path: Path, suffix: str) -> None:
    path = tmp_path / f"topology{suffix}"
    path.write_text(YAML)
    check(Topology.load(path))


def test_load_json(tmp_path: Path) -> None:
    path = tmp_path / "topology.json"
    path.write_text(json.dumps(DATA))
    check(Topology.load(str(path)))


def test_load_jsonnet(tmp_path: Path) -> None:
    path = tmp_path / "topology.jsonnet"
    path.write_text(JSONNET)
    check(Topology.load(path))


def test_empty() -> None:
    assert len(Topology.from_dict({}).devices) == 0
    assert len(Topology().devices) == 0


def test_scalars_converted_to_str() -> None:
    device = Topology.from_dict({"devices": [{"name": 123, "user_pass": 1234}]}).devices["123"]
    assert device == Device("123", user_pass="1234")


def test_extra_topology_key() -> None:
    with pytest.raises(ExtraKeysError, match="bogus"):
        Topology.from_dict({"bogus": 1})


@pytest.mark.parametrize(
    ("devices", "cause", "match"),
    [
        ({"name": "r1"}, TypeError, "devices: expected list"),
        ([{"name": "r1", "bogus": 1}], ExtraKeysError, "bogus"),
        ([{"name": "r1", "ips": {0: "x"}}], ExtraKeysError, "ips"),
        ([{"ip": "10.0.0.1"}], LookupError, "name"),
        ([{"name": "r1", "ip": 5}], TypeError, "r1: ip: expected"),
        ([{"name": "r1", "ip": [1]}], TypeError, "r1: ip: expected"),
        ([{"name": "r1", "ip": {"fxp0": ["10.0.0.1"]}}], TypeError, "r1: ip: expected"),
        ([{"name": "r1"}, {"name": "r1"}], ValueError, "duplicate device id: r1"),
    ],
)
def test_invalid_devices(devices: object, cause: type[Exception], match: str) -> None:
    with pytest.raises(InvalidFieldValue, match="devices") as exc_info:
        Topology.from_dict({"devices": devices})
    # mashumaro wraps the original error without `from`: it is kept as __context__
    assert isinstance(exc_info.value.__context__, cause)
    assert re.search(match, str(exc_info.value.__context__))
