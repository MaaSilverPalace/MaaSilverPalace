"""Mail callbacks for the free daily reward pipeline (`mail.json`)."""

from __future__ import annotations

from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from .. import android_mail, screens
from ..flow import Manual, PageTimeout
from ..flow_rewards import claim_returned
from .context import PipelineSession
from .daily_common import _open_page_for_platform

# ---------------------------------------------------------------------------
# Mail callbacks
# ---------------------------------------------------------------------------


def _open_mail(session: PipelineSession, platform: str) -> bool:
    session.scratch.pop("mail.read_issue", None)
    view = _open_page_for_platform(
        session,
        platform=platform,
        key="mail",
        label="邮箱",
        scenes={"mailbox"},
    )
    session.cache.store_observed(
        session.runner, view, session.runner.last_state, preserve_once=True
    )
    return True


def _pc_open_mail(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return _open_mail(session, "PC")


def _android_open_mail(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return _open_mail(session, "Android")


def _mail_state(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    runner = session.runner
    view, state = session.cache.observe(runner, raise_manual=False)
    branch = params.get("branch")
    if branch == "blocked":
        if state.mode == "manual":
            return {"box": (0, 0, 1, 1), "detail": {"reason": "manual"}}
        if not view.pc and view.scene == "mailbox":
            # Retain only a reason from the last mailbox frame, never letter contents.
            issue = "" if view.find("mail_empty") else android_mail.footer(view).reason
            session.scratch["mail.read_issue"] = issue or "邮箱页面尚未稳定"
        if (
            state.mode == "ready"
            and view.scene == "mailbox"
            and (screens.free_claim_blocked(view) or (
                not view.find("mail_empty") and len(view.find("mail_all", bottom=0.42)) > 1
            ))
        ):
            return {"box": (0, 0, 1, 1), "detail": {"reason": "ambiguous"}}
        return None
    if state.mode != "ready" or view.scene != "mailbox" or not runner._mailbox_ready(view):
        return None
    if branch == "empty":
        return True if view.find("mail_empty") else None
    if branch == "available":
        return (
            True
            if not view.find("mail_empty") and view.single("mail_all", bottom=0.42)
            else None
        )
    return None


def _mail_blocked(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    view, state = session.cache.observe(runner, raise_manual=False)
    if state.mode == "manual":
        raise Manual(state.label + "，请在游戏中手动处理")
    if not runner.options.claim_mail:
        raise Manual("未能确认邮件附件状态")
    if view.scene == "mailbox" and len(view.find("mail_all", bottom=0.42)) > 1:
        raise Manual("未找到唯一的领取全部邮件附件，可在识别调试中检查或校准")
    raise Manual("未能确认邮件附件状态")


def _mail_timeout(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    issue = session.scratch.get("mail.read_issue")
    raise PageTimeout("未能确认邮件附件状态" + (f"（{issue}）" if issue else ""))


def _record_mail(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    kind = params.get("kind")
    if kind == "empty":
        view, _ = session.cache.observe(session.runner, raise_manual=True)
        session.cache.invalidate()
        session.scratch["mail.result"] = session.runner.empty_mail_result(view)
    elif kind == "available_check_only":
        session.scratch["mail.result"] = ("available", "仅检查 · 发现领取入口，未领取")
    else:
        raise RuntimeError(f"未知的邮件结果类型：{kind}")
    return True


def _prepare_mail_claim(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    view, _ = session.cache.observe(session.runner, raise_manual=True)
    session.scratch["mail.claim_view"] = view
    return True


def _mail_claim(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    if not runner.options.claim_mail:
        raise Manual("当前为仅检查模式，禁止领取邮件")
    view = session.scratch.pop("mail.claim_view", None)
    if view is None:
        view, _ = session.cache.observe(runner, raise_manual=True)
    session.scratch["mail.claim_view"] = runner.press(
        view, "mail_all", "领取全部邮件附件", bottom=0.42
    )
    session.cache.invalidate()
    session.scratch["mail.claim_deadline"] = runner.clock() + runner.timing.page_seconds
    session.scratch["mail.settled_since"] = None
    session.scratch["mail.dismissed"] = False
    return True


def _mail_claim_state(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    runner = session.runner
    view, state = session.cache.observe(runner, raise_manual=False)
    branch = params.get("branch")
    dismissed = bool(session.scratch.get("mail.dismissed", False))
    settled_since = session.scratch.get("mail.settled_since")
    deadline = session.scratch.get("mail.claim_deadline", 0.0)

    if branch == "blocked":
        return True if state.mode == "manual" else None
    if branch == "dismiss_award":
        if dismissed:
            return None
        if view.scene == "item_received":
            return True
        if view.scene == "reward" and view.single("dismiss"):
            return True
        return None
    if branch == "settled":
        if (settled_since is not None and claim_returned(view, state, session.scratch["mail.claim_view"])
                and (dismissed or runner.clock() - settled_since >= 3)):
            return True
        return None
    if branch == "timeout":
        return True if runner.clock() > deadline else None
    if branch == "poll":
        return True
    return None


def _mail_dismiss_award(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    view, _ = session.cache.observe(runner, raise_manual=True)
    if view.scene == "item_received":
        runner.dismiss_award(view, "邮件附件", "mail")
    elif view.single("dismiss"):
        runner.press(view, "dismiss", "关闭奖励提示", scope="")
    else:
        return True
    session.scratch["mail.dismissed"] = True
    session.scratch["mail.settled_since"] = None
    session.scratch["mail.claim_deadline"] = max(
        session.scratch.get("mail.claim_deadline", 0.0), runner.clock() + 5
    )
    session.cache.invalidate()
    return True


def _mail_claim_settled(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    dismissed = bool(session.scratch.get("mail.dismissed", False))
    message = (
        "已确认奖励提示及邮箱无待领取附件"
        if dismissed
        else "已确认邮箱无待领取附件，未读到物品明细"
    )
    session.scratch["mail.result"] = ("done", message)
    return True


def _mail_claim_timeout(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    view, _ = session.cache.observe(session.runner, raise_manual=False)
    if session.scratch.get("mail.dismissed") and view.scene in (
        "reward",
        "item_received",
    ):
        raise Manual("奖励提示尚未消失，不重复点击")
    raise Manual("领取结果未确认，不重复点击")


def _mail_claim_poll(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    view, state = session.cache.observe(runner, raise_manual=False)
    dismissed = bool(session.scratch.get("mail.dismissed", False))
    if claim_returned(view, state, session.scratch["mail.claim_view"]):
        # A returning inbox must be empty on two successive polls, even
        # when a receipt appeared. Never reuse the pre-popup observation.
        if session.scratch.get("mail.settled_since") is None:
            session.scratch["mail.settled_since"] = runner.clock()
            if not dismissed:
                runner.log("邮件领取已提交，等待物品结果")
    else:
        # The reward title can appear before its dismiss control. Time on
        # that animation is not evidence that the mailbox stayed empty.
        session.scratch["mail.settled_since"] = None
    session.cache.invalidate()
    runner.wait(runner.timing.poll_ms / 1000)
    return True
