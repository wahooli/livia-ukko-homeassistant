"""A single connection to the dock."""

import asyncio
from collections.abc import Callable
import logging
from typing import Any, Protocol

from . import protocol
from .protocol import BatteryLevels, Temperatures

_LOGGER = logging.getLogger(__name__)

SUBSCRIBE_DELAY = 0.4
COMMAND_DELAY = 0.05
SETUP_TIMEOUT = 25.0
BATTERY_INTERVAL = 15.0
WATCHDOG_INTERVAL = 5.0
# Readings arrive about every two seconds
WATCHDOG_TIMEOUT = 20.0

REQUIRED_CHARACTERISTICS = (
    protocol.CHARACTERISTIC_REPLY,
    protocol.CHARACTERISTIC_UNKNOWN,
    protocol.CHARACTERISTIC_COMMAND,
    protocol.CHARACTERISTIC_TEMPERATURE,
)


class DockError(Exception):
    """The dock does not behave as expected."""


class GattClient(Protocol):
    """The part of a BleakClient that is needed here."""

    async def start_notify(
        self, char_specifier: str, callback: Callable[[Any, bytearray], None]
    ) -> None:
        """Subscribe to a characteristic."""

    async def write_gatt_char(
        self, char_specifier: str, data: bytes, response: bool
    ) -> None:
        """Write a characteristic."""


class SessionListener(Protocol):
    """Receives what the dock reports."""

    def on_ready(self) -> None:
        """Handle that the dock is set up, so that commands can be sent."""

    def on_temperatures(self, temperatures: Temperatures) -> None:
        """Handle a reading."""

    def on_battery_levels(self, levels: BatteryLevels) -> None:
        """Handle the battery levels."""

    def on_buzzer_silenced(self) -> None:
        """Handle that the buzzer was silenced, on the dock or by a command."""


class DockSession:
    """Sets up the dock, and exchanges packets with it until the connection ends.

    All commands are written by run(), so that they never overlap.
    """

    def __init__(self, client: GattClient, listener: SessionListener) -> None:
        """Create a session for a connected client."""
        self._client = client
        self._listener = listener
        # None ends the session
        self._queue: asyncio.Queue[tuple[bytes, ...] | None] = asyncio.Queue()
        self._closed = False
        self._last_reading = 0.0
        self._has_reading = False

    def send(self, *commands: bytes) -> None:
        """Send commands, after those that are already waiting."""
        self._queue.put_nowait(commands)

    @property
    def closed(self) -> bool:
        """Whether the session ends, and does not send further commands."""
        return self._closed

    def close(self) -> None:
        """End the session, after the commands that are already waiting."""
        self._closed = True
        self._queue.put_nowait(None)

    async def run(self, *, celsius: bool, keep_target: bool) -> None:
        """Run until the connection is lost.

        The dock keeps its target without a connection. So keep_target leaves the one
        that another app has set.

        Raises DockError, TimeoutError or the errors of the client if the connection
        is not usable any more.
        """
        async with asyncio.timeout(SETUP_TIMEOUT):
            await self._set_up(celsius=celsius, keep_target=keep_target)
        if self._closed:
            return
        self._last_reading = asyncio.get_running_loop().time()
        self._listener.on_ready()
        await self._process(keep_target=keep_target)

    async def _set_up(self, *, celsius: bool, keep_target: bool) -> None:
        await self._client.start_notify(protocol.CHARACTERISTIC_REPLY, self._on_reply)
        await self._client.start_notify(
            protocol.CHARACTERISTIC_UNKNOWN, self._on_unknown
        )
        await self._client.start_notify(
            protocol.CHARACTERISTIC_TEMPERATURE, self._on_temperature
        )
        await asyncio.sleep(SUBSCRIBE_DELAY)
        await self._write(protocol.set_display_unit(celsius=celsius))
        # The dock only starts to send temperatures after the slots were written
        for slot in range(1, protocol.SLOT_COUNT + 1):
            if slot != protocol.SLOT_INTERNAL or not keep_target:
                await self._write(protocol.clear_target(slot))
        await self._write(protocol.battery_request())

    async def _process(self, *, keep_target: bool) -> None:
        loop = asyncio.get_running_loop()
        next_battery_request = loop.time() + BATTERY_INTERVAL
        while True:
            commands: tuple[bytes, ...] | None = ()
            try:
                async with asyncio.timeout(WATCHDOG_INTERVAL):
                    commands = await self._queue.get()
            except TimeoutError:
                if keep_target and not self._has_reading:
                    # Not seen so far, but the dock may need all slots after all
                    commands = (protocol.clear_target(protocol.SLOT_INTERNAL),)
            if commands is None:
                return
            for command in commands:
                await self._write(command)

            now = loop.time()
            if now - self._last_reading > WATCHDOG_TIMEOUT:
                raise DockError("No temperatures received")
            if now >= next_battery_request:
                next_battery_request = now + BATTERY_INTERVAL
                await self._write(protocol.battery_request())

    async def _write(self, command: bytes) -> None:
        _LOGGER.debug("Sending %s", command.hex())
        await self._client.write_gatt_char(
            protocol.CHARACTERISTIC_COMMAND, command, response=False
        )
        await asyncio.sleep(COMMAND_DELAY)

    def _on_temperature(self, _characteristic: Any, data: bytearray) -> None:
        temperatures = protocol.parse_temperatures(data)
        _LOGGER.debug("Received temperatures %s: %s", data.hex(), temperatures)
        if temperatures is not None:
            self._last_reading = asyncio.get_running_loop().time()
            self._has_reading = True
            self._listener.on_temperatures(temperatures)

    def _on_reply(self, _characteristic: Any, data: bytearray) -> None:
        _LOGGER.debug("Received reply %s", data.hex())
        if (levels := protocol.parse_battery_levels(data)) is not None:
            self._listener.on_battery_levels(levels)
        elif protocol.is_buzzer_silenced(data):
            self._listener.on_buzzer_silenced()

    def _on_unknown(self, _characteristic: Any, data: bytearray) -> None:
        _LOGGER.debug("Received unknown packet %s", data.hex())
