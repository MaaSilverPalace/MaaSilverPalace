"""MaaFramework 6.0.0 orchestration engine, CaptureController, and cancel bridge."""

from __future__ import annotations

import threading
from contextlib import suppress
from pathlib import Path
from typing import Any

import numpy as np
from maa.controller import CustomController
from maa.define import LoggingLevelEnum
from maa.resource import Resource
from maa.tasker import Tasker

from .. import failure_trace
from ..adb import DeviceError, FocusLost
from ..flow import NAMES, Manual, PageTimeout, Runner
from ..states import inactive
from ..vision import USER
from .actions import CallbackRegistry, SafeAction, finish_task, register_base_actions
from .context import PipelineSession, Stopped, is_stopped
from .recognition import SafeRecognition, register_base_recognitions
from .routes import (
    PIPELINE_DIR,
    TASK_ENTRY_NODES,
    compile_request,
    load_pipeline_graph,
    validate_pipeline_graph,
)

_DUMMY_FRAME = np.zeros((16, 16, 3), dtype=np.uint8)
_active_lock = threading.Lock()
_active_taskers: dict[Tasker, PipelineSession] = {}
_engine_cache_lock = threading.Lock()
_engine_cache: dict[tuple[str, CallbackRegistry, tuple[tuple[str, int], ...]], _CachedEngine] = {}


class _SessionBox:
    def __init__(self, session: PipelineSession | None = None):
        self.current = session

    def get(self) -> PipelineSession:
        if self.current is None:
            raise RuntimeError("MaaFramework 编排会话未初始化")
        return self.current


class _CachedEngine:
    def __init__(
        self,
        tasker: Tasker,
        resource: Resource,
        controller: CaptureController,
        box: _SessionBox,
    ):
        self.tasker = tasker
        self.resource = resource
        self.controller = controller
        self.box = box
        self.run_lock = threading.Lock()


def request_stop() -> None:
    """Thread-safe non-blocking stop hook called from watcher/F10 threads."""
    with _active_lock:
        targets = list(_active_taskers)
        for session in _active_taskers.values():
            # post_stop can complete without another callback to observe cancellation.
            session.capture_error(Stopped())
    for tasker in targets:
        with suppress(Exception):
            tasker.post_stop()


def clear_engine_cache() -> None:
    """Release cached orchestration engines (useful in tests or shutdown)."""
    with _engine_cache_lock:
        _engine_cache.clear()


class CaptureController(CustomController):
    """Read-only CustomController feeding ScreenDevice frames into FrameCache."""

    def __init__(self, box: _SessionBox):
        super().__init__()
        self._box = box

    def connect(self) -> bool:
        return True

    def request_uuid(self) -> str:
        session = self._box.current
        platform = session.platform if session else "MSA"
        return f"MSA-Pipeline-{platform}"

    def screencap(self) -> np.ndarray | None:
        session = self._box.get()
        if session.abort_requested or session.error is not None:
            return None
        try:
            session.runner.wait(0)
            session.cache.begin_cycle()
            return _DUMMY_FRAME
        except BaseException as exc:  # noqa: BLE001 - C callback boundary
            session.capture_error(exc)
            return None

    # Explicitly disable all framework-level direct inputs; inputs must go through ScreenDevice.
    def click(self, x: int, y: int) -> bool:
        return False

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration: int) -> bool:
        return False

    def touch_down(self, contact: int, x: int, y: int, pressure: int) -> bool:
        return False

    def touch_move(self, contact: int, x: int, y: int, pressure: int) -> bool:
        return False

    def touch_up(self, contact: int) -> bool:
        return False

    def click_key(self, keycode: int) -> bool:
        return False

    def input_text(self, text: str) -> bool:
        return False

    def start_app(self, intent: str) -> bool:
        return False

    def stop_app(self, intent: str) -> bool:
        return False


def build_base_registry() -> CallbackRegistry:
    registry = CallbackRegistry()
    register_base_recognitions(registry)
    register_base_actions(registry)
    return registry


def _dir_signature(target_dir: Path) -> tuple[tuple[str, int], ...]:
    if not target_dir.exists():
        return ()
    return tuple(
        (str(p.relative_to(target_dir)), p.stat().st_mtime_ns)
        for p in sorted(target_dir.rglob("*.json"))
    )


def _get_or_build_engine(
    registry: CallbackRegistry,
    pipeline_dir: Path | None = None,
) -> _CachedEngine:
    target_dir = (pipeline_dir or PIPELINE_DIR).resolve()
    key = (str(target_dir), registry, _dir_signature(target_dir))
    with _engine_cache_lock:
        cached = _engine_cache.get(key)
        if cached is not None:
            return cached

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_on_error(False)

    box = _SessionBox()
    resource = Resource()
    for name, handler in registry.recognitions.items():
        if not resource.register_custom_recognition(
            name, SafeRecognition(box.get, handler)
        ):
            raise RuntimeError(f"注册自定义识别回调失败：{name}")
    for name, handler in registry.actions.items():
        if not resource.register_custom_action(name, SafeAction(box.get, handler)):
            raise RuntimeError(f"注册自定义动作回调失败：{name}")

    load_job = resource.post_pipeline(target_dir).wait()
    if not load_job.succeeded:
        raise RuntimeError(f"加载 MaaFramework 任务图失败：{target_dir}")

    controller = CaptureController(box)
    controller.set_screenshot_use_raw_size(True)
    if not controller.post_connection().wait().succeeded:
        raise RuntimeError("MaaFramework 编排控制器连接失败")

    tasker = Tasker()
    tasker.set_reco_image_raw(False)
    tasker.set_reco_image_draws(False)
    tasker.set_reco_image_cache_limit(0)
    if not tasker.bind(resource, controller):
        raise RuntimeError("MaaFramework 编排任务器绑定失败")

    engine = _CachedEngine(tasker, resource, controller, box)
    with _engine_cache_lock:
        # Evict stale signatures for the same directory/registry pair.
        for old_key in [
            k for k in _engine_cache if k[0] == key[0] and k[1] == key[1]
        ]:
            _engine_cache.pop(old_key, None)
        _engine_cache[key] = engine
    return engine


def execute_graph(
    session: PipelineSession,
    entry: str,
    override: dict[str, Any],
    registry: CallbackRegistry,
    *,
    pipeline_dir: Path | None = None,
) -> tuple[bool, PipelineSession]:
    """Execute one top-level Tasker.post_task with full lifecycle & cache guards."""
    engine = _get_or_build_engine(registry, pipeline_dir=pipeline_dir)
    previous_invalidator = None
    has_invalidator = hasattr(session.runner.device, "set_invalidator")
    with engine.run_lock:
        engine.box.current = session
        if has_invalidator:
            previous_invalidator = session.runner.device.set_invalidator(
                session.cache.invalidate
            )
        with _active_lock:
            _active_taskers[engine.tasker] = session
        try:
            try:
                session.runner.wait(0)
            except BaseException as exc:  # noqa: BLE001
                session.capture_error(exc)
                return False, session
            job = engine.tasker.post_task(entry, override).wait()
            return bool(job.succeeded), session
        finally:
            with _active_lock:
                _active_taskers.pop(engine.tasker, None)
            with suppress(Exception):
                engine.tasker.clear_cache()
            engine.box.current = None
            if has_invalidator:
                session.runner.device.set_invalidator(previous_invalidator)


def run_pipeline(
    runner: Runner,
    data: dict[str, Any],
    *,
    root: Path | None = None,
    registry: CallbackRegistry | None = None,
    pipeline_dir: Path | None = None,
) -> str:
    """Unified MaaFramework Pipeline entry point for all interactive tasks."""
    from . import build_default_registry

    active_registry = registry or build_default_registry()
    target_dir = pipeline_dir or PIPELINE_DIR
    graph = load_pipeline_graph(target_dir)
    issues = validate_pipeline_graph(graph, active_registry)
    if issues:
        raise RuntimeError("任务图静态校验失败：" + "；".join(issues[:5]))

    session = PipelineSession(runner=runner, request=data, root=root or USER)
    entry, override = compile_request(session, graph)
    if session.op == "run" and not session.queue:
        return "done"
    if entry not in graph:
        raise RuntimeError(f"任务图缺少入口节点：{entry}")

    # A pipeline request may reuse a Runner. Graph retries share this request only.
    runner._run_ledger = None
    session.trace = failure_trace.FailureTrace(runner, session.root, session.op)
    with failure_trace.recording(session.trace):
        try:
            return _run_session(session, entry, override, active_registry, target_dir)
        except Exception as exc:
            if not is_stopped(exc):
                session.trace.save("failed", str(exc))
            raise
        finally:
            session.trace = None


def _run_session(session, entry, override, active_registry, target_dir):
    runner, data = session.runner, session.request
    if session.op != "run":
        succeeded, session = execute_graph(
            session, entry, override, active_registry, pipeline_dir=target_dir
        )
        result = _finalize_outcome(session, succeeded)
        if result in ("done", "skip") and runner.monthly_unconfirmed:
            failure_trace.fail("manual", "月卡已点击，未看到奖励回执", task="enter")
            runner.emit("task", task="enter", status="manual", message="月卡已点击，未看到奖励回执")
            return "manual"
        return result

    # For `run`, execute the full compiled queue in a single top-level task,
    # resuming on eligible single-shot crash recovery or after a failed task.
    current_entry = entry
    while True:
        session.reached_end = False
        succeeded, session = execute_graph(
            session, current_entry, override, active_registry, pipeline_dir=target_dir
        )
        exc = session.error
        if exc is None:
            result = _finalize_outcome(session, succeeded)
            check_resources = data.get("reportSchedule") is True
            if result == "done" and check_resources:
                result = _check_resources(runner)
            if result == "done" and runner.monthly_unconfirmed:
                failure_trace.fail("manual", "月卡已点击，未看到奖励回执", task="enter")
                runner.emit("task", task="enter", status="manual",
                            message="月卡已点击，未看到奖励回执，未自动关闭游戏")
                return "manual"
            if result == "done" and (len(session.queue) > 1 or check_resources) and data.get("closeAfterRun") is True:
                return _close_after_run(runner)
            return result
        if is_stopped(exc):
            raise exc

        task = session.current_task or (
            session.queue[session.current_index]
            if session.current_index < len(session.queue)
            else "enter"
        )

        # Recover only a confirmed crash. Losing focus is not authorization to relaunch.
        if isinstance(exc, FocusLost) and _can_recover_task(session, task):
            try:
                if session.is_pc:
                    _prepare_pc_recovery(session, task)
                else:
                    _prepare_android_recovery(session, task)
            except (Manual, DeviceError, FocusLost) as rec_exc:
                session.clear_error()
                session.capture_error(rec_exc)
                return _finalize_outcome(session)
            session.clear_error()
            if task == "enter":
                session.scratch["enter.recovering"] = True
                session.scratch["enter.silent_begin"] = True
                current_entry = TASK_ENTRY_NODES["enter"]
                continue
            # Re-run enter in recovering mode, then resume the interrupted task.
            session.scratch["enter.recovering"] = True
            session.scratch["enter.silent_begin"] = True
            session.scratch["enter.silent_finish"] = True
            session.scratch["enter.override_next_task"] = (
                "warrant" if task == "battle" and runner.daily_stage else task
            )
            enter_only = dict(override)
            enter_only["Enter_Done"] = {"next": ["Run_End"]}
            session.reached_end = False
            ok, session = execute_graph(
                session,
                TASK_ENTRY_NODES["enter"],
                enter_only,
                active_registry,
                pipeline_dir=target_dir,
            )
            session.scratch.pop("enter.recovering", None)
            session.scratch.pop("enter.override_next_task", None)
            session.scratch.pop("enter.silent_begin", None)
            session.scratch.pop("enter.silent_finish", None)
            if session.error is not None or not ok or not session.reached_end or "enter" not in session.task_results:
                return _finalize_outcome(session, False)
            if task == "battle":
                runner.log("已恢复游戏，重新核对当日纪事")
            else:
                runner.log(f"游戏已恢复，继续{NAMES[task]}")
            session.scratch[f"{task}.silent_begin"] = True
            session.scratch[f"{task}.recovered_resume"] = True
            current_entry = TASK_ENTRY_NODES[task]
            continue

        if _handoff(session, task, exc):
            current_entry = TASK_ENTRY_NODES[session.queue[session.current_index + 1]]
            continue
        return _finalize_outcome(session)


def _handoff(session: PipelineSession, task: str, exc: BaseException) -> bool:
    """Skip a missed entry, or wait for an already-settled activity to exit."""
    runner = session.runner
    leaving = session.scratch.get("activity.leaving") == task
    opening = (isinstance(exc, PageTimeout) and task not in session.task_results
               and task in {"mail", "sign", "estate", "warrant"})
    if not isinstance(exc, Manual) or not (leaving or opening):
        return False

    if (session.current_index + 1 >= len(session.queue) or runner.task != task
            or runner.claim_started or runner.battle_pending or runner.monthly_unconfirmed
            or (task == "sign" and "sign.claim_deadline" in session.scratch)
            or (task == "warrant" and runner.daily_stage)):
        return False
    book = runner._run_ledger
    if book and (runner.serial != book.serial or book.has_unresolved()):
        return False

    # Preserve the failing page before any new capture. A submitted exit must
    # not cause another Esc, tap or replay of the business operation.
    failure_trace.fail("manual", str(exc), task=task)
    session.cache.invalidate()
    if not runner._daily_handoff(home_only=leaving):
        return False
    session.clear_error()
    session.in_warrant = False
    if leaving:
        session.scratch.pop("activity.leaving")
        runner.log(f"{NAMES[task]}已确认返回，继续下一项")
    else:
        finish_task(session, task, "manual", f"{exc} · 已安全返回，继续下一项")
    return True


def _check_resources(runner: Runner) -> str:
    from .. import energy_clock, leisure

    runner.emit("task", task="resources", status="running", message="正在检查精力和空闲行程")
    missing = []
    failure_trace.begin("resources", "energy_clock")
    if not energy_clock.report(runner):
        missing.append("精力")
        failure_trace.fail("manual", "未能核实精力", task="resources")
    failure_trace.begin("resources", "leisure")
    if not leisure.report(runner):
        missing.append("空闲行程")
        failure_trace.fail("manual", "未能核实空闲行程", task="resources")
    if missing:
        runner.emit("task", task="resources", status="manual", message="未能核实" + "和".join(missing))
        return "manual"
    runner.emit("task", task="resources", status="done", message="已核实精力和空闲行程")
    return "done"


def _close_after_run(runner: Runner) -> str:
    """Only a successfully completed queue may request a client shutdown."""
    runner.wait(0)
    failure_trace.begin("exit", "close_game")
    runner.emit("task", task="exit", status="running", message="正在关闭游戏")
    try:
        runner.device.close_game()
    except DeviceError as exc:
        if is_stopped(exc):
            raise Stopped() from exc
        failure_trace.fail("manual", str(exc), task="exit")
        runner.emit("task", task="exit", status="manual", message=str(exc))
        return "manual"
    runner.emit("task", task="exit", status="done", message="游戏已关闭")
    return "done"


def _can_recover_task(session: PipelineSession, task: str) -> bool:
    runner = session.runner
    if (not session.can_recover or runner.recovered or runner.claim_started
            or runner.battle_pending or runner.monthly_unconfirmed):
        return False
    if task == "enter" and runner.sent.get("monthly_card_claim"):
        return False
    if session.is_pc:
        return (task in {"enter", "mail", "sign", "estate", "warrant"}
                and runner.last_state is not None
                and runner.device.exit_reason() == 4)
    if task == "enter":
        return runner.last_state is not None
    if task == "battle":
        return bool(
            runner.daily_stage
            and runner.daily_window is None
            and not runner.round_number
        )
    return task in ("mail", "sign", "estate", "warrant")


def _prepare_pc_recovery(session: PipelineSession, task: str) -> None:
    """At most one cold restart, before any unresolved daily submission."""
    runner = session.runner
    runner.wait(0)
    if not _can_recover_task(session, task):
        raise Manual("未确认 PC 异常退出或已有操作待核对，未重启")
    runner.recovered = True
    runner.log(f"PC 客户端异常退出，重新核实窗口后继续{NAMES[task]}，仅恢复一次")
    session.cache.invalidate()
    runner.device.recover_client(runner.vision)
    session.cache.invalidate()
    if not runner.device.foreground():
        raise Manual("重启后未确认 PC 客户端在前台，已停止")


def _prepare_android_recovery(session: PipelineSession, task: str) -> None:
    """Confirm Android crash -> HOME launcher, then mark single recovery used."""
    from ..states import State

    runner = session.runner
    state = inactive(runner.device)
    runner.report(state)
    if state.key != "crash":
        raise Manual(state.label + "，已停止操作")
    if runner.claim_started:
        raise Manual(state.label + "，领取结果不明，不会重复点击")
    deadline = runner.clock() + 12
    while True:
        launcher = runner.device.at_launcher()
        if launcher is True:
            break
        if launcher is not None or runner.clock() >= deadline:
            raise Manual(state.label + "，未确认安卓桌面，已停止操作")
        runner.report(State("crash_wait_home", "游戏异常退出 · 等待安卓桌面", "wait"))
        runner.wait(0.5)
    runner.recovered = True
    runner.report(State("recover_daily", "游戏异常退出 · 准备恢复日常", "wait"))
    target_label = NAMES["enter"] if task == "battle" else NAMES[task]
    runner.log(f"将重启游戏并继续{target_label}，本轮仅恢复一次")
    runner.wait(1.5)


def _finalize_outcome(session: PipelineSession, succeeded: bool = False) -> str:
    """Translate session error / terminal state into MSA desktop status."""
    exc = session.error
    if exc is not None:
        if is_stopped(exc):
            raise exc
        status = "manual" if isinstance(exc, (Manual, FocusLost)) or (
            session.op == "practice" and isinstance(exc, DeviceError)
        ) else "failed"
        failure_trace.fail(status, str(exc), task=session.current_task or session.op)
        if session.op in ("activity", "growth", "locate"):
            if isinstance(exc, Manual):
                message = str(exc)
                kind = session.scratch.get("activity.kind")
                if kind and (progress := session.scratch.get(f"{kind}.progress")):
                    message = f"{progress} · 后续已停止 · {message}"
                session.runner.emit("error", message=message)
                return "manual"
            raise exc
        if session.op == "practice":
            if isinstance(exc, (DeviceError, Manual)):
                session.runner.emit(
                    "task", task="practice", status="manual", message=str(exc)
                )
                return "manual"
            raise exc
        # op == "run"
        task = session.current_task or (session.queue[0] if session.queue else "enter")
        if not isinstance(exc, (Manual, DeviceError)):
            raise exc
        message = str(exc)
        if isinstance(exc, FocusLost):
            state = inactive(session.runner.device)
            session.runner.report(state)
            message = str(exc) if session.is_pc and state.key == "away" else state.label + "，已停止操作"
            if session.runner.claim_started or session.runner.battle_pending:
                message = state.label + "，领取结果不明，不会重复点击"
        if session.scratch.get("activity.leaving") == task:
            message = f"{NAMES[task]}结果已记录，退出页面失败 · {message}"
            session.runner.log(message)
            session.runner.emit("notice", message=message)
        else:
            if progress := session.scratch.get(f"{task}.progress"):
                message = f"{progress} · 后续已停止 · {message}"
            session.runner.emit("task", task=task, status=status, message=message)
        return status

    missing = next((k for k in session.queue if k not in session.task_results), None)
    if not succeeded or session.terminal is None or (
        session.op == "run" and (not session.reached_end or missing is not None)
    ):
        task = missing or session.current_task or session.op
        failure_trace.fail("failed", "任务流程未产生有效终态", task=task)
        if session.op == "practice" or (session.op == "run" and missing is not None):
            label = NAMES.get(task, task)
            session.runner.emit(
                "task",
                task=task,
                status="failed",
                message=f"{label}未产生有效终态",
            )
        else:
            session.runner.emit("error", message="任务流程未正常结束，请核对运行记录")
        return "failed"

    if session.op == "run":
        return session.overall_result
    status, _message = session.terminal
    return status
