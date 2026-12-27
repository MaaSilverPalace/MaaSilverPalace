"""CustomAction registry, safe ctypes wrappers, subgraph runner, and base actions."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import suppress
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from .. import failure_trace
from .context import PipelineSession
from .recognition import RecognitionHandler

ActionHandler = Callable[
    [PipelineSession, Context, CustomAction.RunArg, dict[str, Any]],
    Any,
]


def _parse_param(raw: str | None) -> dict[str, Any]:
    if not raw or raw == "null":
        return {}
    data = json.loads(raw)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise TypeError("custom_action_param 必须为 JSON 对象")
    return data


class CallbackRegistry:
    """Central registry preventing duplicate callback names across domain handlers."""

    def __init__(self):
        self.recognitions: dict[str, RecognitionHandler] = {}
        self.actions: dict[str, ActionHandler] = {}

    def register_recognition(self, name: str, handler: RecognitionHandler) -> None:
        if name in self.recognitions:
            raise ValueError(f"重复注册自定义识别器：{name}")
        self.recognitions[name] = handler

    def register_action(self, name: str, handler: ActionHandler) -> None:
        if name in self.actions:
            raise ValueError(f"重复注册自定义动作：{name}")
        self.actions[name] = handler

    def has_recognition(self, name: str) -> bool:
        return name in self.recognitions

    def has_action(self, name: str) -> bool:
        return name in self.actions


class SafeAction(CustomAction):
    """Wraps a Python action handler with wait(0) check and C-boundary error capture."""

    def __init__(self, session_getter: Callable[[], PipelineSession], handler: ActionHandler):
        super().__init__()
        self._get_session = session_getter
        self._handler = handler

    def run(
        self,
        context: Context,
        argv: CustomAction.RunArg,
    ) -> CustomAction.RunResult:
        session = self._get_session()
        if session.abort_requested or session.error is not None:
            return CustomAction.RunResult(success=False)
        try:
            session.runner.wait(0)
            params = _parse_param(argv.custom_action_param)
            # Domain helpers such as combat_nav also navigate through Runner.
            # Nested Context.run_task callbacks temporarily own a different context.
            runner = session.runner
            previous = runner.pipeline_navigation
            runner.pipeline_navigation = (session, context)
            try:
                from .. import profiling

                node = getattr(argv, "node_name", "")
                with profiling.node(node), failure_trace.recording(session.trace, node):
                    result = self._handler(session, context, argv, params)
            finally:
                runner.pipeline_navigation = previous
            success = True if result is None else bool(result)
            return CustomAction.RunResult(success=success)
        except BaseException as exc:  # noqa: BLE001 - C callback boundary
            session.capture_error(exc)
            with suppress(Exception):
                context.tasker.post_stop()
            return CustomAction.RunResult(success=False)


def run_subgraph(
    session: PipelineSession,
    context: Context,
    entry: str,
    pipeline_override: dict[str, Any] | None = None,
) -> tuple[Any, dict[str, Any]]:
    """Run a synchronous sub-graph inside an action via Context.run_task().

    Always checks session.error after return and surfaces the sub-graph's
    explicit business result dict rather than trusting TaskDetail alone.
    """
    previous = session.subgraph_result
    session.subgraph_result = {}
    try:
        detail = context.run_task(entry, pipeline_override or {})
        result = dict(session.subgraph_result)
    finally:
        session.subgraph_result = previous
    if session.error is not None:
        raise session.error
    if detail is None or not detail.status.succeeded or not result.get("status"):
        raise RuntimeError(f"子流程 {entry} 未正常结束")
    return detail, result


def set_next(context: Context, node: str, targets: list[str]) -> None:
    """Fail before MaaFramework can follow a stale next list."""
    if not context.override_next(node, targets):
        raise RuntimeError(f"任务节点 {node} 未能切换到 {', '.join(targets)}，已停止")


def _run_end(session: PipelineSession, *_args: Any) -> bool:
    session.reached_end = True
    return True


def _noop(
    _session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return True


def _record_result(
    session: PipelineSession,
    _context: Context,
    argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    status = params.get("status", "done")
    message = params.get("message", "")
    task = params.get("task") or session.current_task or session.op
    if params.get("subgraph"):
        session.subgraph_result.update(
            status=status, message=message, node=argv.node_name
        )
    else:
        session.record_task(task, status, message)
    return True


def _start_timer(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    key = params.get("timer", "deadline")
    seconds = params.get("seconds")
    if seconds is None:
        kind = params.get("kind", "page")
        if kind == "startup":
            seconds = session.runner.timeout
        else:
            seconds = session.runner.timing.page_seconds
    session.scratch[key] = session.runner.clock() + float(seconds)
    return True


def _poll_wait(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    seconds = params.get("seconds")
    if seconds is None:
        seconds = session.runner.timing.poll_ms / 1000
    session.cache.invalidate()
    session.runner.wait(float(seconds))
    return True


def begin_task(session: PipelineSession, task: str, *, checking_daily: bool = False) -> None:
    """Standard entry bookkeeping for each task in the `run` queue."""
    from ..flow import NAMES

    runner = session.runner
    if session.trace:
        session.trace.begin(task)
    runner.task = task
    runner.claim_started = False
    session.current_task = task
    session.terminal = None
    session.task_results.pop(task, None)
    if task in session.queue:
        session.current_index = session.queue.index(task)
    session.checking_daily = checking_daily
    silent_begin = session.scratch.pop(f"{task}.silent_begin", False)
    preserved = {
        k: session.scratch[k]
        for k in (
            f"{task}.silent_finish",
            f"{task}.recovering",
            f"{task}.override_next_task",
            f"{task}.recovered_resume",
        )
        if k in session.scratch
    }
    session.clear_scratch(f"{task}.")
    session.scratch.update(preserved)
    if not silent_begin:
        runner.emit(
            "task",
            task=task,
            status="running",
            message="正在执行" + NAMES.get(task, task),
        )


def finish_task(
    session: PipelineSession,
    task: str,
    status: str | None = None,
    message: str | None = None,
) -> None:
    """Standard completion bookkeeping & desktop event emission for `run` tasks."""
    if status is None:
        stored = session.scratch.get(f"{task}.result")
        if stored is None:
            raise RuntimeError(f"任务 {task} 缺少业务终态")
        status, message = stored
    message = message or ""
    session.record_task(task, status, message)
    if status == "failed":
        session.overall_result = "failed"
    elif session.overall_result == "done" and (
        status == "manual"
        or (task == "battle" and session.runner.single_stage and status in {"limited", "quota"})
    ):
        session.overall_result = "manual"
    if not session.scratch.pop(f"{task}.silent_finish", False):
        session.runner.emit("task", task=task, status=status, message=message)


def _begin_task_action(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    task = params["task"]
    begin_task(session, task, checking_daily=bool(params.get("checking_daily", False)))
    return True


def _finish_task_action(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    task = params.get("task") or session.current_task
    finish_task(session, task, params.get("status"), params.get("message"))
    return True


def _platform_route(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> Any:
    """Read-only helper used by DirectHit-free platform switch nodes if needed."""
    return None


def register_base_actions(registry: CallbackRegistry) -> None:
    registry.register_action("MSA_RunEnd", _run_end)
    registry.register_action("MSA_Noop", _noop)
    registry.register_action("MSA_RecordResult", _record_result)
    registry.register_action("MSA_StartTimer", _start_timer)
    registry.register_action("MSA_PollWait", _poll_wait)
    registry.register_action("MSA_BeginTask", _begin_task_action)
    registry.register_action("MSA_FinishTask", _finish_task_action)
