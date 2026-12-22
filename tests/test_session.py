"""Tests of a single connection."""

import asyncio
from collections.abc import Awaitable, Callable
from unittest.mock import patch

from bleak.exc import BleakError
import pytest

from custom_components.livia_ukko import protocol
from custom_components.livia_ukko.protocol import BatteryLevels, Temperatures
from custom_components.livia_ukko.session import DockError, DockSession

from .dock import SimulatedDock

SESSION = "custom_components.livia_ukko.session"


class _Listener:
    def __init__(self) -> None:
        self.ready = asyncio.Event()
        self.temperatures: list[Temperatures] = []
        self.battery_levels: list[BatteryLevels] = []
        self.silenced = 0

    def on_ready(self) -> None:
        self.ready.set()

    def on_temperatures(self, temperatures: Temperatures) -> None:
        self.temperatures.append(temperatures)

    def on_battery_levels(self, levels: BatteryLevels) -> None:
        self.battery_levels.append(levels)

    def on_buzzer_silenced(self) -> None:
        self.silenced += 1


async def _run(
    test: Callable[[SimulatedDock, DockSession, _Listener], Awaitable[None]],
    *,
    dock: SimulatedDock | None = None,
    keep_target: bool = False,
    **timing: float,
) -> SimulatedDock:
    """Run the test while the session is connected, then lose the connection."""
    dock = dock or SimulatedDock()
    listener = _Listener()
    session = DockSession(dock, listener)
    dock.connect(lambda _: session.close())
    values = {"SUBSCRIBE_DELAY": 0, "COMMAND_DELAY": 0, **timing}
    with patch.multiple(SESSION, **values):
        async with asyncio.timeout(5), asyncio.TaskGroup() as group:
            group.create_task(session.run(celsius=True, keep_target=keep_target))
            await listener.ready.wait()
            await test(dock, session, listener)
            if dock.is_connected:
                dock.lose_connection()
    return dock


async def test_setup() -> None:
    """Test the captured order of the setup."""

    async def check(
        dock: SimulatedDock, _session: DockSession, listener: _Listener
    ) -> None:
        assert dock.written == [
            "2300050000000023",
            *(f"220{slot}000000000022" for slot in range(1, 9)),
            "2400000000000024",
        ]
        assert listener.battery_levels == [BatteryLevels(dock=90, probe=80)]
        # The placeholder is ignored
        assert listener.temperatures == []
        dock.measure(29.9, None)
        assert listener.temperatures == [Temperatures(29.9, None)]

    await _run(check)


async def test_keeps_the_target() -> None:
    """Test that the target of another app is left alone."""

    async def check(
        dock: SimulatedDock, _session: DockSession, listener: _Listener
    ) -> None:
        assert dock.written == [
            "2300050000000023",
            *(f"220{slot}000000000022" for slot in range(2, 9)),
            "2400000000000024",
        ]
        dock.measure(29.9, None)
        assert listener.temperatures == [Temperatures(29.9, None)]
        dock.take_written()
        await asyncio.sleep(0.05)
        assert dock.take_written() == []
        assert dock.target == 122

    dock = SimulatedDock()
    dock.target = 122
    await _run(check, dock=dock, keep_target=True, WATCHDOG_INTERVAL=0.01)


async def test_clears_the_target_if_there_are_no_readings_otherwise() -> None:
    """Test a dock that needs all slots before it sends temperatures."""

    async def check(
        dock: SimulatedDock, _session: DockSession, listener: _Listener
    ) -> None:
        while not listener.temperatures:
            await asyncio.sleep(0.005)
            dock.report()
        assert "2201000000000022" in dock.take_written()
        await asyncio.sleep(0.05)
        assert dock.take_written() == []

    dock = SimulatedDock()
    dock.needs_all_slots = True
    await _run(check, dock=dock, keep_target=True, WATCHDOG_INTERVAL=0.01)


async def test_commands_and_button() -> None:
    """Test sending commands, and the packet of the button."""

    async def check(
        dock: SimulatedDock, session: DockSession, listener: _Listener
    ) -> None:
        dock.take_written()
        session.send(protocol.set_target(1, 50), protocol.set_buzzer(enabled=True))
        session.send(protocol.clear_target(1))
        while len(dock.written) < 3:
            await asyncio.sleep(0)
        assert dock.take_written() == [
            "2201017a00000022",
            "2801010000000028",
            "2201000000000022",
        ]
        dock.press_button()
        assert listener.silenced == 1

    await _run(check)


async def test_requests_the_battery_levels_regularly() -> None:
    """Test the battery poll."""

    async def check(
        dock: SimulatedDock, _session: DockSession, listener: _Listener
    ) -> None:
        dock.battery = (89, 79)
        while len(listener.battery_levels) < 3:
            await asyncio.sleep(0.01)
        assert listener.battery_levels[-1] == BatteryLevels(dock=89, probe=79)

    await _run(check, WATCHDOG_INTERVAL=0.01, BATTERY_INTERVAL=0.02)


async def test_ends_without_readings() -> None:
    """Test a dock that is connected, but does not send temperatures any more."""

    async def check(
        _dock: SimulatedDock, _session: DockSession, _listener: _Listener
    ) -> None:
        await asyncio.sleep(1)

    with pytest.raises(ExceptionGroup) as error:
        await _run(check, WATCHDOG_INTERVAL=0.01, WATCHDOG_TIMEOUT=0.05)
    assert isinstance(error.value.exceptions[0], DockError)


async def test_ends_if_a_command_fails() -> None:
    """Test that errors are not ignored, so that the dock is connected again."""

    async def check(
        dock: SimulatedDock, session: DockSession, _listener: _Listener
    ) -> None:
        dock.fail_to_write = True
        session.send(protocol.battery_request())
        await asyncio.sleep(1)

    with pytest.raises(ExceptionGroup) as error:
        await _run(check)
    assert isinstance(error.value.exceptions[0], BleakError)


async def test_setup_timeout() -> None:
    """Test a dock that does not respond during the setup."""
    dock = SimulatedDock()
    dock.connect()
    session = DockSession(dock, _Listener())
    with (
        patch.multiple(SESSION, SUBSCRIBE_DELAY=1, SETUP_TIMEOUT=0.01),
        pytest.raises(TimeoutError),
    ):
        await session.run(celsius=True, keep_target=False)


async def test_connection_lost_during_the_setup() -> None:
    """Test that a session that is already over is not reported as ready."""
    dock = SimulatedDock()
    dock.connect()
    listener = _Listener()
    session = DockSession(dock, listener)
    session.close()
    with patch.multiple(SESSION, SUBSCRIBE_DELAY=0, COMMAND_DELAY=0):
        await session.run(celsius=True, keep_target=False)
    assert not listener.ready.is_set()
