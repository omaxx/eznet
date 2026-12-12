from eznet.device import Device
from eznet.device.drivers import SSH


def test_device_defaults() -> None:
    device = Device("r1")
    assert device.name == "r1"
    assert device.ip is None
    assert device.user_name is None
    assert device.user_pass is None
    assert device.root_pass is None


def test_device_with_params() -> None:
    device = Device(
        "r1",
        ip="10.0.0.1",
        user_name="admin",
        user_pass="secret",
        root_pass="root-secret",
    )
    assert device.ip == "10.0.0.1"
    assert device.user_name == "admin"
    assert device.user_pass == "secret"
    assert device.root_pass == "root-secret"


def test_device_equality() -> None:
    assert Device("r1", ip="10.0.0.1") == Device("r1", ip="10.0.0.1")
    assert Device("r1") != Device("r2")


def test_ssh_is_not_created_on_init() -> None:
    device = Device("r1")
    assert "ssh" not in vars(device)


def test_ssh_is_created_lazily() -> None:
    device = Device("r1")
    ssh = device.ssh
    assert isinstance(ssh, SSH)
    assert ssh.device is device
    assert "ssh" in vars(device)


def test_ssh_is_cached() -> None:
    device = Device("r1")
    assert device.ssh is device.ssh


def test_ssh_can_be_reset() -> None:
    device = Device("r1")
    ssh = device.ssh
    del device.ssh
    assert device.ssh is not ssh


def test_ssh_not_in_repr_and_eq() -> None:
    device = Device("r1")
    _ = device.ssh
    assert "ssh" not in repr(device)
    assert device == Device("r1")


def test_device_str() -> None:
    assert str(Device("r1", ip="10.0.0.1")) == "r1"
