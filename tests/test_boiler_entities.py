"""Verify native Home Assistant boiler dial and selector behavior."""

from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock

from homeassistant.components.water_heater import WaterHeaterEntityFeature
from homeassistant.config_entries import ConfigEntries
from homeassistant.const import ATTR_TEMPERATURE, CONF_HOST, CONF_MONITORED_CONDITIONS, STATE_OFF, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util.unit_conversion import TemperatureConverter
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
import pytest

const = import_module("custom_components.4heat.const")
coordinator_module = import_module("custom_components.4heat.coordinator")
integration = import_module("custom_components.4heat")
select = import_module("custom_components.4heat.select")
sensor = import_module("custom_components.4heat.sensor")
switch = import_module("custom_components.4heat.switch")
water_heater = import_module("custom_components.4heat.water_heater")


async def load_registries(hass):
    hass.config_entries = ConfigEntries(hass, {})
    await hass.config_entries.async_initialize()
    if hasattr(dr, "async_setup"):
        dr.async_setup(hass)
    await dr.async_load(hass)
    await er.async_load(hass)


@pytest.mark.asyncio
@pytest.mark.parametrize("primary_reported", [False, True])
async def test_only_selected_readings_and_switches_are_exposed(tmp_path, primary_reported):
    hass = HomeAssistant(str(tmp_path))
    await load_registries(hass)
    instance = coordinator_module.FourHeatDataUpdateCoordinator(
        hass, config={CONF_HOST: "simulated.invalid"}, options={}, id="configured-stove",
    )
    hass.data[const.DOMAIN] = {instance.stove_id: {const.DATA_COORDINATOR: instance}}
    reported = [
        "30001", "30002", "30005", "20364", "30017", "30020", "20180",
        "30006", "30138", "30084", "20365", "40007", "30001",
    ]
    if primary_reported:
        reported.append("20199")
    entry = SimpleNamespace(
        entry_id=instance.stove_id, title="My stove",
        data={CONF_MONITORED_CONDITIONS: [f"B{reading_id}000000000001" for reading_id in reported]},
    )
    added = []
    try:
        await sensor.async_setup_entry(hass, entry, added.extend)
        assert [item.type for item in added] == [
            "30001", "30002", "30005", "20364", "30017", "30020",
            "20199" if primary_reported else "20180",
        ]
        assert added[-1].name == "My stove Boiler target"
        switches = []
        await switch.async_setup_entry(hass, entry, switches.extend)
        assert [item.type for item in switches] == ["30001", "30002"]
        assert [item.name for item in switches] == ["My stove Power ON/OFF", "My stove Clear Error"]
        assert switches[1].unique_id == "My stove_30002"
        assert switches[0].unique_id == added[0].unique_id == "My stove_30001"
        assert added[0].name == "My stove State"
        assert added[1].name == "My stove Error Message"
        assert added[1].unique_id == "My stove_30002"
        assert added[3].name == "My stove Combustion Power"
        assert added[3].unique_id == "My stove_20364"
    finally:
        await instance.async_shutdown()


@pytest.mark.asyncio
@pytest.mark.parametrize("manual_hide", [None, const.POWER_TYPE, const.BOILER_TARGET_ID])
async def test_setting_sensors_are_visible_by_default_and_undo_only_old_integration_hides(tmp_path, manual_hide):
    hass = HomeAssistant(str(tmp_path))
    await load_registries(hass)
    entry = SimpleNamespace(
        entry_id="example", title="My stove", pref_disable_new_entities=False, disabled_by=None,
        data={CONF_MONITORED_CONDITIONS: [
            "B20364000000000003", "B20199000000000070", "I30017000000000065",
        ]},
    )
    other = SimpleNamespace(entry_id="other", pref_disable_new_entities=False, disabled_by=None)
    hass.config_entries = SimpleNamespace(
        async_get_entry={entry.entry_id: entry, other.entry_id: other}.get,
    )
    registry = er.async_get(hass)
    previously_hidden = {
        reading_id: registry.async_get_or_create(
            "sensor", const.DOMAIN, f"My stove_{reading_id}", config_entry=entry,
            hidden_by=er.RegistryEntryHider.USER if reading_id == manual_hide else er.RegistryEntryHider.INTEGRATION,
        )
        for reading_id in (const.POWER_TYPE, const.BOILER_TARGET_ID)
    }
    other_power = registry.async_get_or_create(
        "sensor", const.DOMAIN, "Other stove_20364", config_entry=other,
        hidden_by=er.RegistryEntryHider.INTEGRATION,
    )
    instance = coordinator_module.FourHeatDataUpdateCoordinator(
        hass, config={CONF_HOST: "simulated.invalid"},
        options={const.CONF_BOILER_CONTROLS: True}, id=entry.entry_id,
    )
    hass.data[const.DOMAIN] = {entry.entry_id: {const.DATA_COORDINATOR: instance}}
    try:
        added = []
        instance.async_set_updated_data({const.POWER_TYPE: [3, "B"], const.BOILER_TARGET_ID: [70, "B"]})
        await sensor.async_setup_entry(hass, entry, added.extend)
        assert [(item.entity_registry_visible_default, item.native_value) for item in added] == [
            (True, "P3"), (True, 70), (True, None),
        ]
        for reading_id, entity in previously_hidden.items():
            registered = registry.async_get(entity.entity_id)
            assert registered.hidden_by == (er.RegistryEntryHider.USER if reading_id == manual_hide else None)
            assert registered.disabled_by is None
        assert registry.async_get(other_power.entity_id).hidden_by == er.RegistryEntryHider.INTEGRATION
    finally:
        await instance.async_shutdown()


@pytest.mark.asyncio
async def test_controls_use_reported_values_and_user_facing_names(tmp_path, monkeypatch):
    hass = HomeAssistant(str(tmp_path))
    instance = coordinator_module.FourHeatDataUpdateCoordinator(
        hass, config={CONF_HOST: "simulated.invalid"},
        options={const.CONF_BOILER_CONTROLS: True}, id="configured-stove",
    )
    hass.data[const.DOMAIN] = {instance.stove_id: {const.DATA_COORDINATOR: instance}}
    entry = SimpleNamespace(entry_id=instance.stove_id, title="My stove")
    exchange = Mock(side_effect=[
        '["SEC","1","I30001000000000000"]',
        '["SEC","0"]',
        '["SEC","3","B20199000000000070","B20364000000000002","B20206000000000075"]',
        '["SEC","0"]',
        '["SEC","1","B20364000000000007"]',
        TimeoutError("simulated timeout"),
    ])
    monkeypatch.setattr(instance, "_exchange", exchange)
    added = []
    await water_heater.async_setup_entry(hass, entry, added.extend)
    await select.async_setup_entry(hass, entry, added.extend)
    target, power = added
    target.hass = hass

    try:
        assert target.name == "My stove Boiler Target"
        assert power.name == "My stove Combustion Power"
        assert power.unique_id == "configured-stove_combustion_power"
        assert power.options == ["Auto", "P5", "P4", "P3", "P2", "P1"]
        expected_device = sensor.FourHeatDevice(instance, const.MODE_TYPE, entry.title).device_info
        assert target.device_info == power.device_info == expected_device
        assert not target.extra_state_attributes and not power.extra_state_attributes

        await instance.async_refresh()
        assert target.available and target.native_target_temperature is None
        assert (target.min_temp, target.max_temp) == (60, 80)
        assert not power.available
        await target.async_set_temperature(temperature=70)
        assert target.native_target_temperature == 70
        assert const.BOILER_TARGET_ID not in instance.data

        await instance.async_refresh()
        assert target.native_target_temperature == 70 and target.max_temp == 75
        assert power.available and power.current_option == "P2"
        with pytest.raises(ServiceValidationError, match="Choose combustion power"):
            await power.async_select_option("P6")
        await power.async_select_option("Auto")
        assert power.current_option == "Auto"
        assert instance.data[const.POWER_TYPE] == [2, "B"]

        await instance.async_refresh()
        assert power.current_option == "Auto"
        assert target.native_target_temperature == 70 and not target.available
        await instance.async_refresh()
        assert not power.available
        assert power.current_option == "Auto"
        assert exchange.call_count == 6
    finally:
        await instance.async_shutdown()


@pytest.mark.asyncio
@pytest.mark.parametrize("fahrenheit", [False, True])
async def test_boiler_dial_shows_water_and_sets_only_the_boiler_target_while_off(
    tmp_path, monkeypatch, fahrenheit,
):
    hass = HomeAssistant(str(tmp_path))
    if fahrenheit:
        hass.config.units = US_CUSTOMARY_SYSTEM
    display_unit = hass.config.units.temperature_unit

    def display(value):
        return round(TemperatureConverter.convert(value, UnitOfTemperature.CELSIUS, display_unit), 1)

    instance = coordinator_module.FourHeatDataUpdateCoordinator(
        hass, config={CONF_HOST: "simulated.invalid"}, options={}, id="dial-stove",
    )
    hass.data[const.DOMAIN] = {instance.stove_id: {const.DATA_COORDINATOR: instance}}
    entry = SimpleNamespace(entry_id=instance.stove_id, title="My stove")
    exchange = Mock(side_effect=[
        '["SEL","6","J30001000000000000","J30017000000000061","B20199000000000063",'
        '"B20365000000000062","B20366000000000075","B20206000000000065"]',
        '["SEC","0"]',
        '["SEL","5","J30001000000000000","J30017000000000062","B20199000000000070",'
        '"B20365000000000064","B20366000000000072"]',
    ])
    monkeypatch.setattr(instance, "_exchange", exchange)
    added = []
    await water_heater.async_setup_entry(hass, entry, added.extend)
    dial, = added
    dial.hass = hass

    try:
        await instance.async_refresh()
        assert dial.name == "My stove Boiler Target"
        assert dial.unique_id == "dial-stove_boiler_dial"
        assert dial.device_info == instance.stove_device_info(entry.title)
        assert dial.supported_features == WaterHeaterEntityFeature.TARGET_TEMPERATURE
        assert dial.available and dial.state == STATE_OFF
        assert (dial.capability_attributes["min_temp"], dial.capability_attributes["max_temp"]) == (
            display(62), display(75),
        )
        assert dial.capability_attributes["target_temp_step"] == (1.8 if fahrenheit else 1)
        assert dial.state_attributes["current_temperature"] == display(61)
        assert dial.state_attributes["temperature"] == display(63)
        for invalid in (75.5, 76, 61):
            with pytest.raises(ServiceValidationError):
                await dial.async_set_temperature(**{ATTR_TEMPERATURE: invalid})
        # The frontend can select 158.4 °F; Core converts it before calling the entity.
        requested = TemperatureConverter.convert(
            158.4, display_unit, UnitOfTemperature.CELSIUS,
        ) if fahrenheit else 70
        await dial.async_set_temperature(**{ATTR_TEMPERATURE: requested})
        assert dial.state_attributes["temperature"] == display(70)
        assert instance.data[const.BOILER_TARGET_ID] == [63, "B"]
        await instance.async_refresh()
        assert instance.data[const.BOILER_TARGET_ID] == [70, "B"]
        assert dial.state_attributes["current_temperature"] == display(62)
        assert (dial.capability_attributes["min_temp"], dial.capability_attributes["max_temp"]) == (
            display(64), display(72),
        )
        assert dial.state == STATE_OFF
        assert [call.args[0] for call in exchange.call_args_list] == [
            const.DATA_QUERY, b'["SEC","1","B20199000000000070"]', const.DATA_QUERY,
        ]
    finally:
        await instance.async_shutdown()


@pytest.mark.asyncio
async def test_disabled_platforms_add_no_entities(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    instance = coordinator_module.FourHeatDataUpdateCoordinator(
        hass, config={CONF_HOST: "simulated.invalid"},
        options={const.CONF_BOILER_CONTROLS: False}, id="legacy",
    )
    hass.data[const.DOMAIN] = {instance.stove_id: {const.DATA_COORDINATOR: instance}}
    entry = SimpleNamespace(entry_id=instance.stove_id, title="Legacy stove")
    add_entities = Mock()
    try:
        await select.async_setup_entry(hass, entry, add_entities)
        await water_heater.async_setup_entry(hass, entry, add_entities)
        add_entities.assert_not_called()
    finally:
        await instance.async_shutdown()


@pytest.mark.asyncio
async def test_upgrade_removes_only_the_entries_retired_number(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    await load_registries(hass)
    entry = SimpleNamespace(
        entry_id="upgrading", version=1, minor_version=1,
        pref_disable_new_entities=False, disabled_by=None,
    )
    other = SimpleNamespace(entry_id="other", pref_disable_new_entities=False, disabled_by=None)

    def update_entry(config_entry, **changes):
        for key, value in changes.items():
            setattr(config_entry, key, value)

    hass.config_entries = SimpleNamespace(
        async_get_entry={entry.entry_id: entry, other.entry_id: other}.get,
        async_update_entry=Mock(side_effect=update_entry),
    )
    registry = er.async_get(hass)
    retired = registry.async_get_or_create(
        "number", const.DOMAIN, "upgrading_boiler_target",
        config_entry=entry, suggested_object_id="renamed_slider",
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    keep = [
        registry.async_get_or_create("sensor", const.DOMAIN, "My stove_20199", config_entry=entry),
        registry.async_get_or_create("water_heater", const.DOMAIN, "upgrading_boiler_dial", config_entry=entry),
        registry.async_get_or_create("number", const.DOMAIN, "other_boiler_target", config_entry=other),
    ]
    assert await integration.async_migrate_entry(hass, entry)
    assert entry.minor_version == 2
    assert registry.async_get(retired.entity_id) is None
    assert [registry.async_get(item.entity_id) for item in keep] == keep
    assert await integration.async_migrate_entry(hass, entry)
    hass.config_entries.async_update_entry.assert_called_once_with(entry, minor_version=2)
