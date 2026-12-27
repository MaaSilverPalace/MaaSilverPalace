"""Bounded, observation-only UI checks shared by Android and PC."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TypeVar

from . import failure_trace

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
) -> tuple[T, T] | None:
    """Return the latest matching pair without sending input.

    Observation zero can reuse the frame that opened this check.
    Missing data clears the previous sample. A moving target replaces it.
    Callers raise on unsafe changes. Consume the latest sample, never old coordinates.
    """
    previous = None
    label = getattr(observe, "__qualname__", "observe").replace(".<locals>", "")
    for index in range(attempts):
        if index:
            wait(interval)
        try:
            current = observe(index)
            confirmed = current is not None and previous is not None and matches(previous, current)
        except Exception:
            failure_trace.event("check", check=label, sample=index + 1, result="blocked")
            raise
        result = ("missing" if current is None else "confirmed" if confirmed
                  else "candidate" if previous is None else "changed")
        failure_trace.event("check", check=label, sample=index + 1, result=result)
        if current is None:
            previous = None
            continue
        if confirmed:
            return previous, current
        previous = current
    failure_trace.event("timeout", check=label, attempts=attempts)
    return None
