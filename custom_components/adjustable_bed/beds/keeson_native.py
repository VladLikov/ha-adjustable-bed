"""Opt-in 633 absolute targets from the Askona Android 5.4.2 slider path.

One packet carries both coordinates. Actual feedback is required to preserve
its other axis. This is experimental: physical cancellation of an autonomous
native target by the inherited directional STOP has not been verified.
"""

from __future__ import annotations

import asyncio
import logging
import math
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..command_start import (
    CommandStartExpired,
    check_command_start_deadline,
    verify_before_movement_write,
)
from .keeson_calibrated import AXES, FEEDBACK_MAX_AGE, CalibratedKeesonController, validate_target

if TYPE_CHECKING:
    from ..coordinator import AdjustableBedCoordinator
    from ..position_profile import PositionProfile

_LOGGER = logging.getLogger(__name__)
NATIVE_MAXIMA = {"back": 68, "legs": 44}
# Application watchdogs, not inferred protocol timing requirements.
INITIAL_FEEDBACK_TIMEOUT = 5.0
NATIVE_WRITE_TIMEOUT = 2.0
NATIVE_SEEK_TIMEOUT = 60.0
NATIVE_NO_PROGRESS_TIMEOUT = 5.0
FIRST_REPORT_AFTER_WRITE_TIMEOUT = 2.0
# Require separate valid reports at the same coordinate over this interval.
NATIVE_SETTLE_TIME = 0.5


def native_coordinate(axis: str, percent: float) -> int:
    """Quantize a percentage to the model's integer app coordinate."""
    return math.floor(validate_target(percent) * NATIVE_MAXIMA[axis] / 100 + 0.5)


def build_native_target(back: int, legs: int) -> bytes:
    """Encode the app's CustomPreset packet, including its complement checksum."""
    for axis, value in (("back", back), ("legs", legs)):
        if type(value) is not int or not 0 <= value <= NATIVE_MAXIMA[axis]:
            raise ValueError(f"Native 633: invalid {axis} coordinate")
    payload = bytes((0xE5, 0xFE, 0x17, 0, back, 0, legs))
    return payload + bytes(((~sum(payload)) & 0xFF,))


@dataclass
class _AxisObservation:
    initial: int
    target: int
    best_distance: int
    previous: int | None = None
    steady_since: float = 0.0
    settled: bool = False

    def observe(self, axis: str, position: int, received: float) -> bool:
        distance = abs(self.target - position)
        direction = (self.target > self.initial) - (self.target < self.initial)
        if direction * (position - self.target) > 1:
            raise RuntimeError(
                f"Native 633: {axis} overshot target {self.target}, observed {position}"
            )
        if distance > self.best_distance + 1 and distance > 1:
            raise RuntimeError(f"Native 633: {axis} moved in the wrong direction")
        advanced = distance < self.best_distance
        if advanced:
            self.best_distance = distance
        if position != self.previous:
            self.steady_since = received
        # A request for a single step must show motion before success.
        self.settled = (
            distance <= 1
            and (self.target == self.initial or position != self.initial)
            and position == self.previous
            and received - self.steady_since >= NATIVE_SETTLE_TIME
        )
        self.previous = position
        return advanced


class Native633KeesonController(CalibratedKeesonController):
    """Send one absolute target, observing real notifications until completion."""

    def __init__(self, coordinator: AdjustableBedCoordinator, profile: PositionProfile) -> None:
        super().__init__(coordinator, profile)
        self._native_motion: dict[str, bool] = {}
        self._stationary_since: dict[str, float] = {}

    def position_motion_for_axis(self, axis: str) -> bool | None:
        """Return the direction of each requested axis during a paired move."""
        return self._native_motion.get(axis)

    def _set_native_motion(self, directions: dict[str, bool]) -> None:
        if directions == self._native_motion:
            return
        self._native_motion = directions
        if len(directions) == 1:
            axis, up = next(iter(directions.items()))
            self._set_motion(axis, up)
        else:
            self._set_motion(None)

    def _decode_feedback(self, data: bytes) -> dict[str, int] | None:
        # The native app reads signed bytes 4/6 and clamps to model limits.
        # Do not apply the old raw-16-bit sentinel/maxima rejection here:
        # recorded endpoint FFFF represents a signed -1, clamped to zero.
        if len(data) != 16 or data[:3] != b"\xed\xfe\x16" or sum(data) & 0xFF != 0xFF:
            return None
        return {
            "back": int.from_bytes(data[3:5], "little"),
            "legs": int.from_bytes(data[5:7], "little"),
        }

    @staticmethod
    def _coordinates(raw: Mapping[str, int]) -> dict[str, int]:
        coordinates = {}
        for axis in AXES:
            value = (raw[axis] >> 8) & 0xFF
            signed = value - 256 if value >= 128 else value
            coordinates[axis] = max(0, min(signed, NATIVE_MAXIMA[axis]))
        return coordinates

    def _feedback_percentages(self, raw: Mapping[str, int]) -> dict[str, float]:
        coordinates = self._coordinates(raw)
        now = time.monotonic()
        # The superclass still has the preceding accepted frame at this point.
        previous = {}
        if self._feedback_stamp is not None and now - self._feedback_stamp <= FEEDBACK_MAX_AGE:
            previous = self._coordinates(self._feedback_raw)
        for axis, value in coordinates.items():
            if value != previous.get(axis):
                self._stationary_since[axis] = now
        return {axis: value * 100.0 / NATIVE_MAXIMA[axis] for axis, value in coordinates.items()}

    async def _starting_coordinates(
        self, desired: dict[str, int], session: object, preparation_deadline: float | None
    ) -> dict[str, int]:
        deadline = time.monotonic() + INITIAL_FEEDBACK_TIMEOUT
        if preparation_deadline is not None:
            deadline = min(deadline, preparation_deadline)
        first_axis = next(iter(desired))
        generation = None
        while True:
            received = await self._feedback_wait_feedback(
                first_axis, session, deadline - time.monotonic(), generation
            )
            self._feedback_check_link(session)
            check_command_start_deadline(preparation_deadline)
            if not received or not all(self._feedback_fresh(key) for key in AXES):
                raise ConnectionError("Native 633: fresh positions missing; no movement sent")
            initial = self._coordinates(self._feedback_raw)
            if any(target != initial[axis] for axis, target in desired.items()):
                return initial
            stamp = self._feedback_stamp
            assert stamp is not None
            if all(stamp - self._stationary_since[axis] >= NATIVE_SETTLE_TIME for axis in desired):
                return initial
            # One frame passing through the desired coordinate cannot confirm rest.
            generation = self._feedback_seq

    async def _write_native_target(self, packet: bytes, check_snapshot: Callable[[], None]) -> None:
        with verify_before_movement_write(check_snapshot):
            async with asyncio.timeout(NATIVE_WRITE_TIMEOUT):
                await self.write_command(packet, repeat_count=1)

    async def async_feedback_seek(self, axis: str, target: float) -> None:
        await self.async_feedback_seek_many({axis: target})

    async def async_feedback_seek_many(
        self, targets: Mapping[str, float], *, preparation_deadline: float | None = None
    ) -> None:
        """Apply one pair, preserving any unrequested axis from real feedback."""
        if not targets or any(axis not in AXES for axis in targets):
            raise ValueError("Native 633: unsupported position axis")
        desired = {axis: native_coordinate(axis, value) for axis, value in targets.items()}
        session = self._feedback_session
        if session is None:
            raise ConnectionError("Native 633: position subscription is not initialized")
        self._feedback_check_link(session)
        check_command_start_deadline(preparation_deadline)
        initial = await self._starting_coordinates(desired, session, preparation_deadline)
        if all(target == initial[axis] for axis, target in desired.items()):
            return
        pair = initial | desired
        packet = build_native_target(pair["back"], pair["legs"])
        generation = self._feedback_seq
        attempted = False
        completed = False

        def check_snapshot() -> None:
            nonlocal generation, attempted
            check_command_start_deadline(preparation_deadline)
            self._feedback_check_link(session)
            if not all(self._feedback_fresh(key) for key in AXES):
                raise ConnectionError("Native 633: position expired before BLE write")
            latest = self._coordinates(self._feedback_raw)
            if any(latest[axis] != pair[axis] for axis in AXES if axis not in desired):
                raise ConnectionError("Native 633: retained axis changed before BLE write")
            initial.update(latest)
            generation = self._feedback_seq
            self._set_native_motion(
                {
                    axis: target > initial[axis]
                    for axis, target in desired.items()
                    if target != initial[axis]
                }
            )
            attempted = True

        try:
            async with asyncio.timeout(NATIVE_SEEK_TIMEOUT):
                check_command_start_deadline(preparation_deadline)
                sent_at = time.monotonic()
                _LOGGER.info(
                    "Native 633: requested %s, starting at %s, sending pair %s",
                    targets,
                    initial,
                    pair,
                )
                try:
                    write_task = asyncio.create_task(
                        self._write_native_target(packet, check_snapshot)
                    )
                    try:
                        await asyncio.shield(write_task)
                    except asyncio.CancelledError:
                        if not attempted:
                            # A cancelled command must not later leave the write lock.
                            write_task.cancel()
                        # A dispatched write has its own existing 2 s limit. Learn its
                        # result before allowing STOP and any replacement command.
                        while not write_task.done():
                            try:
                                await asyncio.shield(write_task)
                            except asyncio.CancelledError:
                                pass
                        write_task.result()
                        raise
                except CommandStartExpired:
                    raise
                except TimeoutError as err:
                    if not attempted:
                        raise TimeoutError(
                            "Native 633: BLE write lock timed out; no movement sent"
                        ) from err
                    raise TimeoutError(
                        "Native 633: target write timed out; delivery unknown; no retry"
                    ) from err
                self._feedback_check_link(session)
                accepted_at = time.monotonic()
                _LOGGER.debug("Native 633: GATT write completed in %.3f s", accepted_at - sent_at)
                await self._observe_native_target(
                    session, initial, desired, generation, accepted_at
                )
                completed = True
                _LOGGER.info("Native 633: stable measured position %s", self._feedback_positions)
        finally:
            try:
                if attempted and not completed:
                    _LOGGER.warning(
                        "Native 633: requesting best-effort STOP; physical cancellation of native targets is unverified"
                    )
                    operation_error = sys.exception()
                    # A queued replacement must see a failed STOP on preemption.
                    if isinstance(operation_error, asyncio.CancelledError):
                        operation_error = None
                    try:
                        await self._feedback_stop_cleanup(session, operation_error)
                    except asyncio.CancelledError:
                        # Preemption during a bounded STOP must not hide an already
                        # failed target write or make its unknown delivery replayable.
                        if isinstance(operation_error, Exception):
                            raise operation_error from operation_error.__cause__
                        raise
            finally:
                self._set_native_motion({})

    async def _observe_native_target(
        self,
        session: object,
        initial: dict[str, int],
        desired: dict[str, int],
        generation: int,
        accepted_at: float,
    ) -> None:
        axes = {
            axis: _AxisObservation(initial[axis], target, abs(target - initial[axis]))
            for axis, target in desired.items()
        }
        axis_key = next(iter(axes))
        report_deadline = accepted_at + FIRST_REPORT_AFTER_WRITE_TIMEOUT
        # A paired target can be driven by firmware one axis at a time.
        progress_deadline = accepted_at + NATIVE_NO_PROGRESS_TIMEOUT
        while True:
            self._feedback_check_link(session)
            now = time.monotonic()
            if self._feedback_fresh(axis_key, generation):
                # Include valid notifications received while the GATT write was pending.
                generation = self._feedback_seq
                stamp = self._feedback_stamp
                assert stamp is not None
                # A report that arrived before the ACK must not consume the
                # window for the first report after the ACK.
                if stamp >= accepted_at:
                    report_deadline = stamp + FEEDBACK_MAX_AGE
                current = self._coordinates(self._feedback_raw)
                for axis, observation in axes.items():
                    if observation.observe(axis, current[axis], stamp):
                        progress_deadline = max(stamp, accepted_at) + NATIVE_NO_PROGRESS_TIMEOUT
                if all(observation.settled for observation in axes.values()):
                    return
                self._set_native_motion(
                    {
                        axis: obs.target > obs.initial
                        for axis, obs in axes.items()
                        if not obs.settled and obs.target != obs.initial
                    }
                )
            if now >= report_deadline:
                raise ConnectionError(
                    f"Native 633: live position feedback lost; last coordinates {self._coordinates(self._feedback_raw)}"
                )
            if now >= progress_deadline:
                raise TimeoutError(
                    f"Native 633: no position progress; last coordinates {self._coordinates(self._feedback_raw)}, target {desired}"
                )
            await self._feedback_wait_feedback(
                axis_key, session, min(report_deadline, progress_deadline) - now, generation
            )
