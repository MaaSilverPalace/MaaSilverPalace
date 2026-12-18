"""MaaFramework Pipeline callbacks for free daily reward tasks (mail, sign, estate)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from .. import estate as estate_mod
from .. import game_day, screens
from ..flow import Manual
from ..ledger import Ledger, exclusive
from ..states import State
from ..vision import EVENT_NAMES
from .actions import CallbackRegistry
from .context import PipelineSession

# ---------------------------------------------------------------------------
# Shared navigation helpers
# ---------------------------------------------------------------------------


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
    if platform == "PC" and not session.is_pc:
        raise Manual("平台不匹配：期望 PC 端")
    if platform == "Android" and session.is_pc:
        raise Manual("平台不匹配：期望安卓端")

    return session.runner.open_page(key, label, scenes, ready=ready)


# ---------------------------------------------------------------------------
# Mail callbacks
# ---------------------------------------------------------------------------


def _pc_open_mail(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    view = _open_page_for_platform(
        session,
        platform="PC",
        key="mail",
        label="邮箱",
        scenes={"mailbox"},
    )
    session.cache.store_observed(
        session.runner, view, session.runner.last_state, preserve_once=True
    )
    return True


def _android_open_mail(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    view = _open_page_for_platform(
        session,
        platform="Android",
        key="mail",
        label="邮箱",
        scenes={"mailbox"},
    )
    session.cache.store_observed(
        session.runner, view, session.runner.last_state, preserve_once=True
    )
    return True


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
        if (
            state.mode == "ready"
            and view.scene == "mailbox"
            and not view.find("mail_empty")
            and len(view.find("mail_all", bottom=0.42)) > 1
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
    _session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    raise Manual("未能确认邮件附件状态")


def _record_mail(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    kind = params.get("kind")
    if kind == "empty":
        if not session.runner.options.claim_mail:
            session.scratch["mail.result"] = ("empty", "仅检查 · 无待领取附件")
        else:
            session.scratch["mail.result"] = ("empty", "无需领取")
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
    runner.press(view, "mail_all", "领取全部邮件附件", bottom=0.42)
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
        if view.scene == "mailbox" and view.find("mail_empty"):
            if dismissed:
                return True
            if settled_since is not None and runner.clock() - settled_since >= 3:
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
    view, _ = session.cache.observe(runner, raise_manual=False)
    dismissed = bool(session.scratch.get("mail.dismissed", False))
    if view.scene == "mailbox" and view.find("mail_empty"):
        if not dismissed and session.scratch.get("mail.settled_since") is None:
            session.scratch["mail.settled_since"] = runner.clock()
            runner.log("邮件领取已提交，等待物品结果")
    elif view.scene not in ("reward", "item_received"):
        session.scratch["mail.settled_since"] = None
    session.cache.invalidate()
    runner.wait(runner.timing.poll_ms / 1000)
    return True


# ---------------------------------------------------------------------------
# Sign callbacks
# ---------------------------------------------------------------------------


def _settle_sign_entry(session: PipelineSession, page):
    """Apply the event_list animation delay and unknown-card wait once."""
    runner = session.runner
    if page.scene == "event_list":
        runner.log("等待活动列表和奖励卡片展开")
        runner.wait(1.05)
        session.cache.invalidate()
        page = runner.until(
            {"event_list", "signin"}, runner.timing.page_seconds, "未确认活动列表"
        )
    if page.event_name and page.sign_status == "unknown":
        session.cache.invalidate()
        page = runner.until(
            {"signin"},
            runner.timing.page_seconds,
            "签到卡片尚未加载完成",
            check=lambda v: bool(v.event_name) and v.sign_status != "unknown",
        )
    return page


def _pc_open_sign(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    page = _open_page_for_platform(
        session,
        platform="PC",
        key="events",
        label="城中大事",
        scenes={"event_list", "signin"},
    )
    page = _settle_sign_entry(session, page)
    session.scratch["sign.page"] = page
    session.scratch["sign.opened_ready"] = True
    session.cache.store_observed(
        session.runner, page, session.runner.last_state, preserve_once=True
    )
    return True


def _android_open_sign(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    page = _open_page_for_platform(
        session,
        platform="Android",
        key="events",
        label="城中大事",
        scenes={"event_list", "signin"},
    )
    page = _settle_sign_entry(session, page)
    session.scratch["sign.page"] = page
    session.scratch["sign.opened_ready"] = True
    session.cache.store_observed(
        session.runner, page, session.runner.last_state, preserve_once=True
    )
    return True


def _sign_init(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    if "sign.checked" not in session.scratch:
        checked = list(runner.confirmed_signs)
        session.scratch["sign.checked"] = checked
        session.scratch["sign.pending"] = [
            name for name in runner.options.events if name not in checked
        ]
        session.scratch["sign.claimed"] = len(checked)
        session.scratch["sign.available"] = []
        session.scratch["sign.fortnight_done"] = False
    return True


def _sign_state(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    view, state = session.cache.observe(session.runner, raise_manual=False)
    branch = params.get("branch")
    if branch == "blocked":
        return True if state.mode == "manual" else None
    if branch == "ready":
        return (
            True
            if state.mode == "ready" and view.scene in ("event_list", "signin")
            else None
        )
    return None


def _sign_blocked(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _, state = session.cache.observe(session.runner, raise_manual=False)
    raise Manual(state.label + "，请在游戏中手动处理")


def _sign_timeout(
    _session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    raise Manual("未确认活动列表")


def _sign_after_ready(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    view, _ = session.cache.observe(session.runner, raise_manual=True)
    if not session.scratch.get("sign.opened_ready"):
        view = _settle_sign_entry(session, view)
        session.scratch["sign.opened_ready"] = True
        session.cache.invalidate()
    session.scratch["sign.page"] = view
    return True


def _sign_loop_state(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    pending = session.scratch.get("sign.pending", [])
    branch = params.get("branch")
    if branch == "done":
        return True if not pending else None
    if branch == "has_pending":
        return True if pending else None
    return None


def _sign_select_event(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    checked = session.scratch["sign.checked"]
    pending = session.scratch["sign.pending"]
    page = session.scratch.get("sign.page")
    if page is None:
        page, _ = session.cache.observe(runner, raise_manual=True)

    name = None
    for attempt in range(4):
        name = (
            page.event_name
            if page.event_name in pending
            else next((key for key in pending if page.single(key)), None)
        )
        if name:
            break
        if attempt == 3:
            missing = "、".join(EVENT_NAMES[k] for k in pending)
            completed = "、".join(EVENT_NAMES[k] for k in checked)
            prefix = f"已核对{completed} · " if completed else ""
            raise Manual(f"{prefix}未确认{missing}，请核对活动列表或签到设置")
        runner.wait(runner.timing.poll_ms / 1000)
        session.cache.invalidate()
        page = runner.until(
            {"signin", "event_list"}, runner.timing.page_seconds, "未确认活动列表"
        )

    pending.remove(name)
    label = EVENT_NAMES[name]
    if page.event_name != name:
        runner.press(page, name, label)
        session.cache.invalidate()
        page = runner.until(
            {"signin"},
            runner.timing.page_seconds,
            f"未确认{label}的今日奖励",
            check=lambda v, expected=name: (
                v.event_name == expected and v.sign_status != "unknown"
            ),
        )
    elif page.sign_status == "unknown":
        session.cache.invalidate()
        page = runner.until(
            {"signin"},
            runner.timing.page_seconds,
            f"未确认{label}的今日奖励",
            check=lambda v, expected=name: (
                v.event_name == expected and v.sign_status != "unknown"
            ),
        )
    session.scratch["sign.active_event"] = name
    session.scratch["sign.page"] = page
    session.scratch["sign.fortnight_done"] = False
    session.cache.store_observed(
        runner, page, runner.last_state, preserve_once=True
    )
    return True


def _sign_fortnight_flip(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    page = session.scratch["sign.page"]
    if session.scratch.get("sign.active_event") != "fortnight":
        session.cache.store_observed(
            runner, page, runner.last_state, preserve_once=True
        )
        return True
    current = runner._fortnight(page)
    if current is None:
        session.scratch["sign.fortnight_done"] = True
        session.cache.invalidate()
    else:
        session.scratch["sign.page"] = current
        session.cache.store_observed(
            runner, current, runner.last_state, preserve_once=True
        )
    return True


def _sign_evaluate_check_only(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    name = session.scratch["sign.active_event"]
    label = EVENT_NAMES[name]
    checked = session.scratch["sign.checked"]
    available = session.scratch["sign.available"]

    if session.scratch.pop("sign.fortnight_done", False):
        checked.append(name)
        return True

    page = session.scratch["sign.page"]
    if page.sign_status == "done":
        runner.log(
            label
            + (" · 已领取，明日可领" if page.find("tomorrow") else " · 今日已领取")
        )
        checked.append(name)
    elif page.sign_status == "available":
        runner.log(label + " · 今天可签，按设置跳过领取")
        available.append(label)
        checked.append(name)
    else:
        raise Manual(label + "领取条件不明确，未点击")
    return True


def _sign_event_status(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    wanted = params.get("status")
    if session.scratch.get("sign.fortnight_done"):
        return True if wanted == "done" else None

    view, state = session.cache.observe(session.runner, raise_manual=False)
    active = session.scratch.get("sign.active_event")
    if state.mode != "ready" or view.scene != "signin" or view.event_name != active:
        return None
    if wanted == "done":
        return True if view.sign_status == "done" else None
    if wanted == "available":
        return True if view.sign_status == "available" else None
    if wanted == "unclear":
        return (
            True
            if view.sign_status not in ("unknown", "done", "available")
            else None
        )
    return None


def _sign_mark_done(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    name = session.scratch["sign.active_event"]
    label = EVENT_NAMES[name]
    checked = session.scratch["sign.checked"]
    if session.scratch.pop("sign.fortnight_done", False):
        checked.append(name)
        return True

    view, _ = session.cache.observe(runner, raise_manual=True)
    runner.log(
        label + (" · 已领取，明日可领" if view.find("tomorrow") else " · 今日已领取")
    )
    checked.append(name)
    session.scratch["sign.page"] = view
    return True


def _sign_claim_event(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    if not runner.options.claim_sign:
        raise Manual("当前为仅检查模式，禁止领取签到")
    name = session.scratch["sign.active_event"]
    label = EVENT_NAMES[name]
    view, _ = session.cache.observe(runner, raise_manual=True)
    pending_hit = view.single("sign_take") if view.pending_sign else None
    runner.press(view, "sign_take", label + "今日免费奖励", bottom=0)
    session.cache.invalidate()
    session.scratch["sign.claim_view"] = view
    session.scratch["sign.claim_pending"] = pending_hit
    session.scratch["sign.claim_deadline"] = runner.clock() + (
        max(20, runner.timing.page_seconds) if pending_hit else runner.timing.page_seconds
    )
    session.scratch["sign.settled_since"] = None
    session.scratch["sign.dismissed"] = False
    return True


def _sign_unclear(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    name = session.scratch.get("sign.active_event", "")
    label = EVENT_NAMES.get(name, name)
    raise Manual(label + "领取条件不明确，未点击")


def _sign_card_settled(view, claim_view, pending_hit) -> bool:
    return (
        view.scene == "signin"
        and view.event_name == claim_view.event_name
        and view.sign_status == "done"
        and (
            not pending_hit
            or any(
                max(abs(a - b) for a, b in zip(h.point, pending_hit.point)) <= 23
                for h in view.find("taken")
            )
        )
    )


def _sign_claim_state(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    runner = session.runner
    view, state = session.cache.observe(runner, raise_manual=False)
    branch = params.get("branch")
    claim_view = session.scratch["sign.claim_view"]
    pending_hit = session.scratch.get("sign.claim_pending")
    dismissed = bool(session.scratch.get("sign.dismissed", False))
    settled_since = session.scratch.get("sign.settled_since")
    deadline = session.scratch.get("sign.claim_deadline", 0.0)

    if branch == "blocked":
        return True if state.mode == "manual" else None
    if branch == "showcase":
        return (
            True
            if pending_hit
            and claim_view.event_name == "fortnight"
            and view.scene == "sign_showcase"
            else None
        )
    if branch == "dismiss_award":
        if dismissed:
            return None
        if view.scene == "item_received":
            return True
        if view.scene == "reward" and view.single("dismiss"):
            return True
        return None
    if branch == "settled":
        if _sign_card_settled(view, claim_view, pending_hit):
            if dismissed or not pending_hit:
                return True
            if settled_since is not None and runner.clock() - settled_since >= 2.5:
                return True
        return None
    if branch == "timeout":
        return True if runner.clock() > deadline else None
    if branch == "poll":
        return True
    return None


def _sign_dismiss_showcase(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    view, _ = session.cache.observe(runner, raise_manual=True)
    runner.press(view, "dismiss", "关闭馨西亚二世展示", scope="fortnight_showcase")
    session.cache.invalidate()
    return True


def _sign_dismiss_award(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    view, _ = session.cache.observe(runner, raise_manual=True)
    claim_view = session.scratch["sign.claim_view"]
    if view.scene == "item_received":
        scope = claim_view.event_name or "mail"
        runner.dismiss_award(view, EVENT_NAMES.get(scope, "邮件附件"), scope)
    elif view.single("dismiss"):
        runner.press(view, "dismiss", "关闭奖励提示", scope=claim_view.event_name)
    else:
        return True
    session.scratch["sign.dismissed"] = True
    session.scratch["sign.claim_deadline"] = max(
        session.scratch.get("sign.claim_deadline", 0.0), runner.clock() + 5
    )
    session.cache.invalidate()
    return True


def _sign_claim_settled(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    name = session.scratch["sign.active_event"]
    label = EVENT_NAMES[name]
    runner.log(label + " · 已确认今日签到完成")
    runner.confirmed_signs.append(name)
    runner.claim_started = False
    session.scratch["sign.claimed"] = session.scratch.get("sign.claimed", 0) + 1
    session.scratch["sign.checked"].append(name)
    if session.scratch.get("sign.pending"):
        session.cache.invalidate()
        page = runner.until(
            {"signin"},
            runner.timing.page_seconds,
            "请先关闭奖励弹窗",
            check=lambda v, expected=name: v.event_name == expected,
        )
        session.scratch["sign.page"] = page
    session.cache.invalidate()
    return True


def _sign_claim_timeout(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    view, _ = session.cache.observe(session.runner, raise_manual=False)
    if session.scratch.get("sign.dismissed") and view.scene in (
        "reward",
        "item_received",
    ):
        raise Manual("奖励提示尚未消失，不重复点击")
    raise Manual("领取结果未确认，不重复点击")


def _sign_claim_poll(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    view, _ = session.cache.observe(runner, raise_manual=False)
    claim_view = session.scratch["sign.claim_view"]
    pending_hit = session.scratch.get("sign.claim_pending")
    dismissed = bool(session.scratch.get("sign.dismissed", False))
    if _sign_card_settled(view, claim_view, pending_hit):
        if (
            not dismissed
            and pending_hit
            and session.scratch.get("sign.settled_since") is None
        ):
            session.scratch["sign.settled_since"] = runner.clock()
    elif view.scene not in ("reward", "item_received"):
        session.scratch["sign.settled_since"] = None
    session.cache.invalidate()
    runner.wait(runner.timing.poll_ms / 1000)
    return True


def _record_sign(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    checked = session.scratch.get("sign.checked", [])
    claimed = session.scratch.get("sign.claimed", 0)
    available = session.scratch.get("sign.available", [])
    summary = "、".join(EVENT_NAMES[k] for k in checked)
    if available:
        session.scratch["sign.result"] = (
            "available",
            "仅检查 · " + "、".join(available) + "可签，未领取",
        )
    elif not claimed:
        session.scratch["sign.result"] = (
            "empty",
            summary + ("今日均已领取" if len(checked) > 1 else "今日已领取"),
        )
    else:
        session.scratch["sign.result"] = ("done", f"已检查{summary}，领取 {claimed} 项")
    return True


# ---------------------------------------------------------------------------
# Estate callbacks
# ---------------------------------------------------------------------------


def _open_estate_for_platform(session: PipelineSession, *, platform: str) -> None:
    if platform == "PC" and not session.is_pc:
        raise Manual("平台不匹配：期望 PC 端")
    if platform == "Android" and session.is_pc:
        raise Manual("平台不匹配：期望安卓端")

    runner = session.runner
    view, state = session.cache.observe(runner, raise_manual=False)
    if state.mode == "manual":
        raise Manual(state.label + "，请在游戏中手动处理")
    if state.mode == "ready" and view.scene in {"home", "estate"}:
        scene = view
    else:
        session.cache.invalidate()
        scene = runner.until(
            {"home", "estate"}, runner.timing.page_seconds, "请回到游戏菜单或城市地产"
        )
    if scene.scene == "home":
        if not scene.in_menu:
            runner.press(scene, "menu", "菜单")
        elif not scene.single("estate"):
            runner.log("菜单已打开，等待识别地产入口")
        if not scene.single("estate"):
            session.cache.invalidate()
            scene = runner.until(
                {"home"},
                runner.timing.page_seconds,
                "未识别地产入口",
                check=lambda v: v.in_menu and v.single("estate"),
                transition="菜单",
                arrival="menu",
            )
        runner.press(scene, "estate", "地产")
        runner.report(State("estate_loading", "正在进入城市地产", "wait"))
        runner.wait(1.0)
        session.cache.invalidate()
        scene = runner.until(
            {"estate"},
            max(40, runner.timing.page_seconds),
            "未确认城市地产",
            transition="进入地产",
            arrival="estate",
        )
    session.cache.store_observed(
        runner, scene, runner.last_state, preserve_once=True
    )


def _pc_open_estate(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _open_estate_for_platform(session, platform="PC")
    return True


def _android_open_estate(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _open_estate_for_platform(session, platform="Android")
    return True


def _estate_state(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    view, state = session.cache.observe(session.runner, raise_manual=False)
    branch = params.get("branch")
    if branch == "blocked":
        return True if state.mode == "manual" else None
    if branch == "ready":
        return (
            True
            if state.mode == "ready"
            and view.scene == "estate"
            and screens.income(view) is not None
            else None
        )
    return None


def _estate_blocked(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _, state = session.cache.observe(session.runner, raise_manual=False)
    raise Manual(state.label + "，请在游戏中手动处理")


def _estate_timeout(
    _session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    raise Manual("未确认地产余额或领取状态")


def _estate_check_only(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    view, _ = session.cache.observe(session.runner, raise_manual=True)
    info = screens.income(view)
    if not info:
        raise Manual("未确认地产余额或领取状态")
    if info.ready:
        session.scratch["estate.result"] = ("available", info.summary + " · 可领取，仅检查")
    else:
        session.scratch["estate.result"] = (
            "empty",
            info.summary + " · " + info.wait + " 后可收取",
        )
    return True


def _estate_claim(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    if not runner.options.claim_estate:
        raise Manual("当前为仅检查模式，禁止收取地产收益")
    scene, _ = session.cache.observe(runner, raise_manual=True)
    # Android-only assistance harvest runs outside the estate ledger lock.
    if runner.options.claim_estate and runner.serial and not scene.pc and not session.is_pc:
        scene = estate_mod.assist(runner, scene)
        session.cache.invalidate()
    info = screens.income(scene)
    if not info:
        raise Manual("未确认地产余额或领取状态")
    if not runner.serial:
        raise Manual("未确认设备，未收取收益")

    with exclusive(session.root):
        book = Ledger(runner.serial, runner.emit, session.root)
        last = book.latest("estate")
        if (
            last
            and last["state"] == "pending"
            and (
                not info.ready
                or game_day.start(datetime.fromisoformat(last["at"])) >= game_day.start()
                or not estate_mod._archive_stale(
                    book, last, info, estate_mod.checked(runner), review=False
                )
            )
        ):
            message = estate_mod.reconcile(runner, book, last, collect=True)
            session.cache.invalidate()
            session.scratch["estate.result"] = ("done", message)
            return True
        if info.wait:
            session.scratch["estate.result"] = (
                "empty",
                "收益冷却中 · " + info.wait + " 后可领取",
            )
            return True
        runner.wait(0.25)
        again = estate_mod.checked(runner)
        if (
            not again
            or not again.ready
            or again.balances() != info.balances()
            or max(abs(x - y) for x, y in zip(again.ready, info.ready)) > 6
        ):
            raise Manual("地产余额或入口发生变化，未收取收益")
        row = book.preview(
            "estate", screens.ESTATE, info.balances(), info.summary, {}, replay=True
        )
        runner.wait(0)
        runner.claim_started = True
        # Prefer the centre of the income panel on Android when both frames verify production.
        point = (
            (301, 119)
            if not scene.pc and info.production and again.production
            else again.ready
        )
        row = book.boundary(row, runner, point, "正在收取地产收益")
        message = estate_mod.reconcile(runner, book, row, collect=True)
        session.cache.invalidate()
        session.scratch["estate.result"] = ("done", message)
        return True


def _estate_leave(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    if session.current_index + 1 < len(session.queue):
        screen, state = session.cache.observe(session.runner, raise_manual=True)
        if state.mode == "ready" and screen.scene == "estate":
            estate_mod.leave(session.runner, screen)
            session.cache.invalidate()
    return True


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def register(registry: CallbackRegistry) -> None:
    """Register all free daily reward (mail, sign, estate) pipeline callbacks."""
    # Recognitions
    registry.register_recognition("Daily_MailState", _mail_state)
    registry.register_recognition("Daily_MailClaimState", _mail_claim_state)
    registry.register_recognition("Daily_SignState", _sign_state)
    registry.register_recognition("Daily_SignLoopState", _sign_loop_state)
    registry.register_recognition("Daily_SignEventStatus", _sign_event_status)
    registry.register_recognition("Daily_SignClaimState", _sign_claim_state)
    registry.register_recognition("Daily_EstateState", _estate_state)

    # Shared actions
    registry.register_action("Daily_ReturnHome", _return_home_if_needed)

    # Mail actions
    registry.register_action("PC_OpenMail", _pc_open_mail)
    registry.register_action("Android_OpenMail", _android_open_mail)
    registry.register_action("Daily_MailBlocked", _mail_blocked)
    registry.register_action("Daily_MailTimeout", _mail_timeout)
    registry.register_action("Daily_RecordMail", _record_mail)
    registry.register_action("Daily_PrepareMailClaim", _prepare_mail_claim)
    registry.register_action("Daily_MailClaim", _mail_claim)
    registry.register_action("Daily_MailDismissAward", _mail_dismiss_award)
    registry.register_action("Daily_MailClaimSettled", _mail_claim_settled)
    registry.register_action("Daily_MailClaimTimeout", _mail_claim_timeout)
    registry.register_action("Daily_MailClaimPoll", _mail_claim_poll)

    # Sign actions
    registry.register_action("PC_OpenSign", _pc_open_sign)
    registry.register_action("Android_OpenSign", _android_open_sign)
    registry.register_action("Daily_SignInit", _sign_init)
    registry.register_action("Daily_SignBlocked", _sign_blocked)
    registry.register_action("Daily_SignTimeout", _sign_timeout)
    registry.register_action("Daily_SignAfterReady", _sign_after_ready)
    registry.register_action("Daily_SignSelectEvent", _sign_select_event)
    registry.register_action("Daily_SignFortnightFlip", _sign_fortnight_flip)
    registry.register_action("Daily_SignEvaluateCheckOnly", _sign_evaluate_check_only)
    registry.register_action("Daily_SignMarkDone", _sign_mark_done)
    registry.register_action("Daily_SignClaimEvent", _sign_claim_event)
    registry.register_action("Daily_SignUnclear", _sign_unclear)
    registry.register_action("Daily_SignDismissShowcase", _sign_dismiss_showcase)
    registry.register_action("Daily_SignDismissAward", _sign_dismiss_award)
    registry.register_action("Daily_SignClaimSettled", _sign_claim_settled)
    registry.register_action("Daily_SignClaimTimeout", _sign_claim_timeout)
    registry.register_action("Daily_SignClaimPoll", _sign_claim_poll)
    registry.register_action("Daily_RecordSign", _record_sign)

    # Estate actions
    registry.register_action("PC_OpenEstate", _pc_open_estate)
    registry.register_action("Android_OpenEstate", _android_open_estate)
    registry.register_action("Daily_EstateBlocked", _estate_blocked)
    registry.register_action("Daily_EstateTimeout", _estate_timeout)
    registry.register_action("Daily_EstateCheckOnly", _estate_check_only)
    registry.register_action("Daily_EstateClaim", _estate_claim)
    registry.register_action("Daily_EstateLeave", _estate_leave)
