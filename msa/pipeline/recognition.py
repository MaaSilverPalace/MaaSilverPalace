"""CustomRecognition registry, safe ctypes wrappers, and shared read-only recognizers."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import suppress
from typing import Any

from maa.context import Context
from maa.custom_recognition import CustomRecognition

from .. import failure_trace, profiling
from ..adb import DeviceError, FocusLost
from ..flow import Manual
from .context import PipelineSession, is_stopped

RecognitionHandler = Callable[
    [PipelineSession, Context, CustomRecognition.AnalyzeArg, dict[str, Any]],
    Any,
]


def _parse_param(raw: str | None) -> dict[str, Any]:
    if not raw or raw == "null":
        return {}
    data = json.loads(raw)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise TypeError("custom_recognition_param 必须为 JSON 对象")
    return data


class SafeRecognition(CustomRecognition):
    """Wraps a Python recognition handler so exceptions never cross ctypes."""

    def __init__(self, session_getter: Callable[[], PipelineSession], handler: RecognitionHandler):
        super().__init__()
        self._get_session = session_getter
        self._handler = handler

    def analyze(
        self,
        context: Context,
        argv: CustomRecognition.AnalyzeArg,
    ) -> CustomRecognition.AnalyzeResult | None:
        session = self._get_session()
        if session.abort_requested or session.error is not None:
            return None
        try:
            session.runner.wait(0)
            params = _parse_param(argv.custom_recognition_param)
            node = getattr(argv, "node_name", "")
            with profiling.node(node), failure_trace.recording(session.trace, node):
                result = self._handler(session, context, argv, params)
        except BaseException as exc:  # noqa: BLE001 - C callback boundary
            session.capture_error(exc)
            with suppress(Exception):
                context.tasker.post_stop()
            return None

        if result is None or result is False:
            return None
        if isinstance(result, CustomRecognition.AnalyzeResult):
            return result
        if result is True:
            return CustomRecognition.AnalyzeResult(box=(0, 0, 1, 1), detail={})
        if isinstance(result, tuple) and len(result) == 4:
            return CustomRecognition.AnalyzeResult(box=result, detail={})
        if isinstance(result, dict):
            box = tuple(result.get("box", (0, 0, 1, 1)))
            return CustomRecognition.AnalyzeResult(
                box=box, detail=result.get("detail", result)
            )
        return CustomRecognition.AnalyzeResult(box=(0, 0, 1, 1), detail={})


def _scene_match(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    """Generic read-only scene/state matcher backed by FrameCache."""
    accepted = tuple(params.get("accepted_entrances", ()))
    accept_update = bool(params.get("accept_update", False))
    view, state = session.cache.observe(
        session.runner,
        accepted_entrances=accepted,
        accept_update=accept_update,
        raise_manual=False,
    )
    if params.get("mode") and state.mode != params["mode"]:
        return None
    scenes = params.get("scenes")
    if scenes is not None and view.scene not in scenes and state.key not in scenes:
        return None
    keys = params.get("keys")
    if keys is not None and state.key not in keys:
        return None
    if params.get("require_ready") and state.mode != "ready":
        return None
    return {"box": (0, 0, 1, 1), "detail": {"scene": view.scene, "key": state.key}}


def _deadline_reached(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    """Matches once runner.clock() reaches the deadline stored in session.scratch."""
    key = params.get("timer", "deadline")
    deadline = session.scratch.get(key)
    if deadline is not None and session.runner.clock() >= deadline:
        return True
    return None


def _scratch_match(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    """Pure state-predicate recognizer (no capture needed if paired or in branches)."""
    key = params.get("key")
    if not key:
        return None
    value = session.scratch.get(key)
    if "equals" in params:
        return True if value == params["equals"] else None
    if "in" in params:
        return True if value in params["in"] else None
    if params.get("truthy"):
        return True if bool(value) else None
    if params.get("falsy"):
        return True if not bool(value) else None
    return None


def _platform_match(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    """Matches current platform ('PC' or 'Android') without extra screenshots."""
    wanted = params.get("platform")
    return True if wanted == session.platform else None


def register_base_recognitions(registry) -> None:
    registry.register_recognition("MSA_SceneMatch", _scene_match)
    registry.register_recognition("MSA_DeadlineReached", _deadline_reached)
    registry.register_recognition("MSA_ScratchMatch", _scratch_match)
    registry.register_recognition("MSA_PlatformMatch", _platform_match)


__all__ = [
    "DeviceError",
    "FocusLost",
    "Manual",
    "RecognitionHandler",
    "SafeRecognition",
    "is_stopped",
    "register_base_recognitions",
]
