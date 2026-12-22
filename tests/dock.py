"""A simulated dock, which behaves like the real one was seen to."""

from collections.abc import Callable
import math
import struct
from types import SimpleNamespace
from typing import Any

from bleak.exc import BleakError

ADDRESS = "AA:BB:CC:DD:EE:01"

REPLY = "0000fff1-0000-1000-8000-00805f9b34fb"
UNKNOWN = "0000fff3-0000-1000-8000-00805f9b34fb"
COMMAND = "0000fff4-0000-1000-8000-00805f9b34fb"
TEMPERATURE = "0000fff5-0000-1000-8000-00805f9b34fb"

PLACEHOLDER = bytes.fromhex("0102030405")


class SimulatedDock:
    """The dock, and the client that is connected to it."""

    def __init__(self) -> None:
        """Create a dock with the probe at room temperature."""
        self.internal: float | None = 21.0
        self.ambient: float | None = 22.0
        self.battery = (90, 80)

        # What the dock knows
        self.unit: int | None = None
        self.target: int | None = None
        self.buzzer_enabled = False
        self.sounding = False
        # Once silenced, it does not sound until the temperature was below the target
        self.silenced = False

        self.connections = 0
        self.is_connected = False
        self.fail_to_connect = False
        self.fail_to_write = False
        # Not seen on the real dock, but not ruled out after switching it on
        self.needs_all_slots = False
        self.characteristics = {REPLY, UNKNOWN, COMMAND, TEMPERATURE}
        self.cache_cleared = False
        self.written: list[str] = []

        self._on_disconnected: Callable[[Any], None] | None = None
        self._subscriptions: dict[str, Callable[[Any, bytearray], None]] = {}
        self._written_slots: set[int] = set()

    # The dock

    def connect(self, on_disconnected: Callable[[Any], None] | None = None) -> None:
        """Accept a connection."""
        if self.fail_to_connect or self.is_connected:
            raise BleakError("Failed to connect")
        self.connections += 1
        self.is_connected = True
        self._on_disconnected = on_disconnected
        self._subscriptions = {}
        self._written_slots = set()

    def lose_connection(self) -> None:
        """Drop the connection, such as when the dock is switched off."""
        self.is_connected = False
        if self._on_disconnected is not None:
            self._on_disconnected(self)

    def measure(self, internal: float | None, ambient: float | None = 22.0) -> None:
        """Change the temperatures, and report them."""
        self.internal = internal
        self.ambient = ambient
        self._update_buzzer()
        self.report()

    def report(self) -> None:
        """Report the temperatures, once the dock is set up."""
        needed = set(range(1 if self.needs_all_slots else 2, 9))
        if needed <= self._written_slots:
            raw = [
                -10 if value is None else round(value * 10)
                for value in (self.internal, self.ambient, None, None)
            ]
            self._notify(TEMPERATURE, struct.pack("<4h", *raw))

    def press_button(self) -> None:
        """Silence the buzzer with the button of the dock."""
        self.sounding = False
        self.silenced = True
        self._notify(REPLY, bytes.fromhex("2500000000000025"))

    def take_written(self) -> list[str]:
        """Return the commands since the last call, without the battery requests."""
        written = [command for command in self.written if not command.startswith("24")]
        self.written.clear()
        return written

    def _update_buzzer(self) -> None:
        if self.target is None or self.internal is None:
            self.sounding = False
            return
        if math.floor(self.internal * 9 / 5 + 32.5) < self.target:
            self.silenced = False
        elif self.buzzer_enabled and not self.silenced:
            self.sounding = True

    def _notify(self, characteristic: str, data: bytes) -> None:
        if self.is_connected and characteristic in self._subscriptions:
            self._subscriptions[characteristic](None, bytearray(data))

    # The client

    @property
    def services(self) -> SimpleNamespace:
        """Return the services of the dock."""
        return SimpleNamespace(
            get_characteristic=lambda uuid: (
                uuid if uuid in self.characteristics else None
            )
        )

    async def start_notify(
        self, characteristic: str, callback: Callable[[Any, bytearray], None]
    ) -> None:
        """Subscribe to a characteristic."""
        self._check_connected()
        self._subscriptions[characteristic] = callback
        if characteristic in (REPLY, TEMPERATURE):
            self._notify(characteristic, PLACEHOLDER)

    async def write_gatt_char(
        self, characteristic: str, data: bytes, response: bool
    ) -> None:
        """Handle a command."""
        self._check_connected()
        if self.fail_to_write:
            raise BleakError("Failed to write")
        assert characteristic == COMMAND
        assert len(data) == 8
        assert data[0] == data[7]
        self.written.append(data.hex())

        if data[0] == 0x22:
            self._written_slots.add(data[1])
            if data[1] == 1:
                self.target = data[3] | data[4] << 8 if data[2] else None
                # A target that is already reached sounds again
                self.silenced = False
                self._update_buzzer()
        elif data[0] == 0x23:
            self.unit = data[1]
        elif data[0] == 0x25:
            self.sounding = False
            self.silenced = True
        elif data[0] == 0x28:
            # Does not stop a buzzer that is already sounding
            self.buzzer_enabled = bool(data[2])
            self._update_buzzer()

        if data[0] == 0x24:
            self._notify(REPLY, bytes((0x24, *self.battery, 0, 0, 0, 0, 0x24)))
        else:
            self._notify(REPLY, data)

    async def disconnect(self) -> None:
        """Close the connection."""
        if self.is_connected:
            self.lose_connection()

    async def clear_cache(self) -> bool:
        """Clear the cached services."""
        self.cache_cleared = True
        return True

    def _check_connected(self) -> None:
        if not self.is_connected:
            raise BleakError("Not connected")
