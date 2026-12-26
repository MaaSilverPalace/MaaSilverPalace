"""Bounded, observation-only UI checks shared by Android and PC."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TypeVar

T = TypeVar("T")


def near(first: Sequence[int], second: Sequence[int], tolerance: int) -> bool:
    """Compare normalized coordinates only after the caller checks control identity."""
    return len(first) == len(second) and all(
        abs(a - b) <= tolerance for a, b in zip(first, second, strict=True)
    )


def stable_pair(
    wait: Callable[[float], None],
    observe: Callable[[int], T | None],
    matches: Callable[[T, T], bool],
    *,
    attempts: int = 6,
    interval: float = .25,
    keep: bool = False,
) -> tuple[T, T] | None:
    """Return the latest matching pair without sending input.

    Observation zero can reuse the frame that opened this check.
    Missing data clears the previous sample. A moving target replaces it.
    Callers raise on unsafe changes. Only existing read-only lookups may keep
    a candidate across a gap. Consume the latest sample, never old coordinates.
    """
    previous = None
    for index in range(attempts):
        if index:
            wait(interval)
        current = observe(index)
        if current is None:
            if not keep:
                previous = None
            continue
        if previous is not None and matches(previous, current):
            return previous, current
        previous = current
    return None
