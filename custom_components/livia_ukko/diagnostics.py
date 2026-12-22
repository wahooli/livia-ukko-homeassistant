"""Diagnostics to attach to a bug report."""

from dataclasses import asdict
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import BluetoothReachabilityIntent
from homeassistant.core import HomeAssistant

from .device import LiviaUkkoConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: LiviaUkkoConfigEntry
) -> dict[str, Any]:
    """Return the state of the dock, without its address."""
    device = entry.runtime_data
    reachability = bluetooth.async_address_reachability_diagnostics(
        hass, device.address, BluetoothReachabilityIntent.CONNECTION
    )
    return {
        "settings": asdict(device.settings),
        "connected": device.connected,
        "available": device.available,
        "temperatures": device.temperatures and asdict(device.temperatures),
        "battery_levels": device.battery_levels and asdict(device.battery_levels),
        "alarm": {
            "armed": device.alarm.armed,
            "active": device.alarm.active,
            "interrupted": device.alarm_interrupted,
        },
        "reachability": reachability.replace(device.address, "**REDACTED**"),
    }
