"""Shared helpers for the free daily reward pipeline callbacks (mail/sign/estate)."""

from __future__ import annotations

from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from ..flow import Manual
from .context import PipelineSession


def require_platform(session: PipelineSession, platform: str) -> None:
    if platform == "PC" and not session.is_pc:
        raise Manual("平台不匹配：期望 PC 端")
    if platform == "Android" and session.is_pc:
        raise Manual("平台不匹配：期望安卓端")


def _return_home_if_needed(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    task = params.get("task") or session.current_task
    recovered_resume = bool(session.scratch.pop(f"{task}.recovered_resume", False))
    if session.current_index > 1 and not recovered_resume:
        session.cache.invalidate()
        session.runner.return_home()
        session.cache.invalidate()
    return True


def _open_page_for_platform(
    session: PipelineSession,
    *,
    platform: str,
    key: str,
    label: str,
    scenes: set[str],
    ready=None,
):
    """Open a daily page using strictly isolated PC or Android paths."""
    require_platform(session, platform)
    return session.runner.open_page(key, label, scenes, ready=ready)


def blocked_message(session: PipelineSession) -> None:
    _, state = session.cache.observe(session.runner, raise_manual=False)
    raise Manual(state.label + "，请在游戏中手动处理")
