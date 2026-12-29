"""Bounded, observation-only UI checks shared by Android and PC."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextvars import ContextVar

from . import failure_trace

_epoch = ContextVar("observation_epoch", default=0)
_last_window_change = ContextVar("last_window_change", default=0)


def observation_epoch() -> int:
    return _epoch.get()


def window_interrupted_since(epoch: int) -> bool:
    return _last_window_change.get() > epoch


def reset_observations(*, layout_only=False) -> None:
    """Discard every stale sample, even if only the in-game layout changed."""
    _epoch.set(_epoch.get() + 1)
    if not layout_only:
        _last_window_change.set(_epoch.get())


def near(first: Sequence[int], second: Sequence[int], tolerance: int) -> bool:
    """Compare normalized coordinates only after the caller checks control identity."""
    return len(first) == len(second) and all(
        abs(a - b) <= tolerance for a, b in zip(first, second, strict=True)
    )


def stable_pair[T](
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
    epoch = observation_epoch()
    label = getattr(observe, "__qualname__", "observe").replace(".<locals>", "")
    limit = attempts
    # A late window interruption can require one new pair, never a full restart.
    for index in range(attempts + 2):
        if index >= limit:
            break
        if index:
            wait(interval)
        try:
            current = observe(index)
            observed = observation_epoch()
            if epoch != observed:
                previous = None
            confirmed = current is not None and previous is not None and matches(previous, current)
            if epoch != observation_epoch():
                epoch = observation_epoch()
                limit = attempts + 2
                if epoch != observed:  # visibility check interrupted this match
                    current, confirmed = None, False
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
    failure_trace.event("timeout", check=label, attempts=limit)
    return None
