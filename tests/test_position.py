"""Position sensor, blocked way to the dock and idle state, with simulated messages.

Run with tests/run.py.
"""

from unittest.mock import AsyncMock, Mock, patch

import pytest
from deebot_client.device import Device
from deebot_client.hardware import qnkybo
from deebot_client.models import ApiDeviceInfo, DeviceInfo
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

VACUUM = "vacuum.robot"
SENSOR = "sensor.robot_position"
PROBLEM = "binary_sensor.robot_dock_unreachable"
DOCK = {"x": 100, "y": 200, "a": 90}


class Robot:
    """A device whose answers are made up; nothing leaves the test."""

    def __init__(self, hass: HomeAssistant, freezer) -> None:
        """Initialize the robot."""
        self.hass, self.freezer = hass, freezer
        self.work, self.charging, self.asked = ("idle", "idle"), 1, []
        self.pos = {"x": 100, "y": 200, "a": 90}
        self.device: Device | None = None

    def switch_on(self) -> None:
        """Create the device, which asks for its state right away."""
        info = ApiDeviceInfo(
            {
                "did": "d1",
                "name": "n1",
                "nick": "Robot",
                "class": "qnkybo",
                "resource": "r",
                "company": "eco-ng",
                "deviceName": "Robot",
            }
        )
        self.device = Device(DeviceInfo(info, qnkybo.get_device_info()), Mock())
        self.device._execute_command = self._execute

    def _answer(self, name: str) -> dict | None:
        return {
            "getPos": {"deebotPos": self.pos, "chargePos": [DOCK]},
            "getChargeState": {"isCharging": self.charging, "mode": "slot"},
            "getWorkState": {
                "robotState": {"state": self.work[0]},
                "stationState": {"state": self.work[1]},
                "paused": 0,
            },
        }.get(name)

    async def _execute(self, command):
        self.asked.append(command.NAME)
        assert command.NAME.startswith("get"), f"sent {command.NAME}"
        if (data := self._answer(command.NAME)) is None:
            return Mock(raw_response={}, device_reached=True)
        raw = {"ret": "ok", "resp": {"body": {"code": 0, "data": data}}}
        command._handle_response(self.device.events, raw)
        return Mock(raw_response=raw, device_reached=True)

    async def say(self, name: str) -> None:
        """Push a message as the robot does by itself."""
        self.device._handle_message(
            "on" + name[3:], {"body": {"data": self._answer(name)}}
        )
        await self.hass.async_block_till_done()

    async def at(self, x: int, y: int, a: int = 0) -> None:
        """Move."""
        self.pos = {"x": x, "y": y, "a": a}
        await self.say("getPos")

    async def does(self, robot: str, station: str = "idle") -> None:
        """Change the work state."""
        self.work = (robot, station)
        self.charging = 0
        await self.say("getWorkState")

    async def wait(self, seconds: float) -> None:
        """Let time pass, second by second."""
        for _ in range(int(seconds)):
            self.freezer.tick(1)
            async_fire_time_changed(self.hass, dt_util.utcnow())
            await self.hass.async_block_till_done()


@pytest.fixture
async def robot(hass: HomeAssistant, enable_custom_integrations, freezer):
    """Set up the integration with one robot, standing in its dock."""
    robot = Robot(hass, freezer)
    yield robot
    if robot.device:
        await robot.device.teardown()


async def start(robot: Robot) -> None:
    """Set up the integration."""
    from custom_components.ecovacs.controller import EcovacsController

    robot.switch_on()

    async def initialize(self) -> None:
        self._devices.append(robot.device)

    entry = MockConfigEntry(
        domain="ecovacs",
        version=1,
        minor_version=2,
        data={"username": "u", "password": "p", "country": "IT", "device_id": "X"},
    )
    entry.add_to_hass(robot.hass)
    with (
        patch.object(EcovacsController, "initialize", initialize),
        patch(
            "custom_components.ecovacs.controller.AccountAuthenticator",
            return_value=Mock(teardown=AsyncMock()),
        ),
    ):
        assert await robot.hass.config_entries.async_setup(entry.entry_id)
        await robot.hass.async_block_till_done()


async def test_position(hass: HomeAssistant, robot: Robot) -> None:
    """Attributes follow, the state changes rarely, writes are limited."""
    await start(robot)
    state = hass.states.get(SENSOR)
    assert state.state == "at_dock"
    assert {k: state.attributes[k] for k in ("x", "y", "heading")} == {
        "x": 100,
        "y": 200,
        "heading": 90,
    }
    assert (state.attributes["dock_x"], state.attributes["dock_y"]) == (100, 200)
    assert state.attributes["dock_heading"] == 90
    assert {"x", "y", "heading", "dock_x", "dock_y", "dock_heading"} <= (
        state.state_info["unrecorded_attributes"]
    )

    await robot.does("cleaning")
    await robot.wait(3)
    writes = []
    hass.bus.async_listen(
        "state_changed",
        lambda e: (
            writes.append(e.data["new_state"])
            if e.data["entity_id"] == SENSOR
            else None
        ),
    )
    for i in range(1, 21):  # 20 seconds, 5 messages a second
        for k in range(5):
            await robot.at(100 + 100 * i + 20 * k, 200, k)
        await robot.wait(1)
    assert 9 <= len(writes) <= 12
    assert {s.state for s in writes} == {"at_dock", "away"}
    assert [s.state for s in writes] == sorted(s.state for s in writes)

    await robot.wait(3)
    assert hass.states.get(SENSOR).attributes["x"] == 2180  # the last one counts
    writes.clear()
    for i in range(30):  # stands still, with noise
        await robot.at(2180 + i % 3, 200, 4 + i % 2)
        await robot.wait(1)
    assert not writes


async def test_position_without_dock(hass: HomeAssistant, robot: Robot) -> None:
    """An invalid dock position is left out, the last known one stays."""
    await start(robot)
    await robot.wait(3)
    robot.device._handle_message(
        "onPos",
        {
            "body": {
                "data": {
                    "deebotPos": {"x": 3000, "y": 0, "a": 1},
                    "chargePos": [{"x": 0, "y": 0, "a": 0, "invalid": 1}],
                }
            }
        },
    )
    await hass.async_block_till_done()
    state = hass.states.get(SENSOR)
    assert (state.state, state.attributes["x"], state.attributes["dock_x"]) == (
        "away",
        3000,
        100,
    )


async def test_way_home(hass: HomeAssistant, robot: Robot) -> None:
    """A slow way home is fine, a blocked one is reported and cleared."""
    await start(robot)
    assert hass.states.get(PROBLEM).state == "off"
    await robot.does("cleaning")
    await robot.at(9100, 200)
    await robot.wait(400)  # standing still while cleaning is no problem
    assert hass.states.get(PROBLEM).state == "off"

    await robot.does("cleaning", "goCharging")
    assert hass.states.get(VACUUM).state == "returning"
    for i in range(1, 6):  # 1 m closer every 170 s
        await robot.wait(170)
        await robot.at(9100 - 1000 * i, 200)
    assert hass.states.get(PROBLEM).state == "off"

    for _ in range(17):  # moves about, but gets no closer
        await robot.wait(10)
        await robot.at(4100, 1000 * (_ % 2))
    assert hass.states.get(PROBLEM).state == "off"
    await robot.wait(11)
    assert hass.states.get(PROBLEM).state == "on"

    await robot.at(3000, 200)
    assert hass.states.get(PROBLEM).state == "off"  # found a way
    await robot.wait(181)
    assert hass.states.get(PROBLEM).state == "on"
    await robot.does("idle", "drying")
    assert hass.states.get(VACUUM).state == "docked"
    assert hass.states.get(PROBLEM).state == "off"
    await robot.wait(400)
    assert hass.states.get(PROBLEM).state == "off"


async def test_missed_messages(hass: HomeAssistant, robot: Robot) -> None:
    """The position is asked for before a problem is reported."""
    await start(robot)
    await robot.does("cleaning")
    await robot.at(9100, 200)
    await robot.does("cleaning", "goCharging")
    robot.pos = {"x": 5000, "y": 200, "a": 0}  # moved, but nothing arrived
    await robot.wait(200)
    assert hass.states.get(PROBLEM).state == "off"


async def test_gives_up(hass: HomeAssistant, robot: Robot) -> None:
    """A robot that gives up is idle, and still could not get home."""
    await start(robot)
    await robot.does("cleaning")
    await robot.at(9100, 200)
    await robot.does("cleaning", "goCharging")
    robot.work = ("idle", "idle")
    await robot.wait(62)
    assert hass.states.get(VACUUM).state == "idle"
    assert hass.states.get(PROBLEM).state == "off"
    await robot.wait(130)
    assert hass.states.get(PROBLEM).state == "on"
    await robot.does("cleaning")
    assert hass.states.get(VACUUM).state == "cleaning"
    assert hass.states.get(PROBLEM).state == "off"


async def test_idle_after_start(hass: HomeAssistant, robot: Robot) -> None:
    """Idle away from the dock, found out after a start of Home Assistant."""
    robot.pos, robot.charging = {"x": 100, "y": 9000, "a": 0}, 0
    await start(robot)
    assert hass.states.get(VACUUM).state == "unknown"
    await robot.wait(62)
    assert hass.states.get(VACUUM).state == "idle"
    asked = len(robot.asked)
    await robot.wait(600)
    assert len(robot.asked) == asked  # asked once, not again and again


@pytest.mark.parametrize(
    ("work", "charging", "expected"),
    [
        (("idle", "idle"), 1, "docked"),
        (("cleaning", "idle"), 0, "cleaning"),
        (("something", "new"), 0, "unknown"),
    ],
)
async def test_not_idle(
    hass: HomeAssistant, robot: Robot, work, charging, expected
) -> None:
    """Idle is reported only when both answers say so."""
    robot.pos, robot.work, robot.charging = (
        {"x": 100, "y": 9000, "a": 0},
        work,
        charging,
    )
    await start(robot)
    await robot.wait(62)
    assert hass.states.get(VACUUM).state == expected


async def test_unload(hass: HomeAssistant, robot: Robot) -> None:
    """No timer survives."""
    await start(robot)
    await robot.does("cleaning", "goCharging")
    await robot.at(9100, 200)
    entry = hass.config_entries.async_entries("ecovacs")[0]
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
