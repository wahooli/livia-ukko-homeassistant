"""Unit of the display."""

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .device import LiviaUkkoConfigEntry
from .entity import LiviaUkkoEntity

PARALLEL_UPDATES = 0

CELSIUS = "celsius"
FAHRENHEIT = "fahrenheit"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LiviaUkkoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the select."""
    async_add_entities([LiviaUkkoDisplayUnit(entry.runtime_data, "display_unit")])


class LiviaUkkoDisplayUnit(LiviaUkkoEntity, SelectEntity):
    """The unit on the display of the dock."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = [CELSIUS, FAHRENHEIT]

    @property
    def current_option(self) -> str:
        """Return the unit."""
        return CELSIUS if self.device.settings.celsius else FAHRENHEIT

    async def async_select_option(self, option: str) -> None:
        """Set the unit."""
        await self.device.async_update_settings(celsius=option == CELSIUS)
