"""Real coordinator lifecycle, native cover and options flow for calibrated frames."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.cover import CoverEntityFeature
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.adjustable_bed.beds.keeson_calibrated import CalibratedKeesonController
from custom_components.adjustable_bed.beds.keeson_native import Native633KeesonController
from custom_components.adjustable_bed.button import BUTTON_DESCRIPTIONS, AdjustableBedButton
from custom_components.adjustable_bed.command_start import CommandStartExpired, begin_movement_write
from custom_components.adjustable_bed.const import DOMAIN
from custom_components.adjustable_bed.coordinator import AdjustableBedCoordinator
from custom_components.adjustable_bed.cover import COVER_DESCRIPTIONS, AdjustableBedCover
from custom_components.adjustable_bed.position_profile import (
    CONF_ALLOW_MOTION_PROBE,
    CONF_BACK_RAW_MAX,
    CONF_CALIBRATED_POSITION,
    CONF_LEGS_RAW_MAX,
    CONF_NATIVE_633_POSITION,
)


@pytest.fixture
def native_dispatch(hass, entry, monkeypatch):
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_NATIVE_633_POSITION: True})
    coordinator = AdjustableBedCoordinator(hass, entry)
    controller = MagicMock(spec=Native633KeesonController)
    controller.stop_all = AsyncMock()
    coordinator._controller = controller
    coordinator._feedback_seek_axes = ("back", "legs")
    monkeypatch.setattr(coordinator, "async_ensure_connected", AsyncMock(return_value=True))
    return coordinator, controller


async def test_native_second_axis_preserves_active_goal_and_waits_for_both(native_dispatch):
    coordinator, controller = native_dispatch
    started, merged, finish = (asyncio.Event() for _ in range(3))
    seen = []

    async def seek(targets, **kwargs):
        begin_movement_write()
        seen.append(targets)
        if len(targets) == 1:
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                seen.append("stop")
        else:
            merged.set()
            await finish.wait()

    controller.async_feedback_seek_many.side_effect = seek
    first = asyncio.create_task(coordinator.async_seek_position("back", 70, None, None, None))
    await started.wait()
    # A running goal can outlive its start budget; a new axis still preserves it.
    coordinator._native_position_requests["back"].deadline = time.monotonic() - 1
    second = asyncio.create_task(coordinator.async_seek_position("legs", 30, None, None, None))
    await merged.wait()
    assert not first.done() and not second.done()
    assert seen == [{"back": 70}, "stop", {"back": 70, "legs": 30}]
    finish.set()
    await asyncio.gather(first, second)
    assert not coordinator._native_position_requests


async def test_two_cover_calls_send_one_replacement_pair_and_confirm_both(
    hass, entry, mock_coordinator_connected, mock_bleak_client, monkeypatch,
):
    from custom_components.adjustable_bed.beds import keeson_native
    from tests.test_keeson_calibrated import frame

    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_NATIVE_633_POSITION: True})
    coordinator = AdjustableBedCoordinator(hass, entry)
    await coordinator.async_connect()
    report = mock_bleak_client.start_notify.await_args.args[1]
    monkeypatch.setattr(keeson_native, "NATIVE_SETTLE_TIME", 0.02)
    started, paired = asyncio.Event(), asyncio.Event()
    packets = []

    async def write(uuid, packet, response):
        packets.append((packet[2], packet[4], packet[6]))
        if packet[2] == 0x17 and packet[6] == 0:
            report(None, bytearray(frame(9 << 8, 0)))  # First axis is still moving.
            started.set()
        elif packet[2] == 0x17:
            paired.set()

    mock_bleak_client.write_gatt_char.side_effect = write
    report(None, bytearray(frame(0, 0)))
    covers = {
        axis: AdjustableBedCover(coordinator, next(d for d in COVER_DESCRIPTIONS if d.key == axis))
        for axis in ("back", "legs")
    }
    back = asyncio.create_task(covers["back"].async_set_cover_position(position=70))
    await asyncio.wait_for(started.wait(), 1)
    legs = asyncio.create_task(covers["legs"].async_set_cover_position(position=30))
    await asyncio.wait_for(paired.wait(), 1)
    assert packets == [(0x17, 48, 0), (0x16, 0, 0), (0x17, 48, 13)]
    report(None, bytearray(frame(48 << 8, 13 << 8)))
    await asyncio.sleep(0.03)
    assert not back.done() and not legs.done()
    report(None, bytearray(frame(48 << 8, 13 << 8)))
    await asyncio.wait_for(asyncio.gather(back, legs), 1)
    assert [covers[axis].current_cover_position for axis in ("back", "legs")] == [71, 30]
    assert all(coordinator.position_attributes(axis)["position_command_status"] == "reached" for axis in covers)


@pytest.mark.parametrize("override", ["stop", "preset_flat", "preset_zero_g"])
async def test_native_override_revokes_both_goals(native_dispatch, override):
    coordinator, controller = native_dispatch
    entered = asyncio.Event()

    async def wait_for_override(targets, **kwargs):
        if len(targets) == 2:
            entered.set()
        await asyncio.Event().wait()

    controller.async_feedback_seek_many.side_effect = wait_for_override
    first = asyncio.create_task(coordinator.async_seek_position("back", 50, None, None, None))
    second = asyncio.create_task(coordinator.async_seek_position("legs", 20, None, None, None))
    await entered.wait()
    button = AdjustableBedButton(coordinator, next(d for d in BUTTON_DESCRIPTIONS if d.key == override))
    await button.async_press()
    outcomes = await asyncio.gather(first, second, return_exceptions=True)
    assert all(isinstance(outcome, asyncio.CancelledError) for outcome in outcomes)
    assert not coordinator._native_position_requests


async def test_native_same_axis_replaces_only_its_own_goal(native_dispatch):
    coordinator, controller = native_dispatch
    merged_once = asyncio.Event()
    seen = []

    async def seek(targets, **kwargs):
        seen.append(targets)
        if targets.get("back") == 75:
            return
        if len(targets) == 2:
            merged_once.set()
        await asyncio.Event().wait()

    controller.async_feedback_seek_many.side_effect = seek
    first = asyncio.create_task(coordinator.async_seek_position("back", 50, None, None, None))
    other = asyncio.create_task(coordinator.async_seek_position("legs", 20, None, None, None))
    await merged_once.wait()
    await coordinator.async_seek_position("back", 75, None, None, None)
    await other
    with pytest.raises(asyncio.CancelledError):
        await first
    assert seen[-1] == {"back": 75, "legs": 20}


async def test_failed_release_prevents_replaying_native_goals(native_dispatch):
    coordinator, controller = native_dispatch
    started = asyncio.Event()
    writes = []

    async def seek(targets, **kwargs):
        begin_movement_write()
        writes.append(targets)
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError as err:
            raise ConnectionError("STOP write failed") from err

    controller.async_feedback_seek_many.side_effect = seek
    first = asyncio.create_task(coordinator.async_seek_position("back", 50, None, None, None))
    await started.wait()
    second = asyncio.create_task(coordinator.async_seek_position("legs", 20, None, None, None))
    outcomes = await asyncio.gather(first, second, return_exceptions=True)
    assert all(isinstance(outcome, ConnectionError) for outcome in outcomes)
    assert writes == [{"back": 50}]


async def test_failed_native_release_blocks_queued_preset_but_allows_next_press(native_dispatch):
    coordinator, controller = native_dispatch
    started = asyncio.Event()

    async def fail_release(targets, **kwargs):
        begin_movement_write()
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError as err:
            raise ConnectionError("STOP write failed") from err

    controller.async_feedback_seek_many.side_effect = fail_release
    old = asyncio.create_task(coordinator.async_seek_position("legs", 50, None, None, None))
    await started.wait()
    button = AdjustableBedButton(coordinator, next(d for d in BUTTON_DESCRIPTIONS if d.key == "preset_flat"))
    with pytest.raises(ConnectionError, match="queued command was not sent"):
        await button.async_press()
    with pytest.raises(ConnectionError, match="STOP write failed"):
        await old
    controller.preset_flat.assert_not_awaited()
    await button.async_press()
    controller.preset_flat.assert_awaited_once()


async def test_native_failed_explicit_stop_blocks_only_already_waiting_preset(native_dispatch):
    coordinator, controller = native_dispatch
    entered, release = asyncio.Event(), asyncio.Event()

    async def stop():
        entered.set()
        await release.wait()
        raise ConnectionError("STOP write failed")

    controller.stop_all.side_effect = stop
    stopping = asyncio.create_task(coordinator.async_stop_command())
    await entered.wait()
    button = AdjustableBedButton(coordinator, next(d for d in BUTTON_DESCRIPTIONS if d.key == "preset_zero_g"))
    queued = asyncio.create_task(button.async_press())
    await asyncio.sleep(0)
    release.set()
    with pytest.raises(ConnectionError, match="STOP write failed"):
        await stopping
    with pytest.raises(ConnectionError, match="queued command was not sent"):
        await queued
    controller.preset_zero_g.assert_not_awaited()
    await button.async_press()
    controller.preset_zero_g.assert_awaited_once()


async def test_stop_supersedes_queued_preset_without_false_success(native_dispatch):
    coordinator, controller = native_dispatch
    button = AdjustableBedButton(coordinator, next(d for d in BUTTON_DESCRIPTIONS if d.key == "preset_flat"))
    async with coordinator._command_lock:
        preset = asyncio.create_task(button.async_press())
        await asyncio.sleep(0)
        stop = asyncio.create_task(coordinator.async_stop_command())
        await asyncio.sleep(0)
    with pytest.raises(asyncio.CancelledError):
        await preset
    await stop
    controller.preset_flat.assert_not_awaited()
    controller.stop_all.assert_awaited_once()


async def test_expired_pending_axis_does_not_inherit_newer_deadline(native_dispatch):
    coordinator, controller = native_dispatch
    async with coordinator._command_lock:
        old = asyncio.create_task(
            coordinator.async_seek_position("back", 75, None, None, None, requested_at=time.monotonic() - 11)
        )
        fresh = asyncio.create_task(coordinator.async_seek_position("legs", 30, None, None, None))
        await asyncio.sleep(0)
    with pytest.raises(CommandStartExpired):
        await old
    await fresh
    assert [c.args[0] for c in controller.async_feedback_seek_many.await_args_list] == [{"legs": 30}]


@pytest.mark.parametrize("action", ["seek", "preset_flat", "preset_zero_g"])
async def test_calibrated_first_movement_expires_inside_ble_lock(
    hass, entry, mock_coordinator_connected, mock_bleak_client, monkeypatch, action,
):
    from custom_components.adjustable_bed import command_start
    from tests.test_keeson_calibrated import frame

    coordinator = AdjustableBedCoordinator(hass, entry)
    await coordinator.async_connect()
    assert isinstance(coordinator.controller, CalibratedKeesonController)
    at_write = asyncio.Event()
    write = coordinator.controller.write_command

    async def observed_write(*args, **kwargs):
        at_write.set()
        await write(*args, **kwargs)

    monkeypatch.setattr(coordinator.controller, "write_command", observed_write)
    report = mock_bleak_client.start_notify.await_args.args[1]
    report(None, bytearray(frame(0, 0)))
    mock_bleak_client.write_gatt_char.reset_mock()
    async with coordinator.controller.ble_lock:
        if action == "seek":
            task = asyncio.create_task(coordinator.async_seek_position("back", 50, None, None, None))
        else:
            button = AdjustableBedButton(coordinator, next(d for d in BUTTON_DESCRIPTIONS if d.key == action))
            task = asyncio.create_task(button.async_press())
        await at_write.wait()
        # Advance only the GATT budget's clock after the coroutine reached the
        # held lock; normal event-loop and BLE timeouts remain on the real clock.
        monkeypatch.setattr(command_start, "time", SimpleNamespace(monotonic=lambda: time.monotonic() + 11))
    with pytest.raises(CommandStartExpired):
        await task
    mock_bleak_client.write_gatt_char.assert_not_awaited()


@pytest.fixture
def entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Calibrated frame",
        data={
            "address": "AA:BB:CC:DD:EE:FF",
            "name": "Calibrated frame",
            "bed_type": "keeson",
            "protocol_variant": "ergomotion",
            "motor_count": 2,
            "disable_angle_sensing": False,
            CONF_CALIBRATED_POSITION: True,
            CONF_BACK_RAW_MAX: 17700,
            CONF_LEGS_RAW_MAX: 11586,
            CONF_ALLOW_MOTION_PROBE: True,
        },
    )
    entry.add_to_hass(hass)
    return entry


async def test_factory_native_cover_and_reconnect_capability(
    hass, entry, mock_coordinator_connected
):
    coordinator = AdjustableBedCoordinator(hass, entry)
    await coordinator.async_connect()
    assert isinstance(coordinator.controller, CalibratedKeesonController)
    assert coordinator.feedback_seek_axes == ("back", "legs")
    cover = AdjustableBedCover(coordinator, next(d for d in COVER_DESCRIPTIONS if d.key == "back"))
    assert cover.supported_features == (
        CoverEntityFeature.OPEN
        | CoverEntityFeature.CLOSE
        | CoverEntityFeature.STOP
        | CoverEntityFeature.SET_POSITION
    )
    coordinator._position_data["back"] = 50
    assert cover.current_cover_position == 50
    with patch.object(coordinator, "async_seek_position", new_callable=AsyncMock) as seek:
        await cover.async_set_cover_position(position=30)
        assert seek.call_args.args[:2] == ("back", 30)
        await cover.async_open_cover()
        assert seek.call_args.args[:2] == ("back", 100)
        await cover.async_close_cover()
        assert seek.call_args.args[:2] == ("back", 0)
    with patch.object(coordinator, "async_stop_command", new_callable=AsyncMock) as stop:
        await cover.async_stop_cover()
        stop.assert_awaited_once()
    await coordinator.async_disconnect()
    assert cover.current_cover_position is None
    assert cover.is_closed is None
    assert coordinator.feedback_seek_axes == ("back", "legs")


async def test_stop_while_connecting_never_starts_seek(hass, entry):
    coordinator = AdjustableBedCoordinator(hass, entry)
    coordinator._feedback_seek_axes = ("back", "legs")
    entered = asyncio.Event()
    release = asyncio.Event()
    controller = MagicMock()
    controller.feedback_seek_axes = ("back", "legs")
    controller.async_feedback_seek = AsyncMock()
    controller.stop_all = AsyncMock()

    async def connect(**kwargs):
        entered.set()
        await release.wait()
        coordinator._controller = controller
        return True

    with (
        patch.object(coordinator, "async_ensure_connected", side_effect=connect),
        patch.object(coordinator, "_async_refresh_controller_auth", new_callable=AsyncMock),
    ):
        task = asyncio.create_task(coordinator.async_seek_position("back", 50, None, None, None))
        await entered.wait()
        stop = asyncio.create_task(coordinator.async_stop_command())
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(task, stop)
    controller.async_feedback_seek.assert_not_awaited()
    controller.stop_all.assert_awaited_once()


async def test_new_target_waits_for_old_seek_cleanup(hass, entry):
    coordinator = AdjustableBedCoordinator(hass, entry)
    coordinator._feedback_seek_axes = ("back", "legs")
    started = asyncio.Event()
    cleanup = asyncio.Event()
    release = asyncio.Event()
    events = []
    controller = MagicMock()
    controller.feedback_seek_axes = ("back", "legs")
    coordinator._controller = controller

    async def seek(axis, target):
        events.append(target)
        if target == 50:
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleanup.set()
                await release.wait()
                events.append("stop")

    controller.async_feedback_seek = AsyncMock(side_effect=seek)

    async def prepare(name):
        coordinator._cancel_command.clear()
        return controller

    with patch.object(coordinator, "_async_prepare_controller_operation", side_effect=prepare):
        first = asyncio.create_task(coordinator.async_seek_position("back", 50, None, None, None))
        await started.wait()
        second = asyncio.create_task(coordinator.async_seek_position("back", 25, None, None, None))
        await cleanup.wait()
        assert events == [50]
        release.set()
        await asyncio.gather(first, second)
    assert events == [50, "stop", 25]


@pytest.mark.parametrize("maximum,valid", [(0, False), (17700, True)])
async def test_options_validate_and_preserve_calibration(hass, entry, maximum, valid, enable_custom_integrations):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == FlowResultType.FORM
    keys = {str(key) for key in result["data_schema"].schema}
    assert CONF_CALIBRATED_POSITION in keys
    assert CONF_NATIVE_633_POSITION in keys
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            "bed_type": "keeson",
            "protocol_variant": "ergomotion",
            "motor_count": 2,
            "disable_angle_sensing": False,
            CONF_CALIBRATED_POSITION: True,
            CONF_NATIVE_633_POSITION: True,
            CONF_BACK_RAW_MAX: maximum,
            CONF_LEGS_RAW_MAX: 11586,
            CONF_ALLOW_MOTION_PROBE: True,
        },
    )
    if valid:
        assert result["type"] == FlowResultType.CREATE_ENTRY
        assert entry.data[CONF_BACK_RAW_MAX] == 17700
        assert entry.data[CONF_NATIVE_633_POSITION] is True
    else:
        assert result["errors"] == {"base": "invalid_position_profile"}


async def test_cover_callbacks_are_removed(hass, entry, mock_coordinator_connected):
    coordinator = AdjustableBedCoordinator(hass, entry)
    await coordinator.async_connect()
    cover = AdjustableBedCover(coordinator, next(d for d in COVER_DESCRIPTIONS if d.key == "legs"))
    cover.hass = hass
    cover.entity_id = "cover.test_legs"
    before = len(coordinator._position_callbacks)
    with patch.object(cover, "async_write_ha_state") as update:
        await cover.async_added_to_hass()
        assert len(coordinator._position_callbacks) == before + 1
        coordinator.notify_position_listeners()
        assert update.called
        await cover.async_remove(force_remove=True)
        assert len(coordinator._position_callbacks) == before
    await coordinator.async_disconnect()


@pytest.mark.parametrize("stage", ["queue", "connect", "auth"])
async def test_expired_position_never_starts_after_slow_preparation(hass, entry, monkeypatch, stage):
    from custom_components.adjustable_bed import coordinator as module

    monkeypatch.setattr(module, "CALIBRATED_COMMAND_START_TIMEOUT", 0.02)
    coordinator = AdjustableBedCoordinator(hass, entry)
    coordinator._feedback_seek_axes = ("back", "legs")
    controller = MagicMock()
    controller.feedback_seek_axes = ("back", "legs")
    controller.async_feedback_seek = AsyncMock()
    connect_completed = asyncio.Event()

    async def connect(**kwargs):
        if stage == "connect":
            await asyncio.sleep(0.04)
        coordinator._controller = controller
        connect_completed.set()
        return True

    async def auth():
        if stage == "auth":
            await asyncio.sleep(0.04)

    if stage == "queue":
        await coordinator._command_lock.acquire()
    with (
        patch.object(coordinator, "async_ensure_connected", side_effect=connect) as ensure,
        patch.object(coordinator, "_async_refresh_controller_auth", side_effect=auth),
    ):
        task = asyncio.create_task(coordinator.async_seek_position("legs", 50, None, None, None))
        if stage == "queue":
            await asyncio.sleep(0.04)
            coordinator._command_lock.release()
        with pytest.raises(TimeoutError, match="expired"):
            await task
        controller.async_feedback_seek.assert_not_awaited()
        if stage == "queue":
            ensure.assert_not_awaited()
        else:
            assert connect_completed.is_set()  # Transport cleanup was not interrupted.

        # Only a fresh explicit command may move after the link becomes usable.
        monkeypatch.setattr(module, "CALIBRATED_COMMAND_START_TIMEOUT", 1)
        await coordinator.async_seek_position("legs", 25, None, None, None)
        controller.async_feedback_seek.assert_awaited_once_with("legs", 25)
    assert not coordinator._command_lock.locked()


async def test_start_expiry_does_not_interrupt_an_active_seek(hass, entry, monkeypatch):
    from custom_components.adjustable_bed import coordinator as module

    monkeypatch.setattr(module, "CALIBRATED_COMMAND_START_TIMEOUT", 0.03)
    coordinator = AdjustableBedCoordinator(hass, entry)
    coordinator._feedback_seek_axes = ("back", "legs")
    controller = MagicMock()
    controller.feedback_seek_axes = ("back", "legs")
    completed = asyncio.Event()

    async def seek(axis, target):
        await asyncio.sleep(0.06)
        completed.set()

    controller.async_feedback_seek = AsyncMock(side_effect=seek)

    async def prepare(name):
        coordinator._cancel_command.clear()
        return controller

    with patch.object(coordinator, "_async_prepare_controller_operation", side_effect=prepare):
        await coordinator.async_seek_position("legs", 50, None, None, None)
    assert completed.is_set()
    controller.async_feedback_seek.assert_awaited_once()


async def test_factory_native_633_is_explicit(hass, entry, mock_coordinator_connected):
    from custom_components.adjustable_bed.beds.keeson_native import Native633KeesonController
    from custom_components.adjustable_bed.position_profile import CONF_NATIVE_633_POSITION

    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_NATIVE_633_POSITION: True})
    coordinator = AdjustableBedCoordinator(hass, entry)
    await coordinator.async_connect()
    assert isinstance(coordinator.controller, Native633KeesonController)
    assert coordinator.feedback_seek_axes == ("back", "legs")
    await coordinator.async_disconnect()
