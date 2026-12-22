"""Temperatures and battery levels."""

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .device import LiviaUkkoConfigEntry, LiviaUkkoDevice
from .entity import LiviaUkkoEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class LiviaUkkoSensorDescription(SensorEntityDescription):
    """Describes a sensor."""

    value: Callable[[LiviaUkkoDevice], float | None]


def _temperature(
    key: str, value: Callable[[LiviaUkkoDevice], float | None]
) -> LiviaUkkoSensorDescription:
    return LiviaUkkoSensorDescription(
        key=key,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value=value,
    )


def _battery(
    key: str, value: Callable[[LiviaUkkoDevice], float | None]
) -> LiviaUkkoSensorDescription:
    return LiviaUkkoSensorDescription(
        key=key,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=value,
    )


SENSORS = (
    _temperature(
        "internal_temperature",
        lambda device: device.temperatures and device.temperatures.internal,
    ),
    _temperature(
        "ambient_temperature",
        lambda device: device.temperatures and device.temperatures.ambient,
    ),
    _battery(
        "dock_battery",
        lambda device: device.battery_levels and device.battery_levels.dock,
    ),
    _battery(
        "probe_battery",
        lambda device: device.battery_levels and device.battery_levels.probe,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LiviaUkkoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    async_add_entities(
        LiviaUkkoSensor(entry.runtime_data, sensor) for sensor in SENSORS
    )


class LiviaUkkoSensor(LiviaUkkoEntity, SensorEntity):
    """A value that is reported by the dock."""

    entity_description: LiviaUkkoSensorDescription

    def __init__(
        self, device: LiviaUkkoDevice, description: LiviaUkkoSensorDescription
    ) -> None:
        """Create the sensor."""
        super().__init__(device, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """Return whether the value is recent."""
        return self.device.available

    @property
    def native_value(self) -> float | None:
        """Return the last value, None if there is no reading."""
        return self.entity_description.value(self.device)
