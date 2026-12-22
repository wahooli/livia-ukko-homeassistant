"""Tests of the packets, which are from a capture unless noted otherwise."""

import pytest

from custom_components.livia_ukko import protocol
from custom_components.livia_ukko.protocol import BatteryLevels, Temperatures


@pytest.mark.parametrize(
    ("packet", "internal", "ambient"),
    [
        ("2b012b01f6fff6ff", 29.9, 29.9),
        ("e200ec00f6fff6ff", 22.6, 23.6),
        ("17010b01f6fff6ff", 27.9, 26.7),
        # Below zero, from a freezer
        ("0a006600f6fff6ff", 1.0, 10.2),
        ("04806600f6fff6ff", -0.4, 10.2),
        ("64806480f6fff6ff", -10.0, -10.0),
        # Not captured: -0.0 and -50.1 °C
        ("0080f581f6fff6ff", 0.0, None),
        # Without a reading
        ("f6ff2b01f6fff6ff", None, 29.9),
        ("2b01f6fff6fff6ff", 29.9, None),
        # Not captured: 500.0 and 500.1 °C
        ("88138913f6fff6ff", 500.0, None),
    ],
)
def test_temperatures(
    packet: str, internal: float | None, ambient: float | None
) -> None:
    """Test the temperatures."""
    assert protocol.parse_temperatures(bytes.fromhex(packet)) == Temperatures(
        internal, ambient
    )


@pytest.mark.parametrize("packet", ["0102030405", "2b012b01", ""])
def test_other_packets_are_not_temperatures(packet: str) -> None:
    """Test the packets before the setup."""
    assert protocol.parse_temperatures(bytes.fromhex(packet)) is None


def test_battery_levels() -> None:
    """Test the battery levels."""
    assert protocol.parse_battery_levels(
        bytes.fromhex("2464640000000024")
    ) == BatteryLevels(100, 100)
    # Not captured
    assert protocol.parse_battery_levels(
        bytes.fromhex("240a320000000024")
    ) == BatteryLevels(dock=10, probe=50)


@pytest.mark.parametrize(
    "packet", ["0102030405", "2364640000000023", "2465640000000024", ""]
)
def test_other_packets_are_not_battery_levels(packet: str) -> None:
    """Test other replies."""
    assert protocol.parse_battery_levels(bytes.fromhex(packet)) is None


def test_buzzer_silenced() -> None:
    """Test the packet of the button of the dock. Not captured."""
    assert protocol.is_buzzer_silenced(bytes.fromhex("2500000000000025"))
    assert not protocol.is_buzzer_silenced(bytes.fromhex("2464640000000024"))
    assert not protocol.is_buzzer_silenced(bytes.fromhex("2500000025"))
    assert not protocol.is_buzzer_silenced(b"")


def test_commands() -> None:
    """Test all commands."""
    assert protocol.battery_request().hex() == "2400000000000024"
    assert protocol.set_display_unit(celsius=True).hex() == "2300050000000023"
    assert protocol.set_display_unit(celsius=False).hex() == "2301050000000023"
    assert protocol.clear_target(1).hex() == "2201000000000022"
    assert protocol.clear_target(8).hex() == "2208000000000022"
    assert protocol.set_buzzer(enabled=True).hex() == "2801010000000028"
    assert protocol.set_buzzer(enabled=False).hex() == "2801000000000028"
    # Not captured
    assert protocol.silence_buzzer().hex() == "2500000000000025"


@pytest.mark.parametrize(
    ("celsius", "packet"),
    [
        # 125.6 °F
        (52.0, "2201017e00000022"),
        (20.0, "2201014400000022"),
        # Not captured: 126.5 °F, and 572 °F, which needs both bytes
        (52.5, "2201017f00000022"),
        (300.0, "2201013c02000022"),
    ],
)
def test_target_is_in_whole_fahrenheit(celsius: float, packet: str) -> None:
    """Test the target."""
    assert protocol.set_target(1, celsius).hex() == packet


def test_invalid_arguments() -> None:
    """Test that nothing invalid is sent."""
    with pytest.raises(ValueError):
        protocol.clear_target(0)
    with pytest.raises(ValueError):
        protocol.clear_target(9)
    with pytest.raises(ValueError):
        protocol.set_target(1, -20)
