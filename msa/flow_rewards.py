"""Runner mixin for free daily rewards (mail, sign, estate, warrant, roam)."""

from __future__ import annotations

from . import entry, pc_ui, screens, warrant
from .adb import DeviceError
from .flow_types import NAMES, TASK_PAGES, Manual, stable
from .states import State, inactive
from .ui_stability import near, stable_pair
from .vision import EVENT_NAMES, Hit


def _event_rows(page):
    if page.scene == "event_list" and not page.event_name:
        return page.event_rows
    return ()


def _sign_content_ready(page):
    return bool(page.event_name) and (
        page.sign_status != "unknown"
        or (page.pc and pc_ui.completed_event(page, page.event_name))
    )


def _pc_sign_anchors(page, pending, marks):
    # A verified tick is evidence for its own row only. Calling a different
    # row absent or actionable requires the entire sidebar to be legible.
    rows = pc_ui.event_rows(page)
    if not rows and len(marks) == len(pending):
        rows = tuple(page.single(key) for key in marks)
        return rows if all(rows) else ()
    for key in pending:
        if page.find(key):
            tab = page.single(key)
            if not tab or not any(
                row.text == EVENT_NAMES[key] and near(row.point, tab.point, 6) for row in rows
            ):
                return ()
    return rows


def _sign_anchors(page, pending):
    """A visible but ambiguous tab cannot count as absent."""
    if any(page.find(key) for key in pending):
        return ()
    if page.scene == "event_list":
        return _event_rows(page)
    if page.scene != "signin":
        return ()
    # A title alone can survive a tab animation. Require the active
    # sidebar entry and an independent page anchor on fresh reads.
    tab = page.single(page.event_name) if page.event_name else None
    if tab and page.sign_status in ("done", "available", "other_week") and (
        page.single("close") or page.fortnight_grid or page.opening_grid
        or any(not h.icon and h.score >= 0.85 and 40 < h.point[0] < 300
               and 100 < h.point[1] < 660 and len(h.text) >= 3 and h != tab for h in page.hits)
    ):
        return (tab,)
    return ()


def sign_card_settled(view, claim_view, pending_hit):
    """A claimed card must be the same event and slot as the final pre-tap frame."""
    if view.scene != "signin" or view.event_name != claim_view.event_name:
        return False
    complete = view.sign_status == "done" or (
        pending_hit and view.event_name == "opening" and view.sign_status == "other_week"
    )
    return bool(complete and (not pending_hit or any(
        near(h.point, pending_hit.point, 23) for h in view.find("taken")
    )))


def _empty_mail_marker(view):
    empty = view.single("mail_empty")
    claims = view.find("mail_all", bottom=.42)
    # A disabled footer keeps the OCR label. Only the matching grey marker
    # can explain why an inbox shows both a claim label and an empty state.
    if claims and not (empty and empty.icon == "mail_empty" and len(claims) == 1
                       and near(empty.point, claims[0].point, 8)):
        return None
    return empty


def claim_returned(view, state, submitted, pending=None):
    """Only a clear return to the submitted page can start or extend a pair."""
    if (state.mode != "ready" or view.dark or view.transition or view.pc != submitted.pc
            or view.size != submitted.size or view.scene != submitted.scene
            or screens.overlay(view) or screens.free_claim_blocked(view)):
        return False
    if submitted.scene == "mailbox":
        return bool(_empty_mail_marker(view))
    return sign_card_settled(view, submitted, pending)


class RewardTasks:
    def claim(self, view, key, label, empty_key):
        if view.find(empty_key):
            if key == "mail_all":
                return self.empty_mail_result(view)
            return "empty", "无需领取"
        view = self.press(view, key, label, bottom=0.42 if key == "mail_all" else 0)
        pending = view.single(key) if key == "sign_take" and view.pending_sign else None
        deadline = self.clock() + (
            max(20, self.timing.page_seconds) if pending else self.timing.page_seconds
        )
        settled_since = None
        dismissed = False
        showcase_closed = False
        while True:
            result = self.observe()
            if (
                pending
                and view.event_name == "fortnight"
                and result.scene == "sign_showcase"
            ):
                settled_since = None
                if showcase_closed:
                    if self.clock() > deadline:
                        raise Manual("展示页尚未消失，不重复点击")
                    self.wait(self.timing.poll_ms / 1000)
                    continue
                self.press(
                    result, "dismiss", "关闭馨西亚二世展示", scope="fortnight_showcase"
                )
                showcase_closed = True
                deadline = max(deadline, self.clock() + 5)
                continue
            if result.scene in ("reward", "item_received"):
                settled_since = None
                if dismissed:
                    if self.clock() > deadline:
                        raise Manual("奖励提示尚未消失，不重复点击")
                    self.wait(self.timing.poll_ms / 1000)
                    continue
                if result.scene == "item_received":
                    scope = view.event_name or "mail"
                    self.dismiss_award(
                        result, EVENT_NAMES.get(scope, "邮件附件"), scope
                    )
                    dismissed = True
                elif result.single("dismiss"):
                    self.press(result, "dismiss", "关闭奖励提示", scope=view.event_name)
                    dismissed = True
                if dismissed:
                    deadline = max(deadline, self.clock() + 5)
                    continue
            if claim_returned(result, self.last_state, view, pending):
                # A confirmed receipt and the matching original card form the
                # restart boundary. sign_after_claim reads again before a switch.
                if key == "sign_take" and (dismissed or not pending):
                    return "done", "已确认今日签到完成"
                # A receipt can lag behind a changed card or a disabled mailbox.
                if settled_since is None:
                    settled_since = self.clock()
                    if key == "mail_all" and not dismissed:
                        self.log("邮件领取已提交，等待物品结果")
                elif key == "sign_take":
                    if self.clock() - settled_since >= 2.5:
                        return "done", "已确认今日签到完成"
                elif dismissed:
                    return "done", "已确认奖励提示及邮箱无待领取附件"
                elif self.clock() - settled_since >= 3:
                    return "done", "已确认邮箱无待领取附件，未读到物品明细"
            else:
                settled_since = None
            if self.clock() > deadline:
                raise Manual("领取结果未确认，不重复点击")
            self.wait(self.timing.poll_ms / 1000)


    def empty_mail_result(self, box):
        """A dim footer may appear briefly before the first letter loads."""
        error = "未能连续确认邮箱无待领取附件，未领取"

        def read(index):
            view = self.observe() if index else box
            if (view.pc != box.pc or view.size != box.size or screens.overlay(view)
                    or screens.free_claim_blocked(view)):
                raise Manual(error)
            if view.dark or view.transition or view.scene == "unknown":
                return None
            if view.scene != "mailbox":
                raise Manual(error)
            marker = _empty_mail_marker(view)
            if not marker:
                claims = view.find("mail_all", bottom=.42)
                if view.find("mail_empty") or len(claims) > 1:
                    raise Manual(error)
                if not claims:
                    return None
                # Losing the adjacent delete label also loses the grey marker.
                # Only wait for the same footer, never an enabled claim.
                old = box.single("mail_empty")
                if (view.pc and old and old.icon == "mail_empty" and near(old.point, claims[0].point, 16)
                        and not view.single("mail_all", bottom=.42)):
                    return None
                raise Manual(error)
            if (not index or self.last_state.mode == "ready") and self._mailbox_ready(view):
                return marker

        def same(a, b):
            return (a.icon, a.text) == (b.icon, b.text) and near(a.point, b.point, 16)

        if not stable_pair(self.wait, read, same):
            raise Manual(error)
        return "empty", "无需领取" if self.options.claim_mail else "仅检查 · 无待领取附件"

    def mail(self):
        box = self.open_page("mail", "邮箱", {"mailbox"})
        if not self.options.claim_mail:
            if box.find("mail_empty"):
                return self.empty_mail_result(box)
            if (screens.overlay(box) or screens.free_claim_blocked(box)
                    or not box.single("mail_all", bottom=0.42)):
                raise Manual("未能确认邮件附件状态")
            return "available", "仅检查 · 发现领取入口，未领取"
        return self.claim(box, "mail_all", "领取全部邮件附件", "mail_empty")


    def _fortnight(self, page):
        # A week of future cards is a loaded page, not proof of today's claim.
        # If resuming on that page, go back and verify the first week.
        if page.sign_status not in {"other_week", "done"}:
            return page
        if page.single("fortnight_prev"):
            if page.sign_status == "done":
                return page
            key, other, label = "fortnight_prev", "fortnight_next", "第 1 至 7 天"
        elif page.single("fortnight_next"):
            key, other, label = "fortnight_next", "fortnight_prev", "第 8 至 14 天"
        else:
            return page
        self.press(page, key, "十四日推演" + label)
        self.wait(.9)
        fresh = self.until(
            {"signin"}, self.timing.page_seconds, "未核实十四日推演" + label,
            check=lambda v: v.event_name == "fortnight" and v.single(other)
                and v.sign_status != "unknown",
        )
        if fresh.sign_status == "other_week":
            if page.sign_status == "done" or fresh.find("tomorrow") or page.find("tomorrow"):
                self.log("十四日推演 · 已检查两页，今天已领取")
                return None
            raise Manual("十四日推演两页都未确认今日可领奖励")
        return fresh


    def _opening(self, page):
        # Opening sign-in displays 6 cards at once (Day 1-6) with Day 7 off to
        # the right behind a decorative '>' indicator. Swipe horizontally only
        # when all 6 visible cards are claimed/pending and an edge arrow exists.
        if page.sign_status != "other_week":
            return page
        if page.single("opening_next"):
            arrow = "opening_next"
            start, end, other, label = (
                (1050, 500),
                (450, 500),
                "opening_prev",
                "右侧卡片",
            )
            direction = "向右滑动查看"
        elif page.single("opening_prev"):
            arrow = "opening_prev"
            start, end, other, label = (
                (450, 500),
                (1050, 500),
                "opening_next",
                "左侧卡片",
            )
            direction = "向左滑动查看"
        else:
            return page

        def edge(frame):
            if frame.find(other) or frame.sign_status in ("blocked", "ambiguous", "available", "done"):
                raise Manual("开幕签到画面已变化，未滑动卡片")
            if frame.sign_status == "other_week":
                if frame.opening_grid != page.opening_grid:
                    raise Manual("开幕签到卡片已变化，未滑动")
                return frame.single(arrow)

        self.confirm_control(
            page, edge, "未连续确认开幕签到翻页方向，未滑动", interval=.25,
            blocked=lambda f: screens.overlay(f) or screens.free_claim_blocked(f),
        )
        self.wait(0)
        self.device.gesture(*start, *end, 450)
        self.log("开幕签到 · " + direction)
        self.wait(0.9)
        scrolled = self.until(
            {"signin"},
            self.timing.page_seconds,
            "未核实开幕签到" + label,
            check=lambda v: v.event_name == "opening"
            and v.single(other)
            and v.sign_status != "unknown",
        )
        if scrolled.sign_status == "other_week":
            if scrolled.find("tomorrow") or page.find("tomorrow"):
                self.log("开幕签到 · 已检查全部卡片，今天已领取")
                return None
            raise Manual("开幕签到滑动后仍未确认今日可领奖励")
        return scrolled


    def settle_sign_entry(self, page, *, invalidate=None):
        # A complete sidebar is rechecked in next_sign. A partial one
        # can still be followed by the active card sliding into view.
        if (page.scene == "event_list" and not _event_rows(page)
                and not (page.pc and any(pc_ui.completed_event(page, k) for k in self.options.events))):
            self.log("等待活动列表和奖励卡片展开")
            self.wait(1.05)
            if invalidate:
                invalidate()
            page = self.until(
                {"event_list", "signin"}, self.timing.page_seconds, "未确认活动列表"
            )
        if page.event_name and not _sign_content_ready(page):
            if invalidate:
                invalidate()
            page = self.until(
                {"signin"},
                self.timing.page_seconds,
                "签到卡片尚未加载完成",
                check=_sign_content_ready,
            )
        return page


    def sign_after_claim(self, name):
        # Only called after the claimed card itself has been verified.
        return self.until(
            {"signin", "event_list"}, self.timing.page_seconds, "请先关闭奖励弹窗",
            check=lambda v: v.event_name == name or bool(_event_rows(v)),
        )


    def next_sign(self, page, pending, checked, *, completed=None, invalidate=None):
        """Confirm absent or completed tabs without counting them as claims."""
        stable = 0
        previous_rows = ()
        previous_marks = ()
        previous_edge = ""
        scrolled = None
        seen_marks = set()
        pc_list = page.pc and (page.scene == "event_list" or any(
            pc_ui.completed_event(page, key) for key in pending
        ))
        checking_list = pc_list or page.scene == "event_list"
        original_pc = page.pc
        remaining = 6 if checking_list else 4
        while remaining:
            remaining -= 1
            # Android can retain only the home glyph for a frame during a
            # slide. Like a blank frame this resets evidence and permits no input.
            unreadable = not page.pc and page.scene == "inner_page"
            if checking_list and (page.pc != original_pc or not unreadable and page.scene not in (
                "signin", "event_list", "unknown", "black", "world_loading"
            )):
                raise Manual("活动列表已变化，未执行签到")
            ready = page.scene in ("signin", "event_list") and not screens.overlay(page)
            edge = page.event_clip if not page.pc and page.scene == "event_list" else ""
            if edge and not page.single("close"):
                ready = False
            if scrolled:
                # The strip moves by one row. Require the five overlapping
                # labels, in order, before using any newly revealed card.
                expected, overlap = scrolled
                labels = tuple(h.text for h in page.event_rows)
                ready = ready and edge == expected and len(labels) == 6 and (
                    labels[:-1] if edge == "top" else labels[1:]
                ) == overlap
            marks = tuple(k for k in pending if ready and page.pc and pc_ui.completed_event(page, k))
            seen_marks.update(marks)
            if page.pc and (page.scene == "event_list" or seen_marks):
                # A tick can fade before the row label does. Never interpret
                # losing a previously seen tick as permission to open its tab.
                rows = _pc_sign_anchors(page, pending, marks) if ready and seen_marks == set(marks) else ()
            else:
                name = page.event_name if page.event_name in pending else next(
                    (key for key in pending if page.single(key)), None
                )
                if checking_list and not ready:
                    name = None
                if name:
                    return name, page
                rows = _sign_anchors(page, pending) if ready else ()
            # Both expired tabs may disappear. In that case only a complete
            # list with the same rows on three consecutive frames suffices.
            if not rows:
                stable = 0
            elif edge == previous_edge and marks == previous_marks and len(previous_rows) == len(rows) and all(
                # A fixed-width label crop can shift the x centre by 16 px
                # relative to full-page OCR. Neither changes the row height.
                a.text == b.text and near(a.point, b.point, 18 if checking_list else 8)
                and abs(a.point[1] - b.point[1]) <= (6 if page.pc else 8)
                for a, b in zip(previous_rows, rows)
            ):
                stable += 1
            else:
                stable = 1
            if stable >= 3 and (pc_list or marks or page.scene == "event_list"):
                for key in marks:
                    self.log(EVENT_NAMES[key] + " · 活动列表已确认完成")
                    if completed is not None:
                        completed.append(key)
                    pending.remove(key)
                for key in pending:
                    if page.single(key):
                        return key, page
                if not edge or scrolled:
                    break
                up = edge == "bottom"
                overlap = tuple(h.text for h in (rows[1:] if up else rows[:-1]))
                scrolled = ("top" if up else "bottom", overlap)
                self.wait(0)
                self.device.gesture(213, 540 if up else 375, 213, 375 if up else 540, 530)
                self.log("城中大事 · 滑动核对未完整显示的活动")
                remaining, stable, rows = 6, 0, ()
            previous_rows, previous_marks, previous_edge = rows, marks, edge
            if remaining:
                self.wait(self.timing.poll_ms / 1000)
                if invalidate:
                    invalidate()
                # Observe each intermediate frame so even one blank frame
                # invalidates earlier evidence that a tab is absent.
                page = self.observe() if checking_list else self.until(
                    {"signin", "event_list"}, self.timing.page_seconds, "未确认活动列表"
                )
        missing = "、".join(EVENT_NAMES[k] for k in pending)
        if stable >= 3:
            if missing:
                self.log(f"{missing}入口未显示，可能已领完或活动结束，本次跳过")
            return None, page
        verified = "、".join(EVENT_NAMES[k] for k in checked)
        prefix = f"已核对{verified} · " if verified else ""
        raise Manual(f"{prefix}未确认{missing}，请核对活动列表或签到设置")


    def select_sign_event(self, page, pending, checked, completed, *, invalidate=None):
        while pending:
            name, page = self.next_sign(
                page, pending, checked, completed=completed, invalidate=invalidate
            )
            if not name:
                break
            label = EVENT_NAMES[name]
            switch = page.event_name != name
            if switch:
                self.press(page, name, label)
            if switch or invalidate is None or not _sign_content_ready(page):
                if invalidate:
                    invalidate()
                page = self.until(
                    {"signin"}, self.timing.page_seconds, f"未确认{label}的今日奖励",
                    check=lambda v, expected=name: v.event_name == expected and _sign_content_ready(v),
                )
            if not page.pc or not pc_ui.completed_event(page, name):
                return name, page
            # A tick can first become legible when the tab expands. Pass
            # this frame back through the same three-read check before acting.
        return None, page


    @staticmethod
    def sign_result(checked, claimed, available, skipped=(), completed=()):
        summary = "、".join(EVENT_NAMES[k] for k in checked)
        notes = []
        if completed:
            notes.append("、".join(EVENT_NAMES[k] for k in completed) + "已完成")
        if skipped:
            notes.append("、".join(EVENT_NAMES[k] for k in skipped) + "入口未显示，已跳过")
        suffix = " · ".join(notes)
        if not checked:
            return "empty", suffix
        if suffix:
            suffix = " · " + suffix
        if available:
            return "available", "仅检查 · " + "、".join(available) + "可签，未领取" + suffix
        if not claimed:
            return "empty", summary + (
                "今日均已领取" if len(checked) > 1 else "今日已领取"
            ) + suffix
        return "done", f"已检查{summary}，领取 {claimed} 项" + suffix


    def sign(self):
        if not self.options.sign_enabled:
            return "skip", "签到已关闭"
        page = self.open_page("events", "城中大事", {"event_list", "signin"})
        page = self.settle_sign_entry(page)
        # The left side lists events even while the previous event is fading out.
        # Track the full selection, not just the labels visible on the first frame.
        # A generic sign-in button cannot identify a missing event.
        checked = list(self.confirmed_signs)
        pending = [name for name in self.options.events if name not in checked]
        claimed = len(checked)
        available = []
        completed = []
        while pending:
            name, page = self.select_sign_event(page, pending, checked, completed)
            if not name:
                break
            pending.remove(name)
            label = EVENT_NAMES[name]
            if name == "fortnight":
                current = self._fortnight(page)
                if current is None:
                    checked.append(name)
                    page = self.observe()
                    continue
                page = current
            elif name == "opening":
                current = self._opening(page)
                if current is None:
                    checked.append(name)
                    page = self.observe()
                    continue
                page = current
            if page.sign_status == "done":
                self.log(
                    label
                    + (
                        " · 已领取，明日可领"
                        if page.find("tomorrow")
                        else " · 今日已领取"
                    )
                )
            elif page.sign_status == "available" and not self.options.claim_sign:
                self.log(label + " · 今天可签，按设置跳过领取")
                available.append(label)
            elif page.sign_status == "available":
                result, detail = self.claim(
                    page, "sign_take", label + "今日免费奖励", "sign_done"
                )
                self.log(label + " · " + detail)
                if result == "done":
                    # The original card, not just an item popup, was verified.
                    # If the app now crashes while switching events, skip this
                    # card even if the restarted client first shows cached UI.
                    self.confirmed_signs.append(name)
                    self.claim_started = False
                    claimed += 1
                if pending:
                    page = self.sign_after_claim(name)
            else:
                raise Manual(label + "领取条件不明确，未点击")
            checked.append(name)
        return self.sign_result(checked, claimed, available, pending, completed)


    def _daily(self, task):
        if task == "mail":
            return self.mail()
        if task == "sign":
            return self.sign()
        if task == "roam":
            from .roam import collect
            self.return_home()
            note = collect(self)
            self.return_home()
            return "done", note
        if task == "warrant":
            return warrant.run_warrant(self)
        if task == "estate":
            from .estate import run

            return run(self)
        raise Manual("无法识别的日常任务")


    def _resume_daily(self, task, next_task=None):
        state = inactive(self.device)
        self.report(state)
        if state.key != "crash":
            raise Manual(state.label + "，已停止操作")
        if self.claim_started:
            raise Manual(state.label + "，领取结果不明，不会重复点击")
        # Android may publish the crash before it assigns focus to HOME.
        # Never wait through a switch to another app or accept a missing focus.
        deadline = self.clock() + 12
        while True:
            launcher = self.device.at_launcher()
            if launcher is True:
                break
            if launcher is not None or self.clock() >= deadline:
                raise Manual(state.label + "，未确认安卓桌面，已停止操作")
            self.report(State("crash_wait_home", "游戏异常退出 · 等待安卓桌面", "wait"))
            self.wait(0.5)
        self.recovered = True
        self.report(State("recover_daily", "游戏异常退出 · 准备恢复日常", "wait"))
        self.log(f"将重启游戏并继续{NAMES[task]}，本轮仅恢复一次")
        self.wait(1.5)
        self.task = "enter"
        try:
            entry = self.enter(next_task if task == "enter" else task, recovering=True)
        finally:
            self.task = task
        if task == "enter":
            return entry
        self.log(f"游戏已恢复，继续{NAMES[task]}")
        return self._daily(task)


    def _daily_handoff(self, *, home_only=False):
        """Continue from two stable, known screens with no unresolved claim."""
        state = self.last_state
        if self.claim_started or self.battle_pending or state is None or self.task not in TASK_PAGES:
            return False
        transient = {"black", "unknown", "world_loading"}
        difficulty = not home_only and self.task == "battle" and state.key == "battle_stage"
        if state.mode != "ready" and not difficulty and not (state.mode == "wait" and state.key in transient):
            return False

        def anchor(view):
            if view.size != screens.BASE:
                return None
            if view.scene == "home":
                if view.in_menu:
                    for key in ("mail", "events", "warrant", "estate", "guide"):
                        if hit := view.single(key):
                            return hit
                    if view.pc and pc_ui.menu(view):
                        return screens.at(
                            view, "城中大事|待办事项|侦探行令|地产", 640, 359, 500, 60
                        )
                return view.single("menu")
            if home_only or view.scene not in TASK_PAGES[self.task]:
                return None
            if view.scene == "estate":
                if not screens.income(view):
                    return None
                return screens.at(view, "城市地产", 103 if view.pc else 161, 43)
            if view.scene in warrant.PAGES:
                return warrant.exit_button(view)
            if view.scene in ("coffee_menu", "coffee_peak"):
                if view.pc:
                    return screens.at(view, "日常营业", 130, 92, 95, 36)
                close = view.single("close")
                if close and warrant.inside(close, (1185, 42), 12, 10):
                    return close
                return None
            if view.scene in entry.LAYERS:
                if view.pc and view.scene in entry.PC_BACK:
                    # Never hand off from a bag, a pending selection or a dialog.
                    return next((h for h in view.hits if not h.icon and h.score >= .92
                                 and h.text in {"侧写", "角色身份", "角色列表", "选择角色", "万能事务",
                                                "相关活动地点", "内幕交换"}), None)
                point = entry.exit_point(view)
                if isinstance(point, tuple):
                    return Hit("exit", (point[0] - 4, point[1] - 4, 8, 8), 1, "exit")
                return None
            if view.pc:
                return pc_ui.exit_anchor(view)
            close = view.single("close")
            if close and warrant.inside(close, (1185, 42)):
                return close
            return None

        try:
            previous = self.task
            if difficulty:
                # The ordinary observer rejects a difficulty panel. Use the
                # battle reader only before entry, then let close_difficulty
                # recheck the same stage, tier, price and exit on fresh frames.
                from . import combat_nav

                for attempt in range(6):
                    if attempt:
                        self.wait(.25)
                    stage = combat_nav.read(self)
                    if screens.overlay(stage):
                        return False
                    if not (stage.dark or stage.transition or stage.scene in transient):
                        break
                else:
                    return False
                name, tier = screens.stage_name(stage), screens.tier(stage)
                if (stage.scene != "battle_stage" or not name or not tier
                        or name != self.battle_name or (self.battle_tier and tier != self.battle_tier)
                        or not screens.entrance(stage, tier, name)):
                    return False
                fresh = combat_nav.close_difficulty(self, name, tier)
            else:
                def sample(_):
                    frame = self.observe()
                    if frame.pc != (getattr(self.device, "is_pc", False) is True):
                        raise Manual("画面与当前设备不匹配，未交接")
                    if screens.overlay(frame) or screens.free_claim_blocked(frame):
                        raise Manual("页面存在弹窗或消耗提示，未交接")
                    if frame.dark or frame.transition or self.last_state.key in transient:
                        return None
                    if self.last_state.mode != "ready":
                        raise Manual("页面不允许交接")
                    hit = anchor(frame)
                    return (frame, hit) if hit else None

                def same(a, b):
                    if (a[0].pc != b[0].pc or a[0].scene != b[0].scene
                            or bool(a[0].in_menu) != bool(b[0].in_menu)):
                        raise Manual("交接时页面已变化")
                    return stable(*a, *b)

                pair = stable_pair(self.wait, sample, same, interval=.4)
                if not pair:
                    return False
                fresh = pair[1][0]
            if fresh.scene == "home":
                return True
            try:
                self.task = f"handoff:{previous}"
                self.return_home(fresh)
            finally:
                self.task = previous
            if difficulty:
                return True
            home_only = True
            return stable_pair(self.wait, sample, same, interval=.4) is not None
        except (Manual, DeviceError) as exc:
            from .pipeline.context import is_stopped

            if is_stopped(exc):
                raise
            # A failed navigation sub-graph records its own error first.
            # Clear it so the original task failure, not the return failure,
            # remains the reported reason when the caller re-raises.
            if self.pipeline_navigation is not None:
                session = self.pipeline_navigation[0]
                if session.error is exc:
                    session.clear_error()
            self.log(f"未能安全返回，已停止 · {exc}")
            return False
