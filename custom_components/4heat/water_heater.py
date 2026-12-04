"""Native Home Assistant dial for the boiler water target."""

import math

from homeassistant.components.water_heater import WaterHeaterEntity, WaterHeaterEntityFeature
from homeassistant.const import (
    ATTR_TEMPERATURE, PRECISION_TENTHS, STATE_OFF, STATE_ON, UnitOfTemperature,
)
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .boiler import BOILER_TARGET_RANGE
from .const import BOILER_WATER_ID, DATA_COORDINATOR, DOMAIN, MODE_NAMES, MODE_TYPE

_HAS_NATIVE_TEMPERATURE = hasattr(WaterHeaterEntity, "native_temperature_unit")


async def async_setup_entry(hass, entry, async_add_entities):
    """Add the dial if boiler controls are enabled."""
    coordinator = hass.data[DOMAIN][entry.entry_id][DATA_COORDINATOR]
    if coordinator.boiler_controls:
        async_add_entities([FourHeatBoilerDial(coordinator, entry.title)])


class FourHeatBoilerDial(CoordinatorEntity, WaterHeaterEntity):
    """Adjust the water setpoint without providing an on/off or mode action."""

    _attr_supported_features = WaterHeaterEntityFeature.TARGET_TEMPERATURE
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_precision = PRECISION_TENTHS

    if not _HAS_NATIVE_TEMPERATURE:
        _attr_temperature_unit = UnitOfTemperature.CELSIUS

    def __init__(self, coordinator, name):
        super().__init__(coordinator)
        self._attr_name = f"{name} Boiler Target"
        self._attr_unique_id = f"{coordinator.stove_id}_boiler_dial"
        self._attr_device_info = coordinator.stove_device_info(name)

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.boiler_target_range is not None

    @property
    def current_operation(self) -> str | None:
        reading = (self.coordinator.data or {}).get(MODE_TYPE)
        if reading is None or reading[0] not in MODE_NAMES:
            return None
        return STATE_OFF if reading[0] in (0, 7, 8, 9) else STATE_ON

    @property
    def native_current_temperature(self) -> float | None:
        reading = (self.coordinator.data or {}).get(BOILER_WATER_ID)
        return reading[0] if reading is not None else None

    @property
    def native_target_temperature(self) -> float | None:
        return self.coordinator.boiler_target_value

    if not _HAS_NATIVE_TEMPERATURE:
        current_temperature = native_current_temperature
        target_temperature = native_target_temperature

    @property
    def min_temp(self) -> float:
        return (self.coordinator.boiler_target_limits or BOILER_TARGET_RANGE)[0]

    @property
    def max_temp(self) -> float:
        return (self.coordinator.boiler_target_limits or BOILER_TARGET_RANGE)[1]

    @property
    def target_temperature_step(self) -> float:
        return 1.8 if self.hass.config.units.temperature_unit == UnitOfTemperature.FAHRENHEIT else 1

    @property
    def capability_attributes(self):
        attributes = super().capability_attributes
        # Older Core versions don't publish the step, but the frontend reads it.
        attributes.setdefault("target_temp_step", self.target_temperature_step)
        return attributes

    async def async_set_temperature(self, **kwargs) -> None:
        target = kwargs.get(ATTR_TEMPERATURE)
        # HA has already converted the display value to Celsius. Fahrenheit
        # slider positions can land between whole Celsius steps.
        if (
            isinstance(target, float)
            and math.isfinite(target)
            and self.hass.config.units.temperature_unit == UnitOfTemperature.FAHRENHEIT
        ):
            target = round(target)
        await self.coordinator.async_adjust_boiler_dial(target)
