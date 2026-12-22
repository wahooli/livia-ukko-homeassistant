"""Settings that are on or off."""

from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .device import LiviaUkkoConfigEntry, LiviaUkkoDevice
from .entity import LiviaUkkoEntity

PARALLEL_UPDATES = 0

# The keys are the names of the settings
SWITCHES = (
    SwitchEntityDescription(key="alarm"),
    SwitchEntityDescription(key="buzzer", entity_category=EntityCategory.CONFIG),
    SwitchEntityDescription(key="exclusive"),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LiviaUkkoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switches."""
    async_add_entities(
        LiviaUkkoSwitch(entry.runtime_data, switch) for switch in SWITCHES
    )


class LiviaUkkoSwitch(LiviaUkkoEntity, SwitchEntity):
    """A setting that is applied once the dock is connected."""

    def __init__(
        self, device: LiviaUkkoDevice, description: SwitchEntityDescription
    ) -> None:
        """Create the switch."""
        super().__init__(device, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool:
        """Return the setting."""
        return getattr(self.device.settings, self.entity_description.key)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the setting on."""
        await self.device.async_update_settings(**{self.entity_description.key: True})

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the setting off."""
        await self.device.async_update_settings(**{self.entity_description.key: False})
