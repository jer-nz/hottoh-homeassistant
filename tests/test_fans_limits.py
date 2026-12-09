"""AUTO fan mode, speeds numbered from 1, set point limits and named alarms."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
)

from custom_components.hottoh.const import BUS_EVENT, DOMAIN

from .conftest import FakeBridge


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _edilkamin(bridge: FakeBridge, set_point: int) -> None:
    """Fan 1 with speeds 0 to 4 and AUTO = 5, like an Edilkamin board."""
    bridge.dat0["index_fan_1_set_max"] = 4
    bridge.dat0["index_fan_1_set"] = set_point
    bridge.dat0["index_fan_1"] = set_point


async def test_fan_auto(
    hass: HomeAssistant, bridge: FakeBridge, config_entry: MockConfigEntry
) -> None:
    """With fan_auto, AUTO is the option after the highest speed, sent as maximum + 1."""
    _edilkamin(bridge, 5)
    bridge.pages["features"] = {
        **bridge.pages["features"],
        "fan_auto": True,
        "fan_speed_from_one": True,
    }
    await _setup(hass, config_entry)

    state = hass.states.get("select.poele_fan_1_speed")
    assert state.attributes["options"] == ["1", "2", "3", "4", "5", "auto"]
    assert state.state == "auto"
    # the number goes up to AUTO too
    assert hass.states.get("number.poele_fan_1").attributes["max"] == 5

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.poele_fan_1_speed", "option": "2"},
        blocking=True,
    )
    assert bridge.writes[-1] == ("dat/set_fan_speed", {"fan": 1, "value": 1})
    assert hass.states.get("select.poele_fan_1_speed").state == "2"
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.poele_fan_1_speed", "option": "auto"},
        blocking=True,
    )
    assert bridge.writes[-1] == ("dat/set_fan_speed", {"fan": 1, "value": 5})

    # fan 2 has no maximum on this stove: no list
    registry = er.async_get(hass)
    assert (
        registry.async_get_entity_id(
            "select", DOMAIN, f"{config_entry.entry_id}_fan_2_speed_select"
        )
        is None
    )


async def test_fan_without_auto_feature(
    hass: HomeAssistant, bridge: FakeBridge, config_entry: MockConfigEntry
) -> None:
    """Without the features: raw speeds, and AUTO set on the remote shows no option."""
    _edilkamin(bridge, 5)
    await _setup(hass, config_entry)

    state = hass.states.get("select.poele_fan_1_speed")
    assert state.attributes["options"] == ["0", "1", "2", "3", "4"]
    assert state.state == "unknown"
    assert hass.states.get("number.poele_fan_1").attributes["max"] == 4


async def test_set_point_limits(
    hass: HomeAssistant, bridge: FakeBridge, config_entry: MockConfigEntry
) -> None:
    """The thermostat follows the [thermostat] limits of hottoh_api."""
    bridge.pages["thermostat"] = {"set_point_min": 16.0, "set_point_max": 24.0}
    await _setup(hass, config_entry)
    climate = hass.states.get("climate.poele")
    assert climate.attributes["min_temp"] == 16.0
    assert climate.attributes["max_temp"] == 24.0


async def test_set_point_limits_absent(
    hass: HomeAssistant, bridge: FakeBridge, config_entry: MockConfigEntry
) -> None:
    """An older hottoh_api (no /api/thermostat): the stove range."""
    await _setup(hass, config_entry)
    climate = hass.states.get("climate.poele")
    assert climate.attributes["min_temp"] == bridge.dat0["index_ambient_t1_set_min"]
    assert climate.attributes["max_temp"] == bridge.dat0["index_ambient_t1_set_max"]


async def test_pressure_switch_alarm(
    hass: HomeAssistant, bridge: FakeBridge, config_entry: MockConfigEntry
) -> None:
    """State 58 is named (pressure switch), not unknown."""
    bridge.set_alarm(58, "2026-12-03T07:32:44+01:00")
    await _setup(hass, config_entry)
    assert hass.states.get("sensor.poele_state").state == "pressure_switch"
    assert hass.states.get("binary_sensor.poele_alarm").state == "on"


async def test_alarm_label_from_hottoh_api(
    hass: HomeAssistant, bridge: FakeBridge, config_entry: MockConfigEntry
) -> None:
    """A name given in [alarm_labels] is used by the events and the last alarm sensor."""
    await _setup(hass, config_entry)
    events = async_capture_events(hass, BUS_EVENT)
    bridge.set_alarm(62, "2026-12-08T07:32:44+01:00")
    bridge.pages["alarms"]["current"]["label"] = "Sonde de fumées"
    bridge.pages["alarms"]["events"][0]["label"] = "Sonde de fumées"
    coordinator = config_entry.runtime_data.coordinator
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    alarm = [e for e in events if e.data["type"] == "alarm"]
    assert alarm[-1].data["alarm"] == "Sonde de fumées"
    assert alarm[-1].data["code"] == "62"
    last = hass.states.get("sensor.poele_last_alarm")
    assert last.attributes["label"] == "Sonde de fumées"


async def test_raw_fan_slider_hidden(
    hass: HomeAssistant, bridge: FakeBridge, config_entry: MockConfigEntry
) -> None:
    """With fan_auto or fan_speed_from_one, the raw slider is hidden but still works."""
    _edilkamin(bridge, 2)
    await _setup(hass, config_entry)
    registry = er.async_get(hass)
    assert registry.async_get("number.poele_fan_1").hidden_by is None

    coordinator = config_entry.runtime_data.coordinator
    bridge.pages["features"] = {**bridge.pages["features"], "fan_auto": True}
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert (
        registry.async_get("number.poele_fan_1").hidden_by
        is er.RegistryEntryHider.INTEGRATION
    )
    # hidden, not disabled: automations keep using it
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.poele_fan_1", "value": 3},
        blocking=True,
    )
    assert bridge.writes[-1] == ("dat/set_fan_speed", {"fan": 1, "value": 3})

    # features off again: shown again
    bridge.pages["features"] = {**bridge.pages["features"], "fan_auto": False}
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert registry.async_get("number.poele_fan_1").hidden_by is None

    # hidden by the user: left alone
    registry.async_update_entity(
        "number.poele_fan_1", hidden_by=er.RegistryEntryHider.USER
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert (
        registry.async_get("number.poele_fan_1").hidden_by is er.RegistryEntryHider.USER
    )
