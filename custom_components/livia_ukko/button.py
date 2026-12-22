"""Silences the alarm."""

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .device import LiviaUkkoConfigEntry
from .entity import LiviaUkkoEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LiviaUkkoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the button."""
    async_add_entities([LiviaUkkoSilenceButton(entry.runtime_data, "silence")])


class LiviaUkkoSilenceButton(LiviaUkkoEntity, ButtonEntity):
    """Silences the alarm like the button of the dock."""

    async def async_press(self) -> None:
        """Silence the alarm."""
        self.device.async_silence()
