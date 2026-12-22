"""Tests of the connection, the alarm and the entities with a simulated dock."""

import asyncio
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .conftest import Advertise, settle, wait_until
from .dock import SimulatedDock

INTERNAL = "sensor.livia_ukko_internal_temperature"
AMBIENT = "sensor.livia_ukko_ambient_temperature"
DOCK_BATTERY = "sensor.livia_ukko_dock_battery"
PROBE_BATTERY = "sensor.livia_ukko_probe_battery"
ACTIVE = "binary_sensor.livia_ukko_alarm"
INTERRUPTED = "binary_sensor.livia_ukko_alarm_interrupted"
CONNECTED = "binary_sensor.livia_ukko_connected"
TARGET = "number.livia_ukko_target_temperature"
REPEAT = "number.livia_ukko_alarm_repeat"
ALARM = "switch.livia_ukko_target_alarm"
BUZZER = "switch.livia_ukko_buzzer"
EXCLUSIVE = "switch.livia_ukko_exclusive_control_enables_alarm"
SILENCE = "button.livia_ukko_silence_alarm"
UNIT = "select.livia_ukko_display_unit"

CLEAR = "2201000000000022"
TARGET_50 = "2201017a00000022"
TARGET_60 = "2201018c00000022"
BUZZER_ON = "2801010000000028"
BUZZER_OFF = "2801000000000028"
SILENCE_BUZZER = "2500000000000025"

ARM_50 = [CLEAR, BUZZER_OFF, TARGET_50, BUZZER_ON]

pytestmark = pytest.mark.usefixtures("entry")


def _state(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state.state


async def _call(hass: HomeAssistant, entity_id: str, service: str, **data: Any) -> None:
    await hass.services.async_call(
        entity_id.split(".", maxsplit=1)[0],
        service,
        {"entity_id": entity_id, **data},
        blocking=True,
    )


async def _connect(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> list[str]:
    """Switch the dock on, and return what was sent after the setup."""
    dock.take_written()
    advertise()
    # Without exclusive control, it also counts as connected between two readings
    await wait_until(lambda: dock.is_connected and _state(hass, CONNECTED) == STATE_ON)
    await settle()
    written = dock.take_written()
    # The setup ends with the last slot
    return written[written.index("2208000000000022") + 1 :]


async def _enable_alarm(hass: HomeAssistant, target: float = 50) -> None:
    await _call(hass, TARGET, "set_value", value=target)
    await _call(hass, ALARM, "turn_on")


async def _written(dock: SimulatedDock) -> list[str]:
    await settle()
    return dock.take_written()


async def test_not_connected(hass: HomeAssistant) -> None:
    """Test that the settings are available while the dock is off."""
    for entity_id in (INTERNAL, AMBIENT, DOCK_BATTERY, PROBE_BATTERY):
        assert _state(hass, entity_id) == STATE_UNAVAILABLE
    assert _state(hass, CONNECTED) == STATE_OFF
    assert _state(hass, ACTIVE) == STATE_OFF
    assert _state(hass, INTERRUPTED) == STATE_OFF
    assert _state(hass, TARGET) == "70.0"
    assert _state(hass, REPEAT) == "5"
    assert _state(hass, ALARM) == STATE_OFF
    assert _state(hass, BUZZER) == STATE_ON
    assert _state(hass, EXCLUSIVE) == STATE_ON
    assert _state(hass, UNIT) == "celsius"


async def test_readings(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test the sensors."""
    assert await _connect(hass, dock, advertise) == []
    assert _state(hass, INTERNAL) == STATE_UNKNOWN
    dock.measure(29.9, 25.1)
    assert _state(hass, INTERNAL) == "29.9"
    assert _state(hass, AMBIENT) == "25.1"
    assert _state(hass, DOCK_BATTERY) == "90"
    assert _state(hass, PROBE_BATTERY) == "80"
    dock.measure(None, 25.1)
    assert _state(hass, INTERNAL) == STATE_UNKNOWN
    assert _state(hass, AMBIENT) == "25.1"


async def test_connects_again(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test a dock that is switched off and on, with the same advertisement."""
    for connections in range(1, 4):
        await _connect(hass, dock, advertise)
        assert dock.connections == connections
        dock.measure(30)
        dock.lose_connection()
        await wait_until(lambda: _state(hass, CONNECTED) == STATE_OFF)
        assert _state(hass, INTERNAL) == STATE_UNAVAILABLE


async def test_retries_after_failures(
    hass: HomeAssistant,
    dock: SimulatedDock,
    advertise: Advertise,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that failures are only logged once in a row."""
    dock.fail_to_connect = True
    for _ in range(3):
        advertise()
        await settle()
    assert dock.connections == 0
    warnings = [
        record
        for record in caplog.records
        if record.levelname == "WARNING" and "trying again" in record.message
    ]
    assert len(warnings) == 1

    dock.fail_to_connect = False
    await _connect(hass, dock, advertise)
    assert dock.connections == 1


async def test_missing_characteristics(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that outdated services are read again."""
    characteristics, dock.characteristics = dock.characteristics, set()
    advertise()
    await wait_until(lambda: dock.cache_cleared and not dock.is_connected)
    assert _state(hass, CONNECTED) == STATE_OFF
    dock.characteristics = characteristics
    await _connect(hass, dock, advertise)


async def test_alarm_is_raised_and_silenced(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that silencing keeps the target on the dock."""
    await _enable_alarm(hass)
    assert await _connect(hass, dock, advertise) == ARM_50
    dock.measure(49.9)
    assert _state(hass, ACTIVE) == STATE_OFF
    dock.measure(50)
    assert _state(hass, ACTIVE) == STATE_ON
    assert dock.sounding
    assert dock.take_written() == []

    await _call(hass, SILENCE, "press")
    assert _state(hass, ACTIVE) == STATE_OFF
    assert await _written(dock) == [SILENCE_BUZZER, BUZZER_OFF]
    assert not dock.sounding
    assert dock.target == 122

    # Jitter does not raise it again, on neither side
    for temperature in (49.4, 50.2, 49.1, 50):
        dock.measure(temperature)
    assert _state(hass, ACTIVE) == STATE_OFF
    assert not dock.sounding
    assert dock.take_written() == []

    # Cooling down does
    dock.measure(45)
    assert await _written(dock) == ARM_50
    dock.measure(50)
    assert _state(hass, ACTIVE) == STATE_ON
    assert dock.sounding


async def test_button_of_the_dock(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that the alarm is also silenced here."""
    await _enable_alarm(hass)
    await _connect(hass, dock, advertise)
    dock.measure(50)
    assert _state(hass, ACTIVE) == STATE_ON
    dock.press_button()
    assert _state(hass, ACTIVE) == STATE_OFF
    assert await _written(dock) == [SILENCE_BUZZER, BUZZER_OFF]


async def test_repeats(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that the alarm and the buzzer repeat."""
    await _enable_alarm(hass)
    await _call(hass, REPEAT, "set_value", value=10)
    await _connect(hass, dock, advertise)
    with patch("custom_components.livia_ukko.device.monotonic") as clock:
        clock.return_value = 1000.0
        dock.measure(50)
        await _call(hass, SILENCE, "press")
        await _written(dock)
        clock.return_value += 599
        dock.measure(51)
        assert _state(hass, ACTIVE) == STATE_OFF
        clock.return_value += 1
        dock.measure(51)
        assert _state(hass, ACTIVE) == STATE_ON
    assert await _written(dock) == ARM_50
    assert dock.sounding


async def test_alarm_without_buzzer(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that the dock shows the target, but stays quiet."""
    await _enable_alarm(hass)
    await _call(hass, BUZZER, "turn_off")
    assert await _connect(hass, dock, advertise) == [
        CLEAR,
        BUZZER_OFF,
        TARGET_50,
        BUZZER_OFF,
    ]
    dock.measure(50)
    assert _state(hass, ACTIVE) == STATE_ON
    assert not dock.sounding
    assert dock.target == 122
    await _call(hass, SILENCE, "press")
    assert _state(hass, ACTIVE) == STATE_OFF


async def test_buzzer_disabled_while_sounding(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that this stops the buzzer, but does not silence the alarm."""
    await _enable_alarm(hass)
    await _connect(hass, dock, advertise)
    dock.measure(50)
    await _call(hass, BUZZER, "turn_off")
    assert await _written(dock) == [TARGET_50, SILENCE_BUZZER, BUZZER_OFF]
    assert not dock.sounding
    assert _state(hass, ACTIVE) == STATE_ON


async def test_silence_survives_reconnection(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test silencing while the dock is out of range."""
    await _enable_alarm(hass)
    await _connect(hass, dock, advertise)
    dock.measure(50)
    dock.lose_connection()
    await wait_until(lambda: _state(hass, CONNECTED) == STATE_OFF)
    assert _state(hass, ACTIVE) == STATE_ON
    await _call(hass, SILENCE, "press")

    assert await _connect(hass, dock, advertise) == [
        TARGET_50,
        SILENCE_BUZZER,
        BUZZER_OFF,
    ]
    dock.measure(50)
    assert _state(hass, ACTIVE) == STATE_OFF
    assert not dock.sounding
    assert dock.target == 122


async def test_changed_target(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that a higher target stops the buzzer, and arms the alarm again."""
    await _enable_alarm(hass)
    await _connect(hass, dock, advertise)
    dock.measure(50)
    await _call(hass, TARGET, "set_value", value=60)
    assert await _written(dock) == [CLEAR, BUZZER_OFF, TARGET_60, BUZZER_ON]
    assert _state(hass, ACTIVE) == STATE_OFF
    assert not dock.sounding


async def test_disabled_alarm(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that disabling the alarm clears the target."""
    await _enable_alarm(hass)
    await _connect(hass, dock, advertise)
    dock.measure(50)
    await _call(hass, ALARM, "turn_off")
    assert await _written(dock) == [CLEAR, BUZZER_OFF]
    assert _state(hass, ACTIVE) == STATE_OFF
    assert dock.target is None
    assert not dock.sounding
    # The target is only sent with the alarm
    await _call(hass, TARGET, "set_value", value=40)
    assert await _written(dock) == []


async def test_display_unit(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test the unit of the display."""
    await _connect(hass, dock, advertise)
    assert dock.unit == 0
    await _call(hass, UNIT, "select_option", option="fahrenheit")
    await _written(dock)
    assert dock.unit == 1


async def test_interrupted_alarm(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test the warning if the connection is lost before the target is reached."""
    await _enable_alarm(hass)
    await _connect(hass, dock, advertise)
    dock.measure(30)
    dock.lose_connection()
    await wait_until(lambda: _state(hass, CONNECTED) == STATE_OFF)
    assert _state(hass, INTERRUPTED) == STATE_OFF
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()
    assert _state(hass, INTERRUPTED) == STATE_ON

    await _connect(hass, dock, advertise)
    assert _state(hass, INTERRUPTED) == STATE_OFF


async def test_not_interrupted_after_the_target(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that switching the dock off after cooking is not reported."""
    await _enable_alarm(hass)
    await _connect(hass, dock, advertise)
    dock.measure(50)
    await _call(hass, SILENCE, "press")
    dock.measure(20)
    dock.lose_connection()
    await wait_until(lambda: _state(hass, CONNECTED) == STATE_OFF)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()
    assert _state(hass, INTERRUPTED) == STATE_OFF


async def _share(hass: HomeAssistant) -> None:
    await _call(hass, EXCLUSIVE, "turn_off")


async def _read(
    dock: SimulatedDock, advertise: Advertise, internal: float
) -> list[str]:
    """Wait for a connection that only lasts for one reading.

    Returns what was sent after the setup.
    """
    connections = dock.connections
    dock.take_written()
    async with asyncio.timeout(5):
        while dock.connections == connections:
            advertise()
            await asyncio.sleep(0.005)
    await settle()
    dock.measure(internal)
    await wait_until(lambda: not dock.is_connected)
    written = dock.take_written()
    assert CLEAR not in written[: written.index("2208000000000022")]
    return written[written.index("2208000000000022") + 1 :]


async def test_shared_readings(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that the dock is free between two readings."""
    await _share(hass)
    with patch("custom_components.livia_ukko.device.READ_INTERVAL", 0.05):
        for temperature in (30, 31):
            assert await _read(dock, advertise, temperature) == []
            assert _state(hass, INTERNAL) == str(float(temperature))
            assert _state(hass, DOCK_BATTERY) == "90"
            assert _state(hass, CONNECTED) == STATE_ON

    # Another app is connected, or the dock is off
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=149))
    await hass.async_block_till_done()
    assert _state(hass, INTERNAL) == "31.0"
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=151))
    await hass.async_block_till_done()
    assert _state(hass, INTERNAL) == STATE_UNAVAILABLE
    assert _state(hass, CONNECTED) == STATE_OFF


async def test_shared_does_not_connect_to_a_dock_in_use(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test an advertisement from before another app connected."""
    await _share(hass)
    with patch("custom_components.livia_ukko.device.READ_INTERVAL", 0.05):
        await _read(dock, advertise, 30)
        advertise()
        # The other app connects now, so there are no more advertisements
        await asyncio.sleep(0.15)
        assert dock.connections == 1
        await _read(dock, advertise, 30)


async def test_shared_controls(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that the alarm cannot be used, and the target of the dock is not changed."""
    await _share(hass)
    for entity_id in (ALARM, SILENCE):
        assert _state(hass, entity_id) == STATE_UNAVAILABLE
    assert _state(hass, UNIT) == "celsius"

    dock.target = 140
    await _call(hass, ALARM, "turn_on")
    await _call(hass, UNIT, "select_option", option="fahrenheit")
    assert await _read(dock, advertise, 80) == []
    assert dock.unit == 1
    assert dock.target == 140
    assert _state(hass, ACTIVE) == STATE_OFF

    await _call(hass, EXCLUSIVE, "turn_on")
    assert _state(hass, ALARM) == STATE_OFF
    assert _state(hass, TARGET) == "70.0"


async def test_shared_settings_are_applied_later(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test changing the settings of the alarm without exclusive control."""
    await _enable_alarm(hass, 60)
    await _share(hass)
    await _call(hass, TARGET, "set_value", value=50)
    await _call(hass, BUZZER, "turn_off")
    await _call(hass, REPEAT, "set_value", value=10)
    assert _state(hass, TARGET) == "50.0"
    dock.target = 140
    assert await _read(dock, advertise, 30) == []
    assert dock.target == 140

    await _call(hass, BUZZER, "turn_on")
    await _call(hass, EXCLUSIVE, "turn_on")
    await wait_until(lambda: dock.is_connected)
    assert (await _written(dock))[-4:] == ARM_50
    assert _state(hass, ALARM) == STATE_ON


async def test_exclusive_control_while_waiting_for_the_dock(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test turning it on after the delay, but before the dock was seen again."""
    await _share(hass)
    with patch("custom_components.livia_ukko.device.READ_INTERVAL", 0.01):
        await _read(dock, advertise, 30)
        await asyncio.sleep(0.05)
    assert dock.connections == 1
    await _call(hass, EXCLUSIVE, "turn_on")
    await wait_until(lambda: dock.connections == 2)


async def test_exclusive_control_at_the_end_of_a_reading(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test turning it on while the connection is being closed."""
    await _share(hass)
    await _connect(hass, dock, advertise)
    dock.measure(30)
    await _call(hass, EXCLUSIVE, "turn_on")
    await wait_until(lambda: dock.connections == 2)
    await settle()
    dock.measure(31)
    await settle()
    assert dock.is_connected


async def test_exclusive_control_of_a_dock_in_use(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that a failed attempt is followed by waiting for the other app."""
    await _enable_alarm(hass)
    await _share(hass)
    await _read(dock, advertise, 30)
    dock.fail_to_connect = True
    await _call(hass, EXCLUSIVE, "turn_on")
    await settle()
    dock.fail_to_connect = False
    await settle()
    assert dock.connections == 1
    assert await _connect(hass, dock, advertise) == ARM_50


async def test_shared_settings_without_alarm(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that a changed target is sent with the alarm."""
    await _share(hass)
    await _call(hass, TARGET, "set_value", value=50)
    await _call(hass, EXCLUSIVE, "turn_on")
    assert await _connect(hass, dock, advertise) == []
    await _call(hass, ALARM, "turn_on")
    assert await _written(dock) == ARM_50


async def test_shared_changes_do_not_wait(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that a change ends the time between two readings."""
    await _share(hass)
    await _read(dock, advertise, 30)
    await _call(hass, UNIT, "select_option", option="fahrenheit")
    await _read(dock, advertise, 30)
    assert dock.unit == 1


async def test_turning_exclusive_control_off_and_on(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that this leaves the alarm to the dock, and restores it afterwards."""
    await _enable_alarm(hass)
    await _connect(hass, dock, advertise)
    await _share(hass)
    assert _state(hass, ALARM) == STATE_UNAVAILABLE
    with patch("custom_components.livia_ukko.device.READ_INTERVAL", 0.05):
        dock.measure(30)
        await wait_until(lambda: not dock.is_connected)
        assert dock.target == 122
        assert dock.buzzer_enabled
        assert await _read(dock, advertise, 50) == []
    assert dock.sounding
    assert _state(hass, ACTIVE) == STATE_OFF
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()
    assert _state(hass, INTERRUPTED) == STATE_OFF

    dock.target = 140
    await _call(hass, EXCLUSIVE, "turn_on")
    # Without waiting for an advertisement
    await wait_until(lambda: dock.connections == 3)
    await settle()
    dock.measure(30)
    dock.measure(31)
    await settle()
    assert dock.is_connected
    assert _state(hass, ALARM) == STATE_ON
    assert dock.target == 122
    dock.measure(50)
    assert _state(hass, ACTIVE) == STATE_ON


async def test_turning_exclusive_control_off_without_connection(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that this does not clear the target later."""
    dock.target = 140
    await _enable_alarm(hass)
    await _call(hass, ALARM, "turn_off")
    await _share(hass)
    assert await _read(dock, advertise, 30) == []
    assert dock.target == 140


async def test_turning_exclusive_control_off_after_silencing(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that the dock sounds its buzzer when the target is reached again."""
    await _enable_alarm(hass)
    await _connect(hass, dock, advertise)
    dock.measure(50)
    await _call(hass, SILENCE, "press")
    assert await _written(dock) == [SILENCE_BUZZER, BUZZER_OFF]
    await _share(hass)
    assert await _written(dock) == [BUZZER_ON, SILENCE_BUZZER]
    assert not dock.sounding
    dock.measure(50)
    await wait_until(lambda: not dock.is_connected)
    assert not dock.sounding
    assert dock.target == 122

    dock.measure(45)
    dock.measure(50)
    assert dock.sounding


async def test_turning_exclusive_control_off_without_buzzer(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that the buzzer stays off if the user does not want it."""
    await _enable_alarm(hass)
    await _call(hass, BUZZER, "turn_off")
    await _connect(hass, dock, advertise)
    dock.measure(50)
    await _call(hass, SILENCE, "press")
    await _share(hass)
    assert await _written(dock) == []
    assert not dock.buzzer_enabled


async def test_released_alarm_survives_a_restart(
    hass: HomeAssistant,
    dock: SimulatedDock,
    advertise: Advertise,
    entry: MockConfigEntry,
) -> None:
    """Test that the alarm is only restored with exclusive control."""
    await _enable_alarm(hass)
    await _share(hass)
    assert await hass.config_entries.async_reload(entry.entry_id)
    dock.target = 140
    assert await _read(dock, advertise, 50) == []
    assert _state(hass, ACTIVE) == STATE_OFF
    assert dock.target == 140
    await _call(hass, EXCLUSIVE, "turn_on")
    assert _state(hass, ALARM) == STATE_ON


async def test_exclusive_control_during_a_reading(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that the connection is kept if it is turned on just then."""
    await _share(hass)
    dock.target = 140
    await _connect(hass, dock, advertise)
    await _call(hass, EXCLUSIVE, "turn_on")
    dock.measure(30)
    await settle()
    assert dock.is_connected
    assert dock.target == 140


async def test_target_of_another_app(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that the dock keeps its target and buzzer, unless there is an alarm here."""
    dock.target = 122
    dock.buzzer_enabled = True
    assert await _connect(hass, dock, advertise) == []
    assert dock.target == 122
    dock.measure(50)
    assert dock.sounding
    assert _state(hass, ACTIVE) == STATE_OFF

    await _enable_alarm(hass, 60)
    await settle()
    assert dock.target == 140


async def test_disabled_alarm_without_connection(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that the target is cleared later, but only once."""
    await _enable_alarm(hass)
    await _connect(hass, dock, advertise)
    dock.lose_connection()
    await wait_until(lambda: _state(hass, CONNECTED) == STATE_OFF)
    await _call(hass, ALARM, "turn_off")
    assert await _connect(hass, dock, advertise) == [CLEAR, BUZZER_OFF]
    dock.lose_connection()
    await wait_until(lambda: _state(hass, CONNECTED) == STATE_OFF)
    assert await _connect(hass, dock, advertise) == []


async def test_settings_of_another_version(
    hass: HomeAssistant, entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """Test that unknown settings are ignored."""
    await _call(hass, TARGET, "set_value", value=50)
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass_storage[f"livia_ukko.{entry.entry_id}"]["data"]["connection"] = False
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, TARGET) == "50.0"


async def test_settings_are_kept(
    hass: HomeAssistant,
    dock: SimulatedDock,
    advertise: Advertise,
    entry: MockConfigEntry,
) -> None:
    """Test reloading, which also disconnects."""
    await _enable_alarm(hass, 62.5)
    await _call(hass, REPEAT, "set_value", value=0)
    await _connect(hass, dock, advertise)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not dock.is_connected

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, TARGET) == "62.5"
    assert _state(hass, REPEAT) == "0"
    assert _state(hass, ALARM) == STATE_ON


async def test_removed(
    hass: HomeAssistant, entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """Test that the settings are removed with the device."""
    await _enable_alarm(hass)
    key = f"livia_ukko.{entry.entry_id}"
    assert hass_storage[key]["data"]["target"] == 50
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert key not in hass_storage


async def test_disconnects_when_home_assistant_stops(
    hass: HomeAssistant, dock: SimulatedDock, advertise: Advertise
) -> None:
    """Test that another app can connect to the dock afterwards."""
    await _connect(hass, dock, advertise)
    hass.bus.async_fire("homeassistant_stop")
    await wait_until(lambda: not dock.is_connected)


async def test_diagnostics(
    hass: HomeAssistant,
    dock: SimulatedDock,
    advertise: Advertise,
    entry: MockConfigEntry,
) -> None:
    """Test that the diagnostics do not contain the address."""
    from custom_components.livia_ukko.diagnostics import (  # noqa: PLC0415
        async_get_config_entry_diagnostics,
    )

    await _connect(hass, dock, advertise)
    dock.measure(29.9, None)
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["temperatures"] == {"internal": 29.9, "ambient": None}
    assert diagnostics["battery_levels"] == {"dock": 90, "probe": 80}
    assert entry.data["address"] not in str(diagnostics)
