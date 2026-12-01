"""Native 633 packets and one-shot movement lifecycle, without physical BLE."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.adjustable_bed import command_start
from custom_components.adjustable_bed.beds import keeson_calibrated
from custom_components.adjustable_bed.beds import keeson_native as module
from custom_components.adjustable_bed.beds.keeson_native import (
    Native633KeesonController,
    build_native_target,
    native_coordinate,
)
from custom_components.adjustable_bed.position_profile import PositionProfile
from tests.test_keeson_calibrated import frame, notify, subscribe


@pytest.fixture
def rig(monkeypatch):
    client = MagicMock(is_connected=True)
    client.start_notify = AsyncMock()
    client.write_gatt_char = AsyncMock()
    client.services = []
    coordinator = MagicMock()
    coordinator.client = client
    coordinator.cancel_command = asyncio.Event()
    coordinator.position_data = {}
    ctrl = Native633KeesonController(coordinator, PositionProfile(17700, 11586, True, True))
    coordinator.controller = ctrl
    monkeypatch.setattr(module, "INITIAL_FEEDBACK_TIMEOUT", 0.15)
    monkeypatch.setattr(module, "NATIVE_WRITE_TIMEOUT", 0.25)
    monkeypatch.setattr(module, "FIRST_REPORT_AFTER_WRITE_TIMEOUT", 0.15)
    monkeypatch.setattr(module, "NATIVE_SETTLE_TIME", 0.005)
    monkeypatch.setattr(module, "NATIVE_NO_PROGRESS_TIMEOUT", 0.25)
    monkeypatch.setattr(module, "NATIVE_SEEK_TIMEOUT", 2.0)
    return SimpleNamespace(ctrl=ctrl, client=client, coordinator=coordinator)


@pytest.fixture
def clock(monkeypatch):
    # BLE reception and watchdogs share this clock. asyncio's scheduler keeps real time.
    clock = SimpleNamespace(now=100.0)
    clock.monotonic = lambda: clock.now
    for target_module in (keeson_calibrated, module, command_start):
        monkeypatch.setattr(target_module, "time", clock)
    return clock


def report_stable(rig, back: int, legs: int) -> None:
    notify(rig, back << 8, legs << 8)
    asyncio.get_running_loop().call_later(0.015, notify, rig, back << 8, legs << 8)


def test_frozen_app_vectors():
    assert build_native_target(0, 0).hex() == "e5fe170000000005"
    assert build_native_target(10, 20).hex() == "e5fe17000a0014e7"
    assert build_native_target(68, 44).hex() == "e5fe170044002c95"


@pytest.mark.parametrize("pair", [(True, 0), (0, False), (1.5, 0), (-1, 0), (69, 0), (0, 45)])
def test_reject_bad_coordinates(pair):
    with pytest.raises(ValueError):
        build_native_target(*pair)


@pytest.mark.parametrize(
    "axis,percent,expected",
    [
        ("back", 0, 0),
        ("legs", 100, 44),
        ("back", 100, 68),
        ("back", 50, 34),
        ("legs", 50, 22),
        ("legs", 51, 22),
    ],
)
def test_quantization(axis, percent, expected):
    assert native_coordinate(axis, percent) == expected


@pytest.mark.parametrize(
    "axis,back,legs,packet",
    [
        ("legs", 10, 0, "e5fe17000a0016e5"),
        ("back", 0, 20, "e5fe1700220014cf"),
    ],
)
async def test_one_real_gatt_write_preserves_other_axis(rig, axis, back, legs, packet):
    await subscribe(rig)
    notify(rig, back << 8, legs << 8)
    before = dict(rig.coordinator.position_data)

    async def write(uuid, payload, response):
        assert payload.hex() == packet
        assert response is True
        assert rig.coordinator.position_data == before  # No optimistic target.
        report_stable(rig, 34 if axis == "back" else back, 22 if axis == "legs" else legs)
        await asyncio.sleep(0.001)  # Notification may precede the GATT ack.

    rig.client.write_gatt_char.side_effect = write
    with patch.object(rig.ctrl, "_feedback_stop_cleanup", new_callable=AsyncMock) as stop:
        await rig.ctrl.async_feedback_seek(axis, 50)
        stop.assert_not_awaited()
    rig.client.write_gatt_char.assert_awaited_once()
    assert rig.coordinator.position_data[axis] == 50
    assert rig.ctrl.position_motion == (None, None)


async def test_native_feedback_ignores_old_raw_calibration(rig):
    await subscribe(rig)
    notify(rig, (34 << 8) + 240, (22 << 8) + 199)
    assert rig.ctrl._feedback_positions == {"back": 50, "legs": 50}
    notify(rig, 68 << 8, 44 << 8)
    assert rig.ctrl._feedback_positions == {"back": 100, "legs": 100}


@pytest.mark.parametrize("stale", [False, True])
async def test_missing_feedback_sends_nothing_even_with_probes_enabled(rig, stale):
    await subscribe(rig)
    if stale:
        notify(rig, 0, 0)
        rig.ctrl._feedback_stamp = time.monotonic() - 10
    with pytest.raises(ConnectionError, match="no movement sent"):
        await rig.ctrl.async_feedback_seek("legs", 50)
    rig.client.write_gatt_char.assert_not_awaited()


async def test_cold_notification_enables_one_target(rig):
    await subscribe(rig)
    task = asyncio.create_task(rig.ctrl.async_feedback_seek("legs", 50))
    await asyncio.sleep(0.005)
    rig.client.write_gatt_char.assert_not_awaited()
    notify(rig, 10 << 8, 0)
    rig.client.write_gatt_char.side_effect = lambda *a, **kw: report_stable(rig, 10, 22)
    await task
    rig.client.write_gatt_char.assert_awaited_once()


async def test_old_session_callback_cannot_enable_target(rig):
    await subscribe(rig)
    old = rig.client.start_notify.call_args.args[1]
    await subscribe(rig)
    old(None, bytearray(frame(0, 0)))
    with pytest.raises(ConnectionError):
        await rig.ctrl.async_feedback_seek("legs", 50)
    rig.client.write_gatt_char.assert_not_awaited()


async def test_matching_quantized_target_needs_no_write(rig):
    await subscribe(rig)
    report_stable(rig, 10, 22)
    await rig.ctrl.async_feedback_seek("legs", 51)
    rig.client.write_gatt_char.assert_not_awaited()
    assert rig.ctrl._feedback_positions["legs"] == 50


async def test_write_timeout_no_retry_preserves_primary_error(rig):
    await subscribe(rig)
    notify(rig, 0, 0)

    async def delayed(*args, **kwargs):
        await asyncio.sleep(1)

    rig.client.write_gatt_char.side_effect = delayed
    with patch.object(
        rig.ctrl,
        "_feedback_stop_shielded",
        new_callable=AsyncMock,
        side_effect=ConnectionError("STOP failed"),
    ) as stop:
        with pytest.raises(TimeoutError, match="delivery unknown; no retry") as error:
            await rig.ctrl.async_feedback_seek("legs", 50)
        stop.assert_awaited_once()
    assert error.value.__notes__
    rig.client.write_gatt_char.assert_awaited_once()
    assert rig.ctrl.position_motion == (None, None)


async def test_cancel_dispatched_write_with_unknown_ack_fails_and_requests_stop_once(rig):
    await subscribe(rig)
    notify(rig, 0, 0)
    entered = asyncio.Event()

    async def pending(*args, **kwargs):
        entered.set()
        await asyncio.Event().wait()

    rig.client.write_gatt_char.side_effect = pending
    with patch.object(rig.ctrl, "_feedback_stop_shielded", new_callable=AsyncMock) as stop:
        task = asyncio.create_task(rig.ctrl.async_feedback_seek("legs", 50))
        await entered.wait()
        task.cancel()
        with pytest.raises(TimeoutError, match="delivery unknown"):
            await task
        stop.assert_awaited_once()
    rig.client.write_gatt_char.assert_awaited_once()


async def test_no_progress_does_not_resend_target(rig):
    await subscribe(rig)
    notify(rig, 0, 0)
    rig.client.write_gatt_char.side_effect = lambda *a, **kw: report_stable(rig, 0, 0)
    with patch.object(rig.ctrl, "_feedback_stop_shielded", new_callable=AsyncMock) as stop:
        with pytest.raises(TimeoutError, match="no position progress"):
            await rig.ctrl.async_feedback_seek("legs", 50)
        stop.assert_awaited_once()
    rig.client.write_gatt_char.assert_awaited_once()


def test_native_profile_explicit_boolean():
    assert PositionProfile(17700, 11586).native_633_position is False
    with pytest.raises(ValueError, match="Native 633"):
        PositionProfile(17700, 11586, False, "yes")


async def test_link_change_aborts_without_target_retry_or_stop_on_new_link(rig):
    await subscribe(rig)
    notify(rig, 0, 0)
    replacement = MagicMock(is_connected=True)
    replacement.write_gatt_char = AsyncMock()

    def replace(*args, **kwargs):
        rig.coordinator.client = replacement

    rig.client.write_gatt_char.side_effect = replace
    with pytest.raises(ConnectionError, match="connection changed"):
        await rig.ctrl.async_feedback_seek("legs", 50)
    rig.client.write_gatt_char.assert_awaited_once()
    replacement.write_gatt_char.assert_not_awaited()


async def test_feedback_loss_after_ack_requests_stop(rig):
    await subscribe(rig)
    notify(rig, 0, 0)

    def stale(*args, **kwargs):
        rig.ctrl._feedback_stamp = time.monotonic() - 10

    rig.client.write_gatt_char.side_effect = stale
    with patch.object(rig.ctrl, "_feedback_stop_shielded", new_callable=AsyncMock) as stop:
        with pytest.raises(ConnectionError, match="feedback lost"):
            await rig.ctrl.async_feedback_seek("legs", 50)
        stop.assert_awaited_once()
    rig.client.write_gatt_char.assert_awaited_once()


async def test_cancel_event_while_observing_requests_stop(rig):
    await subscribe(rig)
    notify(rig, 0, 0)

    def cancel(*args, **kwargs):
        rig.coordinator.cancel_command.set()

    rig.client.write_gatt_char.side_effect = cancel
    with patch.object(rig.ctrl, "_feedback_stop_shielded", new_callable=AsyncMock) as stop:
        with pytest.raises(asyncio.CancelledError):
            await rig.ctrl.async_feedback_seek("legs", 50)
        stop.assert_awaited_once()


async def test_wrong_direction_is_not_success(rig):
    await subscribe(rig)
    notify(rig, 0, 10 << 8)
    rig.client.write_gatt_char.side_effect = lambda *a, **kw: notify(rig, 0, 7 << 8)
    with patch.object(rig.ctrl, "_feedback_stop_shielded", new_callable=AsyncMock) as stop:
        with pytest.raises(RuntimeError, match="wrong direction"):
            await rig.ctrl.async_feedback_seek("legs", 50)
        stop.assert_awaited_once()


async def test_total_watchdog_with_valid_stationary_feedback(rig, monkeypatch):
    monkeypatch.setattr(module, "NATIVE_SEEK_TIMEOUT", 0.01)
    await subscribe(rig)
    notify(rig, 0, 0)
    with patch.object(rig.ctrl, "_feedback_stop_shielded", new_callable=AsyncMock) as stop:
        with pytest.raises(TimeoutError):
            await rig.ctrl.async_feedback_seek("legs", 50)
        stop.assert_awaited_once()
    rig.client.write_gatt_char.assert_awaited_once()


async def test_native_bad_checksum_cannot_refresh_feedback(rig):
    await subscribe(rig)
    raw = bytearray(frame(0, 0))
    raw[-1] ^= 1
    rig.client.start_notify.call_args.args[1](None, raw)
    assert rig.ctrl._feedback_positions == {}
    assert rig.ctrl._feedback_seq == 0


async def test_recorded_negative_endpoint_after_reconnect_can_start_target(rig):
    await subscribe(rig)
    packet = bytes.fromhex("edfe160000ffff0000000000000ffff2")
    rig.client.start_notify.call_args.args[1](None, bytearray(packet))
    assert rig.ctrl._feedback_positions == {"back": 0.0, "legs": 0.0}
    rig.client.write_gatt_char.side_effect = lambda *a, **kw: report_stable(rig, 0, 22)
    await rig.ctrl.async_feedback_seek("legs", 50)
    rig.client.write_gatt_char.assert_awaited_once()
    assert rig.client.write_gatt_char.call_args.args[1].hex() == "e5fe1700000016ef"


@pytest.mark.parametrize(
    "raw,expected", [(0xFFFF, 0), (0xFF00, 0), (0x8000, 0), (0x7FFF, 100), (0x2C00, 100)]
)
async def test_native_signed_coordinate_clamping(rig, raw, expected):
    await subscribe(rig)
    notify(rig, 0, raw)
    assert rig.ctrl._feedback_positions["legs"] == expected


@pytest.mark.parametrize("targets", [{}, {"head": 50}, {"legs": -1}, {"legs": 50, "back": True}])
async def test_invalid_multi_axis_target_sends_nothing(rig, targets):
    await subscribe(rig)
    with pytest.raises(ValueError):
        await rig.ctrl.async_feedback_seek_many(targets)
    rig.client.write_gatt_char.assert_not_awaited()


async def test_old_input_frame_does_not_use_up_first_report_window(rig, monkeypatch):
    await subscribe(rig)
    notify(rig)
    rig.ctrl._feedback_stamp = time.monotonic() - 0.98
    monkeypatch.setattr(module, "NATIVE_WRITE_TIMEOUT", 0.15)

    async def write(*args, **kwargs):
        await asyncio.sleep(0.035)
        asyncio.get_running_loop().call_later(0.01, report_stable, rig, 0, 22)

    rig.client.write_gatt_char.side_effect = write
    with patch.object(rig.ctrl, "_feedback_stop_shielded", new_callable=AsyncMock) as stop:
        await rig.ctrl.async_feedback_seek("legs", 50)
        stop.assert_not_awaited()
    rig.client.write_gatt_char.assert_awaited_once()


async def test_progress_budget_begins_at_gatt_ack(rig, monkeypatch):
    monkeypatch.setattr(module, "NATIVE_NO_PROGRESS_TIMEOUT", 0.06)
    await subscribe(rig)
    notify(rig)
    monkeypatch.setattr(module, "NATIVE_WRITE_TIMEOUT", 0.15)

    async def write(*args, **kwargs):
        # The ACK takes longer than the entire progress budget.
        await asyncio.sleep(0.08)
        asyncio.get_running_loop().call_later(0.01, report_stable, rig, 0, 22)

    rig.client.write_gatt_char.side_effect = write
    await rig.ctrl.async_feedback_seek("legs", 50)
    rig.client.write_gatt_char.assert_awaited_once()


async def test_two_axes_share_one_packet_wait_for_both_and_publish_directions(rig):
    await subscribe(rig)
    notify(rig, 60 << 8, 0)
    loop = asyncio.get_running_loop()
    back_stable = asyncio.Event()

    async def write(*args, **kwargs):
        assert args[1] == build_native_target(34, 22)
        assert rig.ctrl.position_motion_for_axis("back") is False
        assert rig.ctrl.position_motion_for_axis("legs") is True
        report_stable(rig, 34, 10)
        loop.call_later(0.025, back_stable.set)

    rig.client.write_gatt_char.side_effect = write
    task = asyncio.create_task(rig.ctrl.async_feedback_seek_many({"back": 50, "legs": 50}))
    await asyncio.wait_for(back_stable.wait(), 1)
    assert not task.done()
    assert rig.ctrl.position_motion_for_axis("back") is None
    assert rig.ctrl.position_motion_for_axis("legs") is True
    report_stable(rig, 34, 22)
    await task
    rig.client.write_gatt_char.assert_awaited_once()
    assert rig.ctrl.position_motion_for_axis("legs") is None


@pytest.mark.parametrize("start,overshoot", [(0, 25), (40, 19)])
async def test_target_crossing_followed_by_large_overshoot_is_failure(rig, start, overshoot):
    await subscribe(rig)
    notify(rig, 0, start << 8)

    def write(*args, **kwargs):
        notify(rig, 0, 22 << 8)
        asyncio.get_running_loop().call_later(0.01, notify, rig, 0, overshoot << 8)

    rig.client.write_gatt_char.side_effect = write
    with patch.object(rig.ctrl, "_feedback_stop_shielded", new_callable=AsyncMock) as stop:
        with pytest.raises(RuntimeError, match="overshot target"):
            await rig.ctrl.async_feedback_seek("legs", 50)
        stop.assert_awaited_once()
    rig.client.write_gatt_char.assert_awaited_once()


@pytest.mark.parametrize("near", [21, 23])
async def test_one_coordinate_error_accepted_only_after_stable_observations(rig, near):
    await subscribe(rig)
    notify(rig)
    entered = asyncio.Event()

    def write(*args, **kwargs):
        notify(rig, 0, near << 8)
        entered.set()

    rig.client.write_gatt_char.side_effect = write
    task = asyncio.create_task(rig.ctrl.async_feedback_seek("legs", 50))
    await entered.wait()
    await asyncio.sleep(0.012)
    assert not task.done()
    notify(rig, 0, near << 8)
    await task
    assert rig.coordinator.position_data["legs"] == pytest.approx(near * 100 / 44)


async def test_stationary_single_step_is_not_success(rig):
    await subscribe(rig)
    notify(rig, 0, 21 << 8)
    rig.client.write_gatt_char.side_effect = lambda *a, **kw: report_stable(rig, 0, 21)
    with patch.object(rig.ctrl, "_feedback_stop_shielded", new_callable=AsyncMock) as stop:
        with pytest.raises(TimeoutError, match="no position progress"):
            await rig.ctrl.async_feedback_seek("legs", 50)
        stop.assert_awaited_once()


async def test_initial_feedback_wait_expires_without_any_write_or_stop(rig):
    await subscribe(rig)
    with patch.object(rig.ctrl, "_feedback_stop_shielded", new_callable=AsyncMock) as stop:
        with pytest.raises(module.CommandStartExpired):
            await rig.ctrl.async_feedback_seek_many(
                {"legs": 50}, preparation_deadline=time.monotonic() + 0.01
            )
        stop.assert_not_awaited()
    rig.client.write_gatt_char.assert_not_awaited()


@pytest.mark.parametrize("reason", ["stale", "changed", "expired"])
async def test_refresh_pair_and_deadline_inside_ble_lock(rig, reason, clock, monkeypatch):
    monkeypatch.setattr(module, "NATIVE_WRITE_TIMEOUT", 5)
    monkeypatch.setattr(module, "NATIVE_SEEK_TIMEOUT", 6)
    await subscribe(rig)
    notify(rig, 10 << 8, 0)
    started = asyncio.Event()
    real_write = rig.ctrl.write_command

    async def write(*args, **kwargs):
        started.set()
        await real_write(*args, **kwargs)

    deadline = clock.now + 10
    with (
        patch.object(rig.ctrl, "write_command", side_effect=write),
        patch.object(rig.ctrl, "_feedback_stop_shielded", new_callable=AsyncMock) as stop,
    ):
        async with rig.ctrl._ble_lock:
            task = asyncio.create_task(
                rig.ctrl.async_feedback_seek_many({"legs": 50}, preparation_deadline=deadline)
            )
            await asyncio.wait_for(started.wait(), 5)
            if reason == "stale":
                rig.ctrl._feedback_stamp = clock.now - 10
            elif reason == "changed":
                notify(rig, 11 << 8, 0)
            else:
                clock.now = deadline
        with pytest.raises(module.CommandStartExpired if reason == "expired" else ConnectionError):
            await task
        rig.client.write_gatt_char.assert_not_awaited()
        stop.assert_not_awaited()


async def test_sequential_axis_progress_keeps_paired_movement_alive(rig, clock, monkeypatch):
    await subscribe(rig)
    notify(rig)
    monkeypatch.setattr(module, "NATIVE_NO_PROGRESS_TIMEOUT", 5)
    monkeypatch.setattr(module, "NATIVE_SETTLE_TIME", 0.5)
    # Back travels for six seconds before legs begin. Actual report cadence is 0.5 s.
    frames = [(0.5, back, 0) for back in range(2, 26, 2)] + [
        (0.5, 34, 10),
        (0.5, 34, 22),
        (0.5, 34, 22),
    ]
    original_wait = rig.ctrl._feedback_wait_feedback

    async def next_report(axis, session, timeout, after_seq=None):
        if after_seq is not None:
            delay, back, legs = frames.pop(0)
            assert delay <= timeout
            clock.now += delay
            notify(rig, back << 8, legs << 8)
        return await original_wait(axis, session, timeout, after_seq)

    # The first valid report after the write may arrive up to 2 s from the ACK.
    monkeypatch.setattr(module, "FIRST_REPORT_AFTER_WRITE_TIMEOUT", 2)
    monkeypatch.setattr(rig.ctrl, "_feedback_wait_feedback", next_report)
    await rig.ctrl.async_feedback_seek_many({"back": 50, "legs": 50})
    rig.client.write_gatt_char.assert_awaited_once()
    assert not frames


async def test_wrong_axis_direction_is_not_hidden_by_other_axis_progress(rig):
    await subscribe(rig)
    notify(rig, 5 << 8, 10 << 8)
    rig.client.write_gatt_char.side_effect = lambda *a, **kw: notify(rig, 15 << 8, 7 << 8)
    with patch.object(rig.ctrl, "_feedback_stop_shielded", new_callable=AsyncMock) as stop:
        with pytest.raises(RuntimeError, match="legs moved in the wrong direction"):
            await rig.ctrl.async_feedback_seek_many({"back": 50, "legs": 50})
        stop.assert_awaited_once()


async def test_preempted_native_seek_reports_failed_stop(rig):
    await subscribe(rig)
    notify(rig)
    writing = asyncio.Event()
    release_ack = asyncio.Event()

    async def write(*args, **kwargs):
        writing.set()
        await release_ack.wait()

    rig.client.write_gatt_char.side_effect = write
    with patch.object(
        rig.ctrl,
        "_feedback_stop_shielded",
        new_callable=AsyncMock,
        side_effect=ConnectionError("failed STOP"),
    ) as stop:
        task = asyncio.create_task(rig.ctrl.async_feedback_seek("legs", 50))
        await writing.wait()
        task.cancel()
        release_ack.set()
        with pytest.raises(ConnectionError, match="failed STOP"):
            await task
        stop.assert_awaited_once()


async def test_single_matching_frame_during_transit_cannot_report_success(rig):
    await subscribe(rig)
    notify(rig, 0, 22 << 8)
    task = asyncio.create_task(rig.ctrl.async_feedback_seek("legs", 50))
    await asyncio.sleep(0)
    assert not task.done()
    rig.client.write_gatt_char.assert_not_awaited()
    rig.client.write_gatt_char.side_effect = lambda *a, **kw: report_stable(rig, 0, 22)
    notify(rig, 0, 25 << 8)
    await task
    rig.client.write_gatt_char.assert_awaited_once()


async def test_matching_stable_recent_history_returns_without_waiting_for_new_frame(rig):
    await subscribe(rig)
    notify(rig, 0, 22 << 8)
    await asyncio.sleep(0.01)
    notify(rig, 0, 22 << 8)
    await rig.ctrl.async_feedback_seek("legs", 51)
    rig.client.write_gatt_char.assert_not_awaited()


async def test_unsettled_matching_snapshot_then_silence_never_writes_or_succeeds(rig):
    await subscribe(rig)
    notify(rig, 0, 22 << 8)
    with pytest.raises(ConnectionError, match="no movement sent"):
        await rig.ctrl.async_feedback_seek("legs", 50)
    rig.client.write_gatt_char.assert_not_awaited()


async def test_preemption_during_ack_waits_for_gatt_before_stop(rig):
    await subscribe(rig)
    notify(rig)
    write_started, release_ack = asyncio.Event(), asyncio.Event()
    sequence = []

    async def write(_uuid, packet, response):
        if packet == build_native_target(0, 22):
            sequence.append("target")
            write_started.set()
            await release_ack.wait()
            sequence.append("ack")
        else:
            sequence.append("stop")

    rig.client.write_gatt_char.side_effect = write
    task = asyncio.create_task(rig.ctrl.async_feedback_seek("legs", 50))
    await write_started.wait()
    task.cancel()
    await asyncio.sleep(0)
    assert sequence == ["target"]
    release_ack.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert sequence == ["target", "ack", "stop"]


async def test_new_axis_during_failed_write_cleanup_never_replays_previous_axis(hass, rig):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.adjustable_bed.const import DOMAIN
    from custom_components.adjustable_bed.coordinator import AdjustableBedCoordinator
    from custom_components.adjustable_bed.position_profile import CONF_NATIVE_633_POSITION

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "address": "AA:BB:CC:DD:EE:FF",
            "name": "Bed",
            "bed_type": "keeson",
            "protocol_variant": "ergomotion",
            CONF_NATIVE_633_POSITION: True,
        },
    )
    entry.add_to_hass(hass)
    coordinator = AdjustableBedCoordinator(hass, entry)
    coordinator._client = rig.client
    coordinator._controller = rig.ctrl
    coordinator._feedback_seek_axes = ("back", "legs")
    rig.ctrl._coordinator = coordinator
    await rig.ctrl.start_notify()
    notify(rig)
    stop_started, release_stop = asyncio.Event(), asyncio.Event()
    calls = []

    async def gatt(_uuid, packet, response):
        calls.append(packet)
        if packet[2] == 0x17:
            raise TimeoutError("simulated lost GATT ACK")
        stop_started.set()
        await release_stop.wait()

    rig.client.write_gatt_char.side_effect = gatt
    with (
        patch.object(
            coordinator, "async_ensure_connected", new_callable=AsyncMock, return_value=True
        ),
        patch.object(coordinator, "_reset_disconnect_timer"),
    ):
        first = asyncio.create_task(coordinator.async_seek_position("legs", 50, None, None, None))
        await asyncio.wait_for(stop_started.wait(), 1)
        second = asyncio.create_task(coordinator.async_seek_position("back", 50, None, None, None))
        await asyncio.wait_for(coordinator.cancel_command.wait(), 1)
        # Deliver the preemption to the operation still awaiting its shielded STOP.
        await asyncio.sleep(0)
        release_stop.set()
        results = await asyncio.wait_for(asyncio.gather(first, second, return_exceptions=True), 1)
    assert all(isinstance(exc, TimeoutError) and "delivery unknown" in str(exc) for exc in results)
    assert [packet[2] for packet in calls] == [0x17, 0x16]
    assert calls[0] == build_native_target(0, 22)
