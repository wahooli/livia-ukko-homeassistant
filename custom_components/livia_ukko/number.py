"""Settings of the alarm."""

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberMode,
)
from homeassistant.const import EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .alarm import MAX_TARGET, MIN_TARGET
from .device import LiviaUkkoConfigEntry, LiviaUkkoDevice
from .entity import LiviaUkkoEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LiviaUkkoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the numbers."""
    async_add_entities(
        [
            LiviaUkkoTargetTemperature(entry.runtime_data),
            LiviaUkkoAlarmRepeat(entry.runtime_data),
        ]
    )


class LiviaUkkoTargetTemperature(LiviaUkkoEntity, NumberEntity):
    """The internal temperature at which the alarm is raised."""

    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_native_min_value = MIN_TARGET
    _attr_native_max_value = MAX_TARGET
    _attr_native_step = 0.5
    _attr_mode = NumberMode.BOX

    def __init__(self, device: LiviaUkkoDevice) -> None:
        """Create the number."""
        super().__init__(device, "target_temperature")

    @property
    def native_value(self) -> float:
        """Return the target."""
        return self.device.settings.target

    async def async_set_native_value(self, value: float) -> None:
        """Set the target, which arms the alarm again."""
        await self.device.async_update_settings(target=value)


class LiviaUkkoAlarmRepeat(LiviaUkkoEntity, NumberEntity):
    """How long a silenced alarm stays silent at the target, 0 to not repeat."""

    _attr_device_class = NumberDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_native_min_value = 0
    _attr_native_max_value = 60
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, device: LiviaUkkoDevice) -> None:
        """Create the number."""
        super().__init__(device, "alarm_repeat")

    @property
    def native_value(self) -> int:
        """Return the interval."""
        return self.device.settings.repeat_minutes

    async def async_set_native_value(self, value: float) -> None:
        """Set the interval."""
        await self.device.async_update_settings(repeat_minutes=int(value))
