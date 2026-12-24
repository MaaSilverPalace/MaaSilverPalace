"""Opt-in stage timing and counters for the performance plan (P0.2).

Off by default. Enable with ``MSA_PROFILE=1`` (optionally plus
``MSA_PROFILE_OUT=<file.json>``) or ``configure(enabled=True, output=...)``.
Only durations and counts are stored: never screenshots or OCR text.

Stages are aggregated by stage name plus dimensions such as ``platform``,
``task``, ``node``, ``capture`` (the screenshot backend actually used) and
``backend`` (the active recognition backend).
"""

from __future__ import annotations

import atexit
import json
import math
import os
import threading
from contextlib import contextmanager
from time import perf_counter

__all__ = [
    "bump",
    "capture_source",
    "clear",
    "combat_flush",
    "combat_frame_mark",
    "combat_input_gate",
    "combat_reset",
    "configure",
    "enabled",
    "node",
    "record",
    "reset",
    "set_task",
    "set_platform",
    "snapshot",
    "span",
    "stage_count",
    "timed_wait",
    "dump",
]

_lock = threading.RLock()
_enabled = os.getenv("MSA_PROFILE", "").strip().lower() not in ("", "0", "false", "off")
_output = os.getenv("MSA_PROFILE_OUT", "").strip()

# name -> list of (unit, values)
_measures: dict[str, list[float]] = {}
_measure_dims: dict[str, tuple[tuple[str, str], ...]] = {}
_units: dict[str, str] = {}
_counters: dict[tuple[str, tuple[tuple[str, str], ...]]] = {}
_calls: dict[str, int] = {}
_context = {"task": "", "node": "", "platform": ""}
_combat: dict[str, float] | None = None


def configure(*, enabled: bool | None = None, output: str | None = None) -> None:
    global _enabled, _output
    if enabled is not None:
        _enabled = bool(enabled)
    if output is not None:
        _output = str(output)


def enabled() -> bool:
    return _enabled


def _normalise(dims):
    base = {k: v for k, v in _context.items() if v}
    base.update(dims)
    return tuple(
        sorted((str(k), "" if v is None else str(v)) for k, v in base.items() if v != "")
    )


def record(name: str, value: float, *, unit: str = "ms", **dims) -> None:
    """Record one duration (or count-like value) under ``name`` and dims."""
    if not _enabled:
        return
    key = f"{name}\0{_normalise(dims)}"
    with _lock:
        _measures.setdefault(key, []).append(float(value))
        _measure_dims[key] = _normalise(dims)
        _units[key] = unit
        _calls[f"{name}"] = _calls.get(name, 0) + 1


def bump(name: str, amount: int = 1, **dims) -> None:
    """Record an event count (for example one recognizer fallback)."""
    if not _enabled:
        return
    key = (name, _normalise(dims))
    with _lock:
        _counters[key] = _counters.get(key, 0) + amount


@contextmanager
def span(name: str, **dims):
    if not _enabled:
        yield
        return
    start = perf_counter()
    try:
        yield
    finally:
        record(name, (perf_counter() - start) * 1000, **dims)


def stage_count(name: str = "recognize.full") -> int:
    """How many times a stage was recorded since the last reset."""
    if not _enabled:
        return 0
    with _lock:
        return _calls.get(name, 0)


def timed_wait(wait):
    """Wrap a Runner wait callable so active waiting is attributed."""

    def measured(*args, **kwargs):
        if not _enabled:
            return wait(*args, **kwargs)
        start = perf_counter()
        try:
            return wait(*args, **kwargs)
        finally:
            record("wait.idle", (perf_counter() - start) * 1000)

    return measured


def set_task(task: str) -> None:
    with _lock:
        _context["task"] = task or ""


def set_platform(platform: str) -> None:
    with _lock:
        _context["platform"] = platform or ""


@contextmanager
def node(name: str):
    """Attribute everything recorded in the block to one pipeline node."""
    with _lock:
        previous = _context["node"]
        _context["node"] = name or ""
    try:
        yield
    finally:
        with _lock:
            _context["node"] = previous


def capture_source(raw, fast_pc: bool = False) -> str:
    """Name the capture backend that actually produced the last frame."""
    source = getattr(raw, "_capture_source", "")
    if source:
        return str(source)
    if getattr(raw, "is_pc", False) is True:
        return "PC"
    return type(raw).__name__


def combat_frame_mark(tick: float, *, backend: str = "") -> None:
    """Start a new combat frame; flush counters for the previous one."""
    global _combat
    if not _enabled:
        return
    reads = stage_count("recognize.full")
    with _lock:
        previous = _combat
        _combat = {"tick": float(tick), "reads": float(reads)}
    if previous is not None:
        _flush(previous, backend=backend, tick=tick)


def combat_flush(*, backend: str = "") -> None:
    global _combat
    if not _enabled:
        return
    with _lock:
        previous = _combat
        _combat = None
    if previous is not None:
        _flush(previous, backend=backend, tick=None)


def combat_reset() -> None:
    """Forget an unfinished combat frame (start of a fight or after an abort)."""
    global _combat
    with _lock:
        _combat = None


def _flush(previous: dict[str, float], *, backend: str, tick: float | None) -> None:
    reads = stage_count("recognize.full")
    dims = {"backend": backend} if backend else {}
    record(
        "combat.full_reads_per_frame",
        reads - previous["reads"],
        unit="count",
        **dims,
    )
    bump("combat.frames", 1, **dims)
    if tick is not None:
        record(
            "combat.scan_interval_ms",
            (float(tick) - previous["tick"]) * 1000,
            **dims,
        )


def combat_input_gate(age: float, *, backend: str = "") -> None:
    """Record how old the frame was when a chosen input was authorized."""
    if not _enabled:
        return
    dims = {"backend": backend} if backend else {}
    record("combat.input_frame_age_ms", float(age) * 1000, **dims)
    if age > 0.8:
        bump("combat.abandoned_frames", 1, **dims)


def reset() -> None:
    global _combat
    with _lock:
        _measures.clear()
        _measure_dims.clear()
        _units.clear()
        _counters.clear()
        _calls.clear()
        _combat = None
        for key in _context:
            _context[key] = ""


def clear() -> None:
    """Drop context only (used when a session ends)."""
    with _lock:
        for key in _context:
            _context[key] = ""


def _percentile(sorted_values: list[float], q: float) -> float:
    index = max(0, min(len(sorted_values) - 1, math.ceil(q / 100 * len(sorted_values)) - 1))
    return sorted_values[index]


def snapshot() -> dict:
    """Aggregated counts and times, ready for JSON output."""
    with _lock:
        measures = {k: list(v) for k, v in _measures.items()}
        dims = dict(_measure_dims)
        units = dict(_units)
        counters = dict(_counters)
    stages = []
    for key, values in sorted(measures.items()):
        name, _ = key.split("\0", 1)
        ordered = sorted(values)
        n = len(ordered)
        stages.append(
            {
                "stage": name,
                "dimensions": dict(dims[key]),
                "count": n,
                "total": round(sum(ordered), 3),
                "mean": round(sum(ordered) / n, 3),
                "p50": round(_percentile(ordered, 50), 3),
                "p95": round(_percentile(ordered, 95), 3),
                "max": round(ordered[-1], 3),
                "unit": units[key],
            }
        )
    return {
        "stages": stages,
        "counters": [
            {"name": name, "dimensions": dict(dim), "count": count}
            for (name, dim), count in sorted(counters.items())
        ],
    }


def dump(path: str | None = None) -> dict:
    """Write the snapshot as JSON; returns it as well."""
    data = snapshot()
    target = path or _output
    if target:
        folder = os.path.dirname(os.path.abspath(target))
        os.makedirs(folder, exist_ok=True)
        with open(target, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
    return data


def _at_exit() -> None:
    if _enabled and _output:
        try:
            dump(_output)
        except OSError:
            pass


atexit.register(_at_exit)
