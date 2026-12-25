"""Runner mixin for free daily rewards (mail, sign, estate, warrant, roam)."""

from __future__ import annotations

from . import entry, pc_ui, screens, warrant
from .adb import DeviceError
from .flow_types import NAMES, TASK_PAGES, Manual, stable
from .states import State, inactive
from .vision import EVENT_NAMES, Hit


class RewardTasks:
    def claim(self, view, key, label, empty_key):
        if view.find(empty_key):
            return "empty", "无需领取"
        pending = view.single(key) if key == "sign_take" and view.pending_sign else None
        self.press(view, key, label, bottom=0.42 if key == "mail_all" else 0)
        deadline = self.clock() + (
            max(20, self.timing.page_seconds) if pending else self.timing.page_seconds
        )
        settled_since = None
        dismissed = False
        while True:
            result = self.observe()
            if (
                pending
                and view.event_name == "fortnight"
                and result.scene == "sign_showcase"
            ):
                self.press(
                    result, "dismiss", "关闭馨西亚二世展示", scope="fortnight_showcase"
                )
                continue
            if result.scene in ("reward", "item_received"):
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
            if (
                key == "sign_take"
                and result.scene == "signin"
                and result.event_name == view.event_name
                and (
                    result.sign_status == "done"
                    or (
                        pending is not None
                        and result.event_name == "opening"
                        and result.sign_status == "other_week"
                    )
                )
                and (
                    not pending
                    or any(
                        max(abs(a - b) for a, b in zip(h.point, pending.point)) <= 23
                        for h in result.find("taken")
                    )
                )
            ):
                if dismissed or not pending:
                    return "done", "已确认今日签到完成"
                # Some reward overlays appear after the card itself has changed.
                if settled_since is None:
                    settled_since = self.clock()
                if self.clock() - settled_since >= 2.5:
                    return "done", "已确认今日签到完成"
            elif key == "sign_take":
                settled_since = None
            if (
                key == "mail_all"
                and result.scene == view.scene
                and result.find(empty_key)
            ):
                if dismissed:
                    return "done", "已确认奖励提示及邮箱无待领取附件"
                # The receive-all button can dim before the result animation.
                if settled_since is None:
                    settled_since = self.clock()
                    self.log("邮件领取已提交，等待物品结果")
                if self.clock() - settled_since >= 3:
                    return "done", "已确认邮箱无待领取附件，未读到物品明细"
            elif key == "mail_all":
                settled_since = None
            if self.clock() > deadline:
                raise Manual("领取结果未确认，不重复点击")
            self.wait(self.timing.poll_ms / 1000)


    def mail(self):
        box = self.open_page("mail", "邮箱", {"mailbox"})
        if not self.options.claim_mail:
            if box.find("mail_empty"):
                return "empty", "仅检查 · 无待领取附件"
            if not box.single("mail_all", bottom=0.42):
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
            start, end, other, label = (
                (1050, 500),
                (450, 500),
                "opening_prev",
                "右侧卡片",
            )
            direction = "向右滑动查看"
        elif page.single("opening_prev"):
            start, end, other, label = (
                (450, 500),
                (1050, 500),
                "opening_next",
                "左侧卡片",
            )
            direction = "向左滑动查看"
        else:
            return page
        self.wait(0.25)
        fresh = self.observe()
        if (
            self.last_state.mode != "ready"
            or fresh.scene != "signin"
            or fresh.event_name != "opening"
            or fresh.sign_status != "other_week"
            or screens.overlay(fresh)
        ):
            raise Manual("开幕签到画面已变化，未滑动卡片")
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


    def next_sign(self, page, pending, checked, *, invalidate=None):
        """Recheck absent tabs on a loaded event page without claiming them."""
        stable = 0
        previous = None
        for attempt in range(4):
            name = (
                page.event_name
                if page.event_name in pending
                else next((key for key in pending if page.single(key)), None)
            )
            if name:
                return name, page
            # A title alone can survive a tab animation. Require the active
            # sidebar entry and an independent page anchor on fresh reads.
            active = page.event_name
            loaded = (
                active and page.scene == "signin" and page.single(active)
                and page.sign_status in ("done", "available", "other_week")
                and not screens.overlay(page)
                and not any(page.find(key) for key in pending)
                and (
                    page.single("close") or page.fortnight_grid or page.opening_grid
                    or any(not h.icon and h.score >= 0.85 and 40 < h.point[0] < 300
                           and 100 < h.point[1] < 660 and len(h.text) >= 3
                           and h != page.single(active) for h in page.hits)
                )
            )
            stable = (stable + 1 if active == previous else 1) if loaded else 0
            previous = active
            if attempt < 3:
                self.wait(self.timing.poll_ms / 1000)
                if invalidate:
                    invalidate()
                page = self.until(
                    {"signin", "event_list"}, self.timing.page_seconds, "未确认活动列表"
                )
        missing = "、".join(EVENT_NAMES[k] for k in pending)
        if stable >= 3:
            self.log(f"{missing}入口未显示，可能已领完或活动结束，本次跳过")
            return None, page
        completed = "、".join(EVENT_NAMES[k] for k in checked)
        prefix = f"已核对{completed} · " if completed else ""
        raise Manual(f"{prefix}未确认{missing}，请核对活动列表或签到设置")


    @staticmethod
    def sign_result(checked, claimed, available, skipped=()):
        summary = "、".join(EVENT_NAMES[k] for k in checked)
        suffix = "、".join(EVENT_NAMES[k] for k in skipped)
        if suffix:
            suffix += "入口未显示，已跳过"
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
        # The left menu appears first. The reward grid and tomorrow/today
        # ribbon animate in later, even when the correct event is selected.
        if page.scene == "event_list":
            self.log("等待活动列表和奖励卡片展开")
            self.wait(1.05)
            page = self.until(
                {"event_list", "signin"}, self.timing.page_seconds, "未确认活动列表"
            )
        if page.event_name and page.sign_status == "unknown":
            page = self.until(
                {"signin"},
                self.timing.page_seconds,
                "签到卡片尚未加载完成",
                check=lambda v: bool(v.event_name) and v.sign_status != "unknown",
            )
        # The left side lists events even while the previous event is fading out.
        # Track the full selection, not just the labels visible on the first frame.
        # A generic sign-in button cannot identify a missing event.
        checked = list(self.confirmed_signs)
        pending = [name for name in self.options.events if name not in checked]
        claimed = len(checked)
        available = []
        while pending:
            name, page = self.next_sign(page, pending, checked)
            if not name:
                break
            pending.remove(name)
            label = EVENT_NAMES[name]
            if page.event_name != name:
                self.press(page, name, label)
            page = self.until(
                {"signin"},
                self.timing.page_seconds,
                f"未确认{label}的今日奖励",
                check=lambda v, expected=name: (
                    v.event_name == expected and v.sign_status != "unknown"
                ),
            )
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
                    page = self.until(
                        {"signin"},
                        self.timing.page_seconds,
                        "请先关闭奖励弹窗",
                        check=lambda v, expected=name: v.event_name == expected,
                    )
            else:
                raise Manual(label + "领取条件不明确，未点击")
            checked.append(name)
        return self.sign_result(checked, claimed, available, pending)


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


    def _daily_handoff(self):
        """Continue from two stable, known screens with no unresolved claim."""
        def mode_ok():
            return self.last_state is not None and (
                self.last_state.mode == "ready"
                or (self.task == "battle" and self.last_state.key == "battle_stage")
            )

        if (
            self.claim_started
            or not mode_ok()
            or self.task not in (
                "mail", "sign", "estate", "warrant", "roam", "battle", "gift", "coffee"
            )
        ):
            return False

        def anchor(view):
            if view.size != screens.BASE or screens.overlay(view) or view.dark:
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
            if view.scene not in TASK_PAGES[self.task]:
                return None
            if view.scene == "estate":
                if not screens.income(view):
                    return None
                return screens.at(view, "城市地产", 103 if view.pc else 161, 43)
            if view.scene in warrant.PAGES:
                return warrant.exit_button(view)
            if view.scene == "battle_stage":
                name, tier = screens.stage_name(view), screens.tier(view)
                start = screens.entrance(view, tier, name) if name else None
                if not start:
                    return None
                if view.pc:
                    return start
                close = view.single("close")
                if close and warrant.inside(close, (1185, 42), 12, 10):
                    return close
                return None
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
            first = self.observe()
            hit = anchor(first)
            if not hit or not mode_ok():
                return False
            self.wait(0.4)
            fresh = self.observe()
            if (
                not mode_ok()
                or first.pc != fresh.pc
                or not stable(first, hit, fresh, anchor(fresh))
                or bool(first.in_menu) != bool(fresh.in_menu)
            ):
                return False
            previous = self.task
            try:
                self.task = f"handoff:{previous}"
                if fresh.scene == "battle_stage":
                    from . import combat_nav

                    fresh = combat_nav.close_difficulty(
                        self, screens.stage_name(fresh), screens.tier(fresh)
                    )
                if fresh.scene != "home":
                    self.return_home(fresh)
            finally:
                self.task = previous
            return True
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
