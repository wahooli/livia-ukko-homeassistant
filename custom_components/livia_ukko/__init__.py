"""The Livia Ukko integration."""

from dataclasses import fields

from homeassistant.const import (
    CONF_ADDRESS,
    EVENT_HOMEASSISTANT_STOP,
    Platform,
    UnitOfTemperature,
)
from homeassistant.core import Event, HomeAssistant

from .device import LiviaUkkoConfigEntry, LiviaUkkoDevice, Settings, settings_store

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def async_setup_entry(hass: HomeAssistant, entry: LiviaUkkoConfigEntry) -> bool:
    """Set up a dock. It does not have to be switched on."""
    store = settings_store(hass, entry.entry_id)
    defaults = {
        "celsius": hass.config.units.temperature_unit == UnitOfTemperature.CELSIUS
    }
    stored = await store.async_load() or {}
    # Another version of the integration can have stored other settings
    known = {field.name for field in fields(Settings)} & stored.keys()
    settings = Settings(**(defaults | {name: stored[name] for name in known}))
    device = LiviaUkkoDevice(hass, entry.data[CONF_ADDRESS], store, settings)
    entry.runtime_data = device

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def on_stop(_event: Event) -> None:
        await device.async_stop()

    # Otherwise the dock would stay connected, and not accept another connection
    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, on_stop))
    device.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LiviaUkkoConfigEntry) -> bool:
    """Disconnect from the dock."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.async_stop()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: LiviaUkkoConfigEntry) -> None:
    """Remove the settings of the dock."""
    await settings_store(hass, entry.entry_id).async_remove()
