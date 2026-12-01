"""Verify position outcomes at the Home Assistant service and entity boundary."""

import asyncio
import time
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.adjustable_bed import services
from custom_components.adjustable_bed.const import DOMAIN
from custom_components.adjustable_bed.position_profile import (
    CONF_BACK_RAW_MAX,
    CONF_CALIBRATED_POSITION,
    CONF_LEGS_RAW_MAX,
    CONF_NATIVE_633_POSITION,
)


async def test_failed_service_exposes_measurement_and_recovers(
    hass, mock_config_entry, mock_coordinator_connected, enable_custom_integrations
):
    entry = mock_config_entry
    address = entry.data["address"]
    hass.config_entries.async_update_entry(entry, data={
        **entry.data, "bed_type": "keeson", "protocol_variant": "ergomotion",
        "disable_angle_sensing": False, CONF_CALIBRATED_POSITION: True,
        CONF_NATIVE_633_POSITION: True, CONF_BACK_RAW_MAX: 17700, CONF_LEGS_RAW_MAX: 11586,
    })
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    coordinator = hass.data[DOMAIN][entry.entry_id]
    registry = er.async_get(hass)
    cover = registry.async_get_entity_id("cover", DOMAIN, f"{address}_head")
    number = registry.async_get_entity_id("number", DOMAIN, f"{address}_head_position")
    device = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0]
    assert cover and number
    coordinator._handle_position_update("back", 25)
    entered, finish = asyncio.Event(), asyncio.Event()

    async def stalled(*args, **kwargs):
        entered.set()
        await finish.wait()
        raise TimeoutError("No fresh position report")

    with patch.object(coordinator.controller, "async_feedback_seek_many", side_effect=stalled):
        action = asyncio.create_task(hass.services.async_call(
            DOMAIN, "set_position", {"device_id": [device.id], "motor": "head", "position": 80},
            blocking=True,
        ))
        await asyncio.wait_for(entered.wait(), 2)
        attrs = hass.states.get(cover).attributes
        assert attrs["position_command_status"] == "pending"
        assert attrs["position_command_target"] == 80
        assert attrs["current_position"] == 25
        finish.set()
        with pytest.raises(TimeoutError, match="No fresh position report"):
            await action

    attrs = hass.states.get(cover).attributes
    assert attrs["position_command_status"] == "failed"
    assert attrs["position_command_error"] == "No fresh position report"
    assert attrs["position_command_finished_at"] >= attrs["position_command_requested_at"]
    assert attrs["last_measured_position"] == 25
    assert attrs["last_measured_at"]

    async def reached(*args, **kwargs):
        coordinator._handle_position_update("back", 50)

    with patch.object(coordinator.controller, "async_feedback_seek_many", side_effect=reached):
        await hass.services.async_call(
            "cover", "set_cover_position", {"entity_id": cover, "position": 50}, blocking=True
        )
    attrs = hass.states.get(cover).attributes
    assert attrs["position_command_status"] == "reached"
    assert attrs["current_position"] == 50
    assert "position_command_error" not in attrs
    await coordinator.async_disconnect()
    assert hass.states.get(cover).state == "unknown"
    assert hass.states.get(number).state == "unknown"
    assert hass.states.get(cover).attributes["last_measured_position"] == 50

    # Even if the service has already spent its budget on an earlier device,
    # it must not reconnect an idle bed or dispatch the old target.
    with (
        patch.object(services, "time") as service_clock,
        patch.object(coordinator, "async_ensure_connected", new_callable=AsyncMock) as connect,
    ):
        service_clock.monotonic.return_value = time.monotonic() - 11
        with pytest.raises(TimeoutError, match="expired"):
            await hass.services.async_call(
                DOMAIN, "set_position", {"device_id": [device.id], "motor": "head", "position": 80},
                blocking=True,
            )
        connect.assert_not_awaited()
    assert hass.states.get(cover).attributes["position_command_status"] == "failed"

    with (
        patch.object(coordinator, "async_ensure_connected", new=AsyncMock(return_value=False)),
        pytest.raises(ConnectionError, match="STOP could not be sent"),
    ):
        await hass.services.async_call("cover", "stop_cover", {"entity_id": cover}, blocking=True)
    attrs = hass.states.get(cover).attributes
    assert attrs["bed_action"] == "stop"
    assert attrs["bed_action_status"] == "failed"
    assert "not connected" in attrs["bed_action_error"]
    assert attrs["last_measured_position"] == 50


async def test_stop_all_attempts_remaining_beds_after_a_delivery_failure(hass):
    offline, online = AsyncMock(), AsyncMock()
    offline.async_stop_command.side_effect = ConnectionError("disconnected")
    call = ServiceCall(hass, DOMAIN, "stop_all", {"device_id": ["offline", "online"]})
    with (
        patch.object(services, "_get_coordinator_from_device", side_effect=[offline, online]),
        pytest.raises(HomeAssistantError, match="offline: disconnected"),
    ):
        await services.handle_stop_all(call)
    online.async_stop_command.assert_awaited_once()
