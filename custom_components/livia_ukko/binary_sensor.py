"""State of the alarm and of the connection."""

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .device import LiviaUkkoConfigEntry, LiviaUkkoDevice
from .entity import LiviaUkkoEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class LiviaUkkoBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a binary sensor."""

    value: Callable[[LiviaUkkoDevice], bool]


BINARY_SENSORS = (
    # On until the alarm is silenced, and on again when it repeats
    LiviaUkkoBinarySensorDescription(
        key="alarm_active",
        value=lambda device: device.alarm.active,
    ),
    LiviaUkkoBinarySensorDescription(
        key="alarm_interrupted",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value=lambda device: device.alarm_interrupted,
    ),
    LiviaUkkoBinarySensorDescription(
        key="connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda device: device.available,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LiviaUkkoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors."""
    async_add_entities(
        LiviaUkkoBinarySensor(entry.runtime_data, sensor) for sensor in BINARY_SENSORS
    )


class LiviaUkkoBinarySensor(LiviaUkkoEntity, BinarySensorEntity):
    """A state that is also known without a connection."""

    entity_description: LiviaUkkoBinarySensorDescription

    def __init__(
        self, device: LiviaUkkoDevice, description: LiviaUkkoBinarySensorDescription
    ) -> None:
        """Create the binary sensor."""
        super().__init__(device, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool:
        """Return the state."""
        return self.entity_description.value(self.device)
