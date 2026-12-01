"""Bound the age of a movement request until its first GATT write starts."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


class CommandStartExpired(TimeoutError):
    """The first movement write was rejected before transport dispatch."""


def check_command_start_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() >= deadline:
        raise CommandStartExpired("Position command expired before motor control; send a new command")


@dataclass
class _StartBudget:
    deadline: float
    on_dispatch: Callable[[], None] | None
    started: bool = False


_budget: ContextVar[_StartBudget | None] = ContextVar("adjustable_bed_start_budget", default=None)
_pre_write_check: ContextVar[Callable[[], None] | None] = ContextVar(
    "adjustable_bed_pre_write_check", default=None
)


@contextmanager
def verify_before_movement_write(check: Callable[[], None]) -> Iterator[None]:
    token = _pre_write_check.set(check)
    try:
        yield
    finally:
        _pre_write_check.reset(token)


@contextmanager
def command_start_budget(
    deadline: float | None, on_dispatch: Callable[[], None] | None = None
) -> Iterator[_StartBudget | None]:
    budget = None if deadline is None else _StartBudget(deadline, on_dispatch)
    token = _budget.set(budget)
    try:
        yield budget
    finally:
        _budget.reset(token)


def begin_movement_write() -> None:
    """Called under the BLE lock, immediately before dispatch, excluding release writes."""
    budget = _budget.get()
    if budget is not None and not budget.started:
        check_command_start_deadline(budget.deadline)
    check = _pre_write_check.get()
    if check is not None:
        check()
    if budget is not None and not budget.started:
        budget.started = True
        if budget.on_dispatch is not None:
            budget.on_dispatch()
