"""Per-request session context and frame/view cache for MaaFramework pipelines."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field, replace
from pathlib import Path
from time import monotonic
from typing import Any

from .. import screens
from ..adb import DeviceError, FocusLost
from ..flow import Manual, Runner
from ..states import State, identify
from ..vision import USER, View


class Stopped(Exception):
    """Shared by callback threads and both worker entry points."""


def is_stopped(exc: BaseException | None) -> bool:
    """Return True if exc represents a stop/cancel request (including PC F10)."""
    if exc is None:
        return False
    if isinstance(exc, Stopped):
        return True
    return isinstance(exc, DeviceError) and "F10" in str(exc)


@dataclass
class FrameSnapshot:
    frame_id: int
    raw: Any
    viewport: Any = None


class FrameCache:
    """Shares one captured frame across multi-branch CustomRecognition calls.

    Invalidated immediately on every new screenshot, input, or viewport change.
    Preserves raw PIL.Image metadata (msa_content_height, msa_bgr) that would
    otherwise be lost across MaaFramework's C image buffer copy.
    """

    def __init__(self):
        self._seq = 0
        self.snapshot: FrameSnapshot | None = None
        self._views: dict[tuple, tuple[View, State]] = {}
        self._reported_key: tuple | None = None
        self._suppress_invalidate = False
        self._preserve_once = False

    def begin_cycle(self) -> None:
        """Start a new MaaFramework recognition cycle.

        Clears any previous snapshot unless preserve_once() was explicitly
        requested by the immediately preceding action that already observed
        the target frame.
        """
        if self._preserve_once:
            self._preserve_once = False
            return
        self.invalidate()

    def preserve_once(self) -> None:
        self._preserve_once = True

    def store(self, raw: Any, viewport: Any = None) -> FrameSnapshot:
        self._seq += 1
        self.snapshot = FrameSnapshot(self._seq, raw, viewport)
        self._views.clear()
        self._reported_key = None
        self._preserve_once = False
        return self.snapshot

    def store_observed(
        self,
        runner: Runner,
        view: View,
        state: State | None = None,
        *,
        raw: Any = None,
        preserve_once: bool = True,
    ) -> FrameSnapshot:
        """Populate cache from an already-observed View (zero duplicate capture)."""
        viewport = getattr(runner.device, "current", None)
        snap = self.store(raw, viewport)
        resolved = state if state is not None else _classify_state(runner, view)
        last_key = runner.last_state.key if runner.last_state else ""
        cache_key = (
            snap.frame_id,
            snap.viewport,
            (),
            False,
            runner.task,
            last_key if last_key == "coffee_wait" else "",
        )
        self._views[cache_key] = (view, resolved)
        self._reported_key = (
            snap.frame_id,
            resolved.key,
            resolved.summary,
            resolved.mode,
        )
        if preserve_once:
            self._preserve_once = True
        return snap

    def invalidate(self) -> None:
        if self._suppress_invalidate:
            return
        self.snapshot = None
        self._views.clear()
        self._reported_key = None
        self._preserve_once = False

    def capture_fresh(self, runner: Runner) -> FrameSnapshot:
        """Capture directly through runner.device and populate the snapshot."""
        self.invalidate()
        self._suppress_invalidate = True
        try:
            raw = runner.device.screenshot()
        finally:
            self._suppress_invalidate = False
        viewport = getattr(runner.device, "current", None)
        return self.store(raw, viewport)

    def observe(
        self,
        runner: Runner,
        *,
        accepted_entrances: tuple[str, ...] = (),
        accept_update: bool = False,
        raise_manual: bool = False,
        report: bool = True,
        fresh: bool = False,
    ) -> tuple[View, State]:
        if fresh or self.snapshot is None:
            self.capture_fresh(runner)
        snap = self.snapshot
        assert snap is not None
        last_key = runner.last_state.key if runner.last_state else ""
        cache_key = (
            snap.frame_id,
            snap.viewport,
            tuple(sorted(accepted_entrances)),
            bool(accept_update),
            runner.task,
            last_key if last_key == "coffee_wait" else "",
        )
        cached = self._views.get(cache_key)
        if cached is not None:
            view, state = cached
        else:
            if snap.raw is None:
                snap = self.capture_fresh(runner)
                cache_key = (
                    snap.frame_id,
                    snap.viewport,
                    tuple(sorted(accepted_entrances)),
                    bool(accept_update),
                    runner.task,
                    last_key if last_key == "coffee_wait" else "",
                )
            view = runner.vision.read(snap.raw)
            state = _classify_state(
                runner,
                view,
                accepted_entrances=accepted_entrances,
                accept_update=accept_update,
            )
            self._views[cache_key] = (view, state)

        if report:
            report_key = (snap.frame_id, state.key, state.summary, state.mode)
            if self._reported_key != report_key:
                self._reported_key = report_key
                runner.report(state)

        if raise_manual and state.mode == "manual":
            raise Manual(state.label + "，请在游戏中手动处理")
        return view, state


def _classify_state(
    runner: Runner,
    view: View,
    *,
    accepted_entrances: tuple[str, ...] = (),
    accept_update: bool = False,
) -> State:
    """Mirror Runner.observe() state transitions without side effects."""
    state = identify(view)
    if (
        runner.task == "activity"
        and runner.last_state
        and runner.last_state.key == "coffee_wait"
        and state.key in ("coffee_beans", "coffee_mix")
    ):
        state = runner.last_state
    if (
        state.key in accepted_entrances
        and runner.task == "enter"
        and state.key in ("battle_stage", "battle_map")
        and state.key == view.scene
    ):
        state = replace(state, mode="ready")
    if (
        accept_update
        and runner.task == "enter"
        and (
            state.key == "confirm_download"
            or (
                state.key in {"download", "verify", "unknown"}
                and screens.update_download(view)
            )
        )
    ):
        state = State("confirm_download", "核对游戏资源下载", "wait")
    if accept_update and state.key == "restart" and runner.task == "enter":
        state = replace(
            state, label="更新完成 · 核对重启提示", mode="wait", hint=""
        )
    return state


@dataclass
class PipelineSession:
    """All mutable per-request state shared across pipeline recognizers & actions."""

    runner: Runner
    request: dict[str, Any]
    root: Path = field(default_factory=lambda: USER)
    cache: FrameCache = field(default_factory=FrameCache)

    # Resolved platform & request intent
    op: str = "run"
    is_pc: bool = False
    platform: str = "Android"
    queue: list[str] = field(default_factory=list)
    battle: Any = None
    intent: str | None = None

    # Queue-level state (previously locals in Runner.run)
    current_index: int = 0
    current_task: str = ""
    in_warrant: bool = False
    can_recover: bool = False
    checking_daily: bool = False
    overall_result: str = "done"
    reached_end: bool = False

    # Per-task & terminal business outcomes
    task_results: dict[str, tuple[str, str]] = field(default_factory=dict)
    terminal: tuple[str, str] | None = None
    subgraph_result: dict[str, Any] = field(default_factory=dict)
    scratch: dict[str, Any] = field(default_factory=dict)

    # Cross-C-boundary exception capture
    error: BaseException | None = None
    abort_requested: bool = False
    _error_lock: threading.Lock = field(
        default_factory=threading.Lock, repr=False, compare=False
    )

    def __post_init__(self):
        self.op = self.request.get("op", "run")
        self.is_pc = getattr(self.runner.device, "is_pc", False) is True
        self.platform = "PC" if self.is_pc else "Android"

    @property
    def simulated_clock(self) -> bool:
        return self.runner.clock is not monotonic

    def capture_error(self, exc: BaseException) -> None:
        """Record exception safely without allowing it to cross C callbacks."""
        if is_stopped(exc) and not isinstance(exc, Stopped):
            exc = Stopped()
        with self._error_lock:
            # Priority: Stopped > FocusLost > first recorded error
            if (
                self.error is None
                or (is_stopped(exc) and not is_stopped(self.error))
                or (
                    isinstance(exc, FocusLost)
                    and not isinstance(self.error, (Stopped, FocusLost))
                )
            ):
                self.error = exc
            self.abort_requested = True

    def clear_error(self) -> None:
        with self._error_lock:
            self.error = None
            self.abort_requested = False

    def record_task(self, task: str, status: str, message: str) -> None:
        self.task_results[task] = (status, message)
        self.terminal = (status, message)

    def clear_scratch(self, prefix: str | None = None) -> None:
        if prefix is None:
            self.scratch.clear()
            return
        for key in [k for k in self.scratch if k.startswith(prefix)]:
            self.scratch.pop(key, None)
