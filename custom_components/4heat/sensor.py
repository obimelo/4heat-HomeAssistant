"""The 4Heat integration."""

import logging
from datetime import timedelta
from time import monotonic

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import CONF_MONITORED_CONDITIONS
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity, DataUpdateCoordinator, UpdateFailed,
)

from .boiler import combustion_power_option
from .const import (
    MODE_NAMES, ERROR_NAMES, POWER_NAMES,
    MODE_TYPE, ERROR_TYPE, POWER_TYPE,
    ALTERNATE_BOILER_TARGET_ID, BOILER_TARGET_ID, BOILER_WATER_ID, EXPOSED_SENSOR_IDS,
    SENSOR_TYPES, DOMAIN, DATA_COORDINATOR,
    ATTR_MARKER, ATTR_NUM_VAL, ATTR_READING_ID, ATTR_STOVE_ID
)
from .coordinator import FourHeatDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)
_SETTING_SENSOR_IDS = {POWER_TYPE, BOILER_TARGET_ID, ALTERNATE_BOILER_TARGET_ID}
_BOILER_WATER_INTERVAL = timedelta(seconds=30)
_BOILER_WATER_RETRY_INTERVAL = 10
_BOILER_WATER_RETRY_WINDOW = 120


async def async_setup_entry(hass, entry, async_add_entities):
    """Add an FourHeat entry."""
    coordinator: FourHeatDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id][
        DATA_COORDINATOR
    ]
    reported_ids = dict.fromkeys(
        token[1:6]
        for token in entry.data.get(CONF_MONITORED_CONDITIONS, ())
        if isinstance(token, str) and token[1:6] in EXPOSED_SENSOR_IDS
    )
    if BOILER_TARGET_ID in reported_ids:
        reported_ids.pop(ALTERNATE_BOILER_TARGET_ID, None)
    if setting_ids := reported_ids.keys() & _SETTING_SENSOR_IDS:
        _async_restore_setting_sensor_visibility(hass, entry.entry_id, setting_ids)
    async_add_entities([
        (FourHeatBoilerWater if reading_id == BOILER_WATER_ID else FourHeatDevice)(
            coordinator, reading_id, entry.title,
        )
        for reading_id in reported_ids
    ])


@callback
def _async_restore_setting_sensor_visibility(hass, entry_id, setting_ids):
    """Undo the integration's previous default hiding without changing user choices."""
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry_id):
        if (
            entity.domain == "sensor"
            and entity.platform == DOMAIN
            and entity.unique_id.rsplit("_", 1)[-1] in setting_ids
            and entity.hidden_by == er.RegistryEntryHider.INTEGRATION
        ):
            registry.async_update_entity(entity.entity_id, hidden_by=None)


class FourHeatDevice(CoordinatorEntity, SensorEntity):
    """Representation of a 4Heat device."""

    def __init__(self, coordinator, sensor_type, name):
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._sensor, self._attr_native_unit_of_measurement, self._attr_icon = (
            SENSOR_TYPES.get(sensor_type, (f"UN {sensor_type}", None, ""))
        )
        self._name = name
        self.type = sensor_type
        self.coordinator = coordinator
        self._last_value = None
        self.serial_number = coordinator.serial_number
        self.model = coordinator.model

    @property
    def name(self):
        """Return the name of the sensor."""
        return f"{self._name} {self._sensor}"

    @property
    def native_value(self):
        """Return the measured value or decoded status."""
        if self.type == MODE_TYPE and self.coordinator.startup_acknowledged:
            return MODE_NAMES[1]
        reading = self._reading()
        if reading is None:
            return None

        try:
            raw_value = reading[0]

            # Controlla se il valore è None o non valido
            if raw_value is None:
                _LOGGER.warning(f"Valore nullo per il sensore {self.name}, non inviato.")
                return self._last_value  # Mantiene l'ultimo valore valido

            if isinstance(raw_value, (int, float)) and raw_value < 0:  # Aggiungi altri controlli se necessario
                _LOGGER.warning(f"Valore negativo per {self.name}: {raw_value}, non inviato.")
                return self._last_value

            # Mappa il valore grezzo nei nomi, se necessario
            if self.type == MODE_TYPE:
                state = MODE_NAMES.get(raw_value, "Unknown_Mode_Name: " + str(raw_value))
            elif self.type == ERROR_TYPE:
                state = ERROR_NAMES.get(raw_value, "Unknown_Error_Name: " + str(raw_value))
            elif self.type == POWER_TYPE:
                if self.coordinator.boiler_controls and combustion_power_option(raw_value) == "Auto":
                    state = "Auto"
                else:
                    state = POWER_NAMES.get(raw_value, "Unknown_Power_Name: " + str(raw_value))
            else:
                state = raw_value

            self._last_value = state  # Aggiorna solo se valido
            return state

        except Exception as ex:
            _LOGGER.error(f"Errore durante la lettura dello stato di {self.name}: {ex}")
            return self._last_value  # Evita di inviare dati errati



    @property
    def unique_id(self):
        """Keep the existing ID used by the entity registry."""
        return f"{self._name}_{self.type}"

    @property
    def device_info(self):
        """Return information about the device."""
        return self.coordinator.stove_device_info(self._name)

    @property
    def extra_state_attributes(self):
        """Keep the routing and diagnostic attributes used by existing actions."""
        reading = self._reading()
        if reading is None:
            return None
        attributes = {
            ATTR_MARKER: reading[1],
            ATTR_READING_ID: self.type,
            ATTR_STOVE_ID: self.coordinator.stove_id,
        }
        if self.type in (MODE_TYPE, ERROR_TYPE, POWER_TYPE):
            attributes[ATTR_NUM_VAL] = reading[0]
        return attributes

    def _reading(self):
        return (self.coordinator.data or {}).get(self.type)


class FourHeatBoilerWater(FourHeatDevice):
    """Refresh boiler water independently and use bulk data if a read fails."""

    def __init__(self, coordinator, sensor_type, name):
        super().__init__(coordinator, sensor_type, name)
        self._water_coordinator = DataUpdateCoordinator(
            coordinator.hass, _LOGGER, config_entry=coordinator.config_entry,
            name="4heat Boiler water", update_interval=_BOILER_WATER_INTERVAL,
            update_method=self._async_read_water,
        )
        self._retry_deadline: float | None = None
        self._unsub_fast_poll = None

    async def _async_read_water(self) -> tuple[int, str] | None:
        subscription = self._unsub_fast_poll
        if subscription is None:
            return None

        deadline = self._retry_deadline
        recovering = deadline is not None and monotonic() >= deadline
        try:
            reading = await self.coordinator.async_read_boiler_water(
                wait_for_lock=recovering,
            )
        except UpdateFailed:
            if subscription is not self._unsub_fast_poll:
                return None
            now = monotonic()
            if deadline is None or recovering:
                deadline = now + _BOILER_WATER_RETRY_WINDOW
                self._retry_deadline = deadline
            self._schedule_water_retry(deadline - now)
            raise

        if subscription is not self._unsub_fast_poll:
            return None
        if reading is not None:
            self._retry_deadline = None
            self._water_coordinator.update_interval = _BOILER_WATER_INTERVAL
        elif deadline is not None:
            self._schedule_water_retry(deadline - monotonic())
        return reading

    def _schedule_water_retry(self, remaining: float) -> None:
        # Home Assistant aligns poll timers to whole seconds plus jitter.
        # A positive minimum prevents an immediate reschedule loop.
        delay = max(1, min(_BOILER_WATER_RETRY_INTERVAL, remaining))
        self._water_coordinator.update_interval = timedelta(seconds=delay)

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self._stop_fast_poll)
        self._sync_fast_poll()

    @callback
    def _handle_coordinator_update(self):
        self._sync_fast_poll()
        super()._handle_coordinator_update()

    @callback
    def _sync_fast_poll(self):
        if not self.coordinator.boiler_water_fast_poll_enabled:
            self._stop_fast_poll()
        elif self._unsub_fast_poll is None:
            self._unsub_fast_poll = self._water_coordinator.async_add_listener(
                super()._handle_coordinator_update,
            )

    @callback
    def _stop_fast_poll(self):
        if self._unsub_fast_poll is not None:
            self._unsub_fast_poll()
            self._unsub_fast_poll = None
            self._retry_deadline = None
            self._water_coordinator.update_interval = _BOILER_WATER_INTERVAL
            self._water_coordinator.async_set_updated_data(None)

    @property
    def available(self):
        return self._fast_reading() is not None or super().available

    def _reading(self):
        return self._fast_reading() or super()._reading()

    def _fast_reading(self):
        if self._unsub_fast_poll is not None and self._water_coordinator.last_update_success:
            return self._water_coordinator.data
        return None
