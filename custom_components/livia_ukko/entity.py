"""Base of all entities."""

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, MANUFACTURER, MODEL
from .device import LiviaUkkoDevice

# Without exclusive control, the alarm is left to other apps. Its settings can still be
# changed for the next time.
ALARM_CONTROLS = {"alarm", "silence"}


class LiviaUkkoEntity(Entity):
    """An entity that is updated whenever something changes."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, device: LiviaUkkoDevice, key: str) -> None:
        """Create the entity. The key is also used for its translations."""
        self.device = device
        self._attr_translation_key = key
        self._attr_unique_id = f"{device.address}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.address)},
            connections={(CONNECTION_BLUETOOTH, device.address)},
            manufacturer=MANUFACTURER,
            model=MODEL,
            name=f"{MANUFACTURER} Ukko",
        )

    @property
    def available(self) -> bool:
        """Return whether the entity has an effect."""
        return (
            self.device.settings.exclusive
            or self._attr_translation_key not in ALARM_CONTROLS
        )

    async def async_added_to_hass(self) -> None:
        """Subscribe to changes."""
        self.async_on_remove(self.device.async_add_listener(self.async_write_ha_state))
