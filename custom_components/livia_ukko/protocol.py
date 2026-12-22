"""Packets of the Livia Ukko LV129B meat thermometer, which advertises as BBQB1.

Commands are 8 bytes, with the opcode repeated as the last byte. Temperatures are
reported in tenths of a degree Celsius, but the target is sent in whole degrees
Fahrenheit, whichever unit the display uses.
"""

from dataclasses import dataclass
import math
import struct

# Command replies, and the button of the dock
CHARACTERISTIC_REPLY = "0000fff1-0000-1000-8000-00805f9b34fb"
# Subscribed to in the captured setup, but no traffic was seen here
CHARACTERISTIC_UNKNOWN = "0000fff3-0000-1000-8000-00805f9b34fb"
CHARACTERISTIC_COMMAND = "0000fff4-0000-1000-8000-00805f9b34fb"
CHARACTERISTIC_TEMPERATURE = "0000fff5-0000-1000-8000-00805f9b34fb"

# The slot of the internal (meat) temperature target
SLOT_INTERNAL = 1
SLOT_COUNT = 8

_OPCODE_TARGET = 0x22
_OPCODE_UNIT = 0x23
_OPCODE_BATTERY = 0x24
_OPCODE_SILENCE = 0x25
_OPCODE_BUZZER = 0x28

_PACKET_LENGTH = 8

_RAW_NO_PROBE = 0xFFF6
_RAW_NEGATIVE = 0x8000
_RAW_MIN = -500
_RAW_MAX = 5000


@dataclass(frozen=True, slots=True)
class Temperatures:
    """Temperatures in degrees Celsius, None if there is no reading."""

    internal: float | None
    ambient: float | None


@dataclass(frozen=True, slots=True)
class BatteryLevels:
    """Battery levels in percent."""

    dock: int
    probe: int


def parse_temperatures(data: bytes) -> Temperatures | None:
    """Return the temperatures, or None if this is not a temperature packet.

    The dock sends the 5 bytes 01 02 03 04 05 until it is set up.
    """
    if len(data) != _PACKET_LENGTH:
        return None
    internal, ambient = struct.unpack_from("<2H", data)
    return Temperatures(_decode_temperature(internal), _decode_temperature(ambient))


def parse_battery_levels(data: bytes) -> BatteryLevels | None:
    """Return the battery levels, or None if this is not a valid battery reply."""
    if not _is_packet(data, _OPCODE_BATTERY):
        return None
    dock, probe = data[1], data[2]
    if dock > 100 or probe > 100:
        return None
    return BatteryLevels(dock, probe)


def is_buzzer_silenced(data: bytes) -> bool:
    """Return whether the buzzer was silenced.

    Sent when it is silenced with the button of the dock, and as the reply to
    silence_buzzer().
    """
    return _is_packet(data, _OPCODE_SILENCE)


def battery_request() -> bytes:
    """Request the battery levels."""
    return _command(_OPCODE_BATTERY)


def set_display_unit(*, celsius: bool) -> bytes:
    """Set the unit of the display of the dock."""
    # The meaning of the 5 is unknown, it was the same in every capture
    return _command(_OPCODE_UNIT, 0 if celsius else 1, 5)


def clear_target(slot: int) -> bytes:
    """Clear the target of a slot."""
    _check_slot(slot)
    return _command(_OPCODE_TARGET, slot)


def set_target(slot: int, celsius: float) -> bytes:
    """Set the target of a slot."""
    _check_slot(slot)
    # Not round(), which rounds halves to the nearest even number
    fahrenheit = math.floor(celsius * 9 / 5 + 32 + 0.5)
    if not 0 <= fahrenheit <= 0xFFFF:
        raise ValueError(f"Target out of range: {celsius}")
    return _command(_OPCODE_TARGET, slot, 1, fahrenheit & 0xFF, fahrenheit >> 8)


def silence_buzzer() -> bytes:
    """Stop a buzzer that is sounding, and keep the target."""
    return _command(_OPCODE_SILENCE)


def set_buzzer(*, enabled: bool) -> bytes:
    """Set whether the buzzer sounds when the target is reached.

    Disabling this does not stop a buzzer that is already sounding, see
    silence_buzzer().
    """
    return _command(_OPCODE_BUZZER, 1, 1 if enabled else 0)


def _command(opcode: int, *payload: int) -> bytes:
    return bytes((opcode, *payload)).ljust(_PACKET_LENGTH - 1, b"\0") + bytes((opcode,))


def _is_packet(data: bytes, opcode: int) -> bool:
    return len(data) == _PACKET_LENGTH and data[0] == opcode and data[-1] == opcode


def _check_slot(slot: int) -> None:
    if not 1 <= slot <= SLOT_COUNT:
        raise ValueError(f"Invalid slot: {slot}")


def _decode_temperature(raw: int) -> float | None:
    if raw == _RAW_NO_PROBE:
        return None
    # Not a two's complement: -0.4 °C is 0x8004
    if raw & _RAW_NEGATIVE:
        raw = -(raw - _RAW_NEGATIVE)
    if not _RAW_MIN <= raw <= _RAW_MAX:
        return None
    return raw / 10
