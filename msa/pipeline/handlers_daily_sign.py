"""Sign-in callbacks for the free daily reward pipeline (`sign.json`)."""

from __future__ import annotations

from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from ..flow import Manual
from ..vision import EVENT_NAMES
from .context import PipelineSession
from .daily_common import _open_page_for_platform, blocked_message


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


def _open_sign(session: PipelineSession, platform: str) -> bool:
    page = _open_page_for_platform(
        session,
        platform=platform,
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


def _pc_open_sign(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return _open_sign(session, "PC")


def _android_open_sign(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return _open_sign(session, "Android")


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
    blocked_message(session)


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

    name, page = runner.next_sign(page, pending, checked, invalidate=session.cache.invalidate)
    if not name:
        session.scratch["sign.skipped"] = list(pending)
        pending.clear()
        return True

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
    active = session.scratch.get("sign.active_event")
    # Until the selected event reaches this node it is still pending. Only
    # confirmed missing tabs may go straight from selection to the summary.
    session.scratch["sign.pending"].remove(active)
    if active == "fortnight":
        current = runner._fortnight(page)
    elif active == "opening":
        current = runner._opening(page)
    else:
        session.cache.store_observed(
            runner, page, runner.last_state, preserve_once=True
        )
        return True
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
        and (
            view.sign_status == "done"
            or (
                pending_hit is not None
                and view.event_name == "opening"
                and view.sign_status == "other_week"
            )
        )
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
    session.scratch["sign.result"] = session.runner.sign_result(
        checked, claimed, available, session.scratch.get("sign.skipped", ())
    )
    return True
