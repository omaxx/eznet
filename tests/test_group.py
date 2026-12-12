import asyncio

import pytest

from eznet.device import Device, DeviceGroup
from eznet.device.command import command


@command
async def name_of(device: Device) -> str:
    return device.name


@command
async def wait_all(device: Device, barrier: asyncio.Barrier) -> str:
    await barrier.wait()  # passes only when all devices wait at the same time
    return device.id


@command
async def fail_on(device: Device, bad: str) -> str:
    await asyncio.sleep(0)
    if device.id == bad:
        raise RuntimeError(f"{device}: boom")
    return device.id


@command
async def hang(device: Device, cancelled: list[str]) -> str:
    try:
        await asyncio.Event().wait()
    except asyncio.CancelledError:
        cancelled.append(device.id)
        raise
    return device.id


@pytest.fixture
def group() -> DeviceGroup:
    return DeviceGroup(
        [
            Device("r1", site="lab1"),
            Device("r2", site="lab1"),
            Device("r1", site="lab2"),
            Device("core"),
        ]
    )


def test_device_id() -> None:
    assert Device("r1").id == "r1"
    assert Device("r1", site="lab1").id == "lab1.r1"
    assert str(Device("r1")) == "r1"
    assert str(Device("r1", site="lab1")) == "lab1.r1"


def test_group_getitem(group: DeviceGroup) -> None:
    assert group["lab1.r1"].site == "lab1"
    assert group["lab2.r1"].site == "lab2"
    assert group["core"].site is None
    with pytest.raises(KeyError, match="unknown device: r1"):
        group["r1"]


def test_group_iter_and_len(group: DeviceGroup) -> None:
    assert len(group) == 4
    assert [device.id for device in group] == ["lab1.r1", "lab1.r2", "lab2.r1", "core"]


def test_group_duplicate_id() -> None:
    with pytest.raises(ValueError, match=r"duplicate device id: lab1\.r1"):
        DeviceGroup([Device("r1", site="lab1"), Device("r1", site="lab1")])


def test_group_filter_by_site(group: DeviceGroup) -> None:
    lab1 = group(site="lab1")
    assert isinstance(lab1, DeviceGroup)
    assert [device.id for device in lab1] == ["lab1.r1", "lab1.r2"]
    assert lab1["lab1.r2"] is group["lab1.r2"]
    assert len(group(site="nowhere")) == 0


async def test_group_run(group: DeviceGroup) -> None:
    assert await group.run(name_of()) == {"lab1.r1": "r1", "lab1.r2": "r2", "lab2.r1": "r1", "core": "core"}


async def test_group_run_in_parallel(group: DeviceGroup) -> None:
    barrier = asyncio.Barrier(len(group))
    async with asyncio.timeout(1):
        result = await group.run(wait_all(barrier))
    assert result == {"lab1.r1": "lab1.r1", "lab1.r2": "lab1.r2", "lab2.r1": "lab2.r1", "core": "core"}


async def test_group_run_filtered(group: DeviceGroup) -> None:
    assert await group(site="lab2").run(name_of()) == {"lab2.r1": "r1"}


async def test_group_run_empty() -> None:
    assert await DeviceGroup().run(name_of()) == {}


async def test_group_run_error_is_returned(group: DeviceGroup) -> None:
    result = await group.run(fail_on("lab1.r2"))
    error = result["lab1.r2"]
    assert isinstance(error, RuntimeError)
    assert str(error) == "lab1.r2: boom"
    assert {id: value for id, value in result.items() if id != "lab1.r2"} == {
        "lab1.r1": "lab1.r1",
        "lab2.r1": "lab2.r1",
        "core": "core",
    }


async def test_group_run_filtered_with_error(group: DeviceGroup) -> None:
    result = await group(site="lab1").run(fail_on("lab1.r1"))
    assert isinstance(result["lab1.r1"], RuntimeError)
    assert result["lab1.r2"] == "lab1.r2"


async def test_group_run_cancel_cancels_all(group: DeviceGroup) -> None:
    cancelled: list[str] = []
    task = asyncio.create_task(group.run(hang(cancelled)))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert sorted(cancelled) == ["core", "lab1.r1", "lab1.r2", "lab2.r1"]
