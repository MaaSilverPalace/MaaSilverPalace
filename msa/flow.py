"""Bounded, feedback-driven task runner for Android and the PC client."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from random import uniform
from time import monotonic, sleep

from . import entry, failure_trace, pc_ui, profiling, screens, warrant
from .dungeons import GROUPS
from .flow_enter import EnterTasks, LaunchBudget
from .flow_rewards import RewardTasks
from .flow_types import (
    GUIDE_PAGES,
    NAMES,
    TASK_PAGES,
    ActivityLocked,
    Manual,
    PageTimeout,
    TaskOptions,
    Timing,
    plan,
    stable,
)
from .probes import home_visible, menu_visible, wait_for_arrival
from .states import State, identify
from .ui_stability import near, stable_pair
from .viewport import control_visible
from .vision import EVENT_NAMES, Hit, View, Vision


def paced_delay(seconds, task, state):
    """Small settling margin for ordinary UI transitions only."""
    if (0.25 <= seconds <= 1.5 and task in (NAMES.keys() - {"battle"}) | {"activity", "locate"}
            and state and state.mode == "ready"
            and not state.key.startswith(("battle", "combat", "practice", "coffee_heat", "coffee_foam"))):
        return seconds + uniform(0, min(0.080, seconds * 0.10))
    return seconds


def classify_state(runner, view, *, accepted_entrances=(), accept_update=False):
    """Interpret one observation identically in direct and cached execution."""
    state = identify(view)
    # The shop keeps rendering its order controls until the round timer ends.
    if (
        runner.task == "activity"
        and runner.last_state
        and runner.last_state.key == "coffee_wait"
        and state.key in ("coffee_beans", "coffee_mix")
    ):
        state = runner.last_state
        if view.pc:
            from .coffee import round_seconds

            remaining = round_seconds(view, minimum=1)
            progress = f"倒计时 {remaining // 60}:{remaining % 60:02d}" if remaining else ""
            state = replace(state, progress=progress)
    if (
        state.key in accepted_entrances
        and runner.task == "enter"
        and state.key in ("battle_stage", "battle_map")
        and state.key == view.scene
    ):
        state = replace(state, mode="ready")
    if accept_update and runner.task == "enter" and (
        state.key == "confirm_download" or
        (state.key in {"download", "verify", "unknown"} and screens.update_download(view))
    ):
        state = State("confirm_download", "核对游戏资源下载", "wait")
    if accept_update and state.key == "restart" and runner.task == "enter":
        state = replace(
            state, label="更新完成 · 核对重启提示", mode="wait", hint=""
        )
    return state


class Runner(EnterTasks, RewardTasks):
    def __init__(
        self,
        device,
        vision: Vision,
        emit,
        wait=sleep,
        clock=monotonic,
        *,
        on_state=None,
        serial="",
        auto_launch=True,
        restart_after_update=True,
        farm_revision=None,
        timeout=90,
        timing: Timing | None = None,
        options: TaskOptions | None = None,
    ):
        self.device, self.vision, self.emit = device, vision, emit
        # Only valid while handling a synchronous MaaFramework action.
        self.pipeline_navigation = None
        self.serial = serial
        self.wait, self.clock = profiling.timed_wait(wait), clock
        self._task = ""
        self.task = ""
        profiling.set_platform(
            "PC" if getattr(device, "is_pc", False) is True else "Android"
        )
        self.round_number = 0
        self.stabilizer_used = 0
        self.stabilizer_stock = None
        self.battle_tier = ""
        self.battle_name = screens.DRILL
        self.battle_total = 0
        self.repeat_stage = False
        self.same_next = False
        self.previous = ""
        self.sent = Counter()
        self.confirmed_signs = []
        self.recovered = False
        self.claim_started = False
        self.battle_pending = False
        self.monthly_unconfirmed = False
        self.on_state = on_state
        self.auto_launch = auto_launch
        self.restart_after_update = auto_launch is True and restart_after_update is True
        self.farm_revision = farm_revision
        self.daily_stage = None
        self.single_stage = None
        self.daily_window = None
        self.timing = timing if timing is not None else Timing()
        self.options = options if options is not None else TaskOptions()
        self.timeout = max(10, min(120, int(timeout)))
        self.last_state = None


    def report(self, state):
        failure_trace.event("state", page=state.key, mode=state.mode)
        previous = self.last_state
        self.last_state = state
        # Cooldown appears before the estate wallet finishes animating. Keep
        # the timer visible, but only publish a balance repeated on the next frame.
        if state.key == "estate" and state.progress and not (
            previous and previous.key == state.key and previous.progress and previous.amount == state.amount
        ):
            state = replace(state, amount="")
        if self.on_state:
            self.on_state(state)
        elif self.previous != state.key:
            self.log("识别画面 · " + state.summary)
        self.previous = state.key


    def log(self, message):
        failure_trace.event("log", detail=message)
        self.emit("log", message=message)


    @property
    def task(self):
        return self._task


    @task.setter
    def task(self, value):
        self._task = value
        profiling.set_task(value)


    def observe(
        self, *, accepted_entrances=(), accept_update=False, image=None
    ) -> View:
        if image is None:
            image = self.device.screenshot()
        view = self.vision.read(image)
        failure_trace.observed(image, view)
        state = classify_state(self, view, accepted_entrances=accepted_entrances,
                               accept_update=accept_update)
        self.report(state)
        if state.mode == "manual":
            raise Manual(state.label + "，请在游戏中手动处理")
        return view


    @property
    def fast_frames(self):
        return getattr(self.vision, "backend", None) == "fast" and getattr(
            self.device, "enhanced_capture", False
        )


    def early_page(self, delay, sample, ready):
        """Spend only the extra animation delay. A probe can request a full read."""
        if not self.fast_frames:
            self.wait(delay)
            return None
        end = self.clock() + delay
        image = sample()
        if image is not None:
            view = self.observe(image=image)
            if (
                self.last_state.mode == "ready"
                and not screens.overlay(view)
                and ready(view)
            ):
                return view
        self.wait(max(0, end - self.clock()))
        return None


    def until(
        self,
        scenes: set[str],
        seconds: int,
        hint: str,
        *,
        check=None,
        startup=False,
        transition="",
        leaving_menu=False,
        arrival="",
    ) -> View:
        budget = startup if isinstance(startup, LaunchBudget) else LaunchBudget(self.clock() + seconds)
        deadline = budget.deadline
        login_since = None
        poll = self.timing.poll_ms / 1000
        settling = 0
        saw_loading = False
        image = None
        while True:
            if (
                image is None
                and leaving_menu
                and self.last_state
                and self.last_state.key == "menu"
                and self.fast_frames
                and poll <= 0.7
                and self.clock() + poll < deadline
            ):
                # During map unload the old menu can remain fully visible.
                # Two matching icons only allow one wait, never an action.
                image = self.device.screenshot()
                if menu_visible(self.vision, image):
                    self.wait(poll)
                    image = None
            current = self.observe(
                accepted_entrances=scenes,
                accept_update=startup and self.restart_after_update,
                image=image,
            )
            image = None
            if self.last_state.key == "confirm_download":
                if self.clock() > deadline:
                    raise Manual("游戏资源下载未开始，不重复提交")
                self.confirm_update(current)
                self.wait(1)
                continue
            if self.last_state.key == "restart":
                return current
            if startup and current.scene == "reward":
                from .warrant_rewards import receipt_button

                if receipt_button(current):
                    raise Manual("检测到行录奖励弹窗，已停止")
            if (
                self.last_state.mode == "ready"
                and current.scene in scenes
                and (not check or check(current))
            ):
                return current
            if self.last_state.key == "login_pending":
                if login_since is None:
                    login_since = self.clock()
                if self.clock() - login_since >= 12:
                    raise Manual("等待登录，请在模拟器内完成登录")
            else:
                login_since = None
            if self.task == "enter" and self.last_state.progress:
                budget.observe(self.last_state, self.clock(), self.timeout)
                deadline = max(deadline, budget.deadline)
            if self.clock() > deadline:
                if not transition:
                    error = PageTimeout if arrival == "estate" or (arrival == "menu" and check) else Manual
                    raise error(hint + "。当前状态 · " + self.last_state.summary)
                # Slow map unloads can keep rendering the original menu well
                # after an accepted tap. Observe one more bounded window. This
                # never sends a second tap or bypasses a blocking state.
                self.log(f"{transition}切换较慢，继续等待 20 秒，不重复点击")
                transition = ""
                deadline = self.clock() + 20
            if arrival and self.fast_frames and poll <= 0.7 and self.clock() < deadline:
                if current.scene in scenes and settling < 2:
                    # The heading may precede the wallet or the Warrant controls.
                    settling += 1
                    self.wait(0.2)
                    continue
                if current.scene == "world_loading":
                    saw_loading = True
                if current.scene in ("unknown", "black") or (
                    arrival == "menu" and current.scene == "world_loading"
                ):
                    # Keep the normal rate before the long estate loading card.
                    early = arrival == "estate" and not saw_loading
                    image = wait_for_arrival(self, arrival, poll, deadline, early=early)
                    continue
            self.wait(poll)

    def confirm_control(self, view, button, error, *, interval=.22, sliding=False, blocked=screens.overlay):
        """Observe only. A gap discards the previous hit, never the original page."""
        origin = view
        if blocked(origin):
            raise Manual(error)
        initial = None if view.dark or view.transition else button(view)
        identity = (initial.icon, initial.text) if initial else None
        tab = view.active_warrant

        def observe(index):
            nonlocal tab, identity
            if index == 0:
                return (origin, initial) if initial else None
            fresh = self.observe()
            if (fresh.pc != origin.pc or fresh.size != origin.size or blocked(fresh)
                    or (fresh.event_name and fresh.event_name != origin.event_name)
                    or (tab and fresh.active_warrant and fresh.active_warrant != tab)):
                raise Manual(error)
            if fresh.dark or fresh.transition:
                return None
            if origin.scene == "title" and (
                    fresh.scene == "title_loading" or fresh.scene == "title" and not fresh.on_title):
                return None
            if (origin.scene == "signin" and fresh.scene == "event_list"
                    and not fresh.event_name):
                return None
            # A clipped Android sidebar loses its scene when a single row
            # fades. Drop the pair until both frames show the list again.
            if (not origin.pc and origin.scene == "event_list" and fresh.scene == "inner_page"
                    and origin.event_clip and fresh.event_clip == origin.event_clip):
                return None
            if fresh.scene not in (origin.scene, "unknown"):
                raise Manual(error)
            verify = button(fresh)
            # The Chronicle highlight may reappear after the page title.
            tab = tab or fresh.active_warrant
            if (self.last_state.mode != "ready" or fresh.scene != origin.scene
                    or fresh.event_name != origin.event_name or fresh.active_warrant != tab
                    or (origin.scene == "home" and bool(fresh.in_menu) != bool(origin.in_menu))):
                return None
            # A position change starts a fresh pair. A different control must
            # not inherit the original intent even when its position matches.
            if verify and not sliding:
                if identity and identity != (verify.icon, verify.text):
                    raise Manual(error)
                identity = (verify.icon, verify.text)
            return (fresh, verify) if verify else None

        def matches(previous, current):
            return (previous[0].active_warrant == tab and stable(*previous, *current)
                    and control_visible(self.device, current[1].point))

        attempts = 14 if origin.pc and origin.scene == "title" else 6
        pair = stable_pair(self.wait, observe, matches, attempts=attempts, interval=interval)
        if pair:
            return pair[0][0], pair[1][0], pair[1][1]
        if sliding and origin.scene == "home" and origin.in_menu:
            raise PageTimeout(error)
        raise Manual(error)

    def press(self, view: View, key: str, label: str, *, bottom=0.0, scope=""):
        failure_trace.event("control", key=key)
        if self.task in {"warrant", "locate"}:
            allowed = {
                "home": {"menu", "warrant"},
                "mailbox": {"close"},
                "event_list": {"close"},
                "signin": {"close"},
                "training": {"close"},
                "warrant_book": {"warrant_log"},
                "warrant_preview": {"warrant_book"},
                "warrant_log": {
                    "warrant_book",
                    *("warrant_" + t for t in warrant.TABS),
                },
            }
            if self.task == "warrant" and not view.pc and view.scene in warrant.PAGES:
                allowed[view.scene].add("warrant_close")
            if key not in allowed.get(view.scene, set()) or (
                key == "warrant" and not view.in_menu
            ):
                raise Manual("行令检查仅允许切换页面")

        group_tab = key in GROUPS and view.scene == "training"
        sign_tab = key in EVENT_NAMES and view.scene in ("event_list", "signin")
        card = view.single(key) if key == "sign_take" and view.pending_sign else None
        if group_tab:
            group = identify(view).key

        def button(page):
            if sign_tab and page.pc and pc_ui.completed_event(page, key):
                raise Manual(f"{label}已显示完成标记，未点击")
            if key == "sign_take":
                if (page.sign_status == "unknown" or not page.event_name
                        or page.scene != "signin"):
                    return None
                if (page.sign_status != "available"
                        or (page.pc and pc_ui.completed_event(page, page.event_name))):
                    raise Manual("签到状态已变化，未点击")
            if key == "mail_all" and (page.find("mail_empty") or screens.free_claim_blocked(page)):
                raise Manual("邮件领取状态已变化，未点击")
            if key == "warrant_close":
                return warrant.exit_button(page)
            if group_tab and page.scene == "training" and identify(page).key != group:
                raise Manual(f"{label}位置或页面已变化，未点击")
            hit = page.single(key, bottom=bottom)
            if card and hit and not near(card.point, hit.point, 23):
                raise Manual("签到卡片已变化，未点击")
            if sign_tab and page.pc and hit and page.scene == "event_list" and not any(
                row.text == EVENT_NAMES[key] and near(row.point, hit.point, 6)
                for row in pc_ui.event_rows(page)
            ):
                return None
            if key == "close" and hit and page.scene == "training" and not warrant.inside(hit, (1185, 42)):
                raise Manual("未确认历练页关闭按钮，停止切换任务")
            return hit

        target = button(view)
        # A missing label can fade in after the page heading. Conflicting
        # matches and an unverified title/award are never a navigation hint.
        if (target is None and not group_tab and not sign_tab
                and key not in {"mail_all", "sign_take", "close", "warrant_close"}
                and (key in {"start", "dismiss"} or view.find(key, bottom=bottom))):
            raise Manual(f"未找到唯一的{label}，可在识别调试中检查或校准")
        action = (
            self.task,
            self.round_number,
            self.recovered,
            scope or view.event_name or view.scene,
            key,
        )
        if self.sent[action]:
            raise Manual(f"{label}已点击过一次，不重复提交")
        menu_entry = view.scene == "home" and view.in_menu and key in {
            "events", "guide", "estate", "mail", "warrant"
        }
        if key == "start":
            if view.scene != "title" or not view.on_title:
                raise Manual("未确认标题页，未点击" + label)
            view, fresh, verify = self.confirm_control(
                view, button, "未能连续确认标题页开始提示，未点击"
            )
            if not view.on_title or not fresh.on_title:
                raise Manual("标题页已变化，未点击" + label)
            target = button(view)
        else:
            blocked = screens.overlay
            if key == "dismiss":
                from .free_rewards import dismissal_blocked

                if view.scene not in {"reward", "sign_showcase"}:
                    raise Manual("未确认奖励或展示页面，未关闭")
                blocked = dismissal_blocked
            view, fresh, verify = self.confirm_control(
                view, button, f"未能连续确认{label}，未点击",
                sliding=menu_entry or group_tab or sign_tab, blocked=blocked,
            )
            target = button(view)
        if not target or self.last_state.mode != "ready" or not stable(view, target, fresh, verify):
            raise Manual(f"{label}位置或页面已变化，未点击")
        x, y = verify.point
        if not (0 <= x < fresh.size[0] and 0 <= y < fresh.size[1]):
            raise Manual("识别结果超出画面范围")
        self.wait(0)
        if key in {"mail_all", "sign_take"}:
            self.claim_started = True
        pc = getattr(self.device, "is_pc", False) is True
        if pc and key == "menu":
            from .pc_hud import world_anchor

            if not world_anchor(view) or not world_anchor(fresh):
                raise Manual("未核实 PC 主城操作提示，未按 Esc")
            self.sent[action] += 1
            self.device.back()
            self.log("已按 Esc 打开 PC 菜单")
        else:
            self.sent[action] += 1
            self.device.tap(x, y)
            self.log("已点击" + label)
        self.wait(self.timing.post_tap_ms / 1000)
        return fresh


    def _mailbox_ready(self, view):
        # Arrival only. A footer can appear before the neighbouring delete
        # label. Both claim paths still require the actual verified button.
        if (view.scene != "mailbox" or view.transition or screens.overlay(view)
                or not (view.find("mail_empty") or len(view.find("mail_all", bottom=.85)) == 1)):
            return False
        if view.pc:
            return bool(pc_ui.exit_anchor(view))
        templates = getattr(self.vision, "templates", None)
        box = templates.get("close") if isinstance(templates, dict) else None
        if not box or len(box) != 6 or tuple(box[4:]) != view.size:
            return True
        close = view.single("close")
        if not close:
            return not view.find("close")  # A mailbox may use Android Back.
        x, y, right, bottom = box[:4]
        return (
            max(
                abs(close.point[0] - (x + right) / 2),
                abs(close.point[1] - (y + bottom) / 2),
            )
            <= 6
        )

    def confirm_shortcut(self, screen, shortcut):
        from .pc_hud import world_anchor

        def menu(page):
            return page.single("menu") if world_anchor(page) else None

        error = f"主城画面已变化，未按 {shortcut}"
        self.confirm_control(screen, menu, error)
        if self.last_state.key != "home":
            raise Manual(error)

    def open_page(self, key, label, scenes, *, ready=None):
        if self.pipeline_navigation is not None:
            from .pipeline.handlers_enter import open_page

            return open_page(*self.pipeline_navigation, key, label, scenes, ready=ready)
        screen = self.until(
            {"home"} | scenes, self.timing.page_seconds, "未找到任务入口"
        )
        shortcut = pc_ui.SHORTCUTS.get(key)
        if (
            shortcut and screen.scene == "home" and screen.pc and not screen.in_menu
            and getattr(self.device, "is_pc", False) is True
            and (self.task not in {"warrant", "locate"} or key == "warrant")
        ):
            action = (self.task, self.round_number, self.recovered, "shortcut", key)
            if self.sent[action]:
                raise Manual(f"已按过 {shortcut}，请核对{label}页面")
            self.confirm_shortcut(screen, shortcut)
            self.device.shortcut(shortcut)
            self.sent[action] += 1
            self.log(f"已按 {shortcut} 打开{label}")
            self.wait(self.timing.post_tap_ms / 1000)
            return self.until(
                scenes, self.timing.page_seconds, f"{label}页面未打开，请核对键位 {shortcut}",
                check=ready, transition=label,
                arrival="warrant" if key == "warrant" else "",
            )
        if screen.scene == "home" and not screen.single(key):
            if not screen.in_menu:
                if screen.find(key):
                    raise Manual(f"{label}入口不唯一，未点击")
                self.press(screen, "menu", "菜单")
            else:
                self.log(f"菜单已打开，等待识别{label}入口")
            screen = self.until(
                {"home"} | scenes,
                self.timing.page_seconds,
                f"未能确认菜单中的{label}入口",
                check=lambda v: v.scene in scenes or v.single(key),
                transition="菜单",
                arrival="menu" if key == "warrant" else "",
            )
        if screen.scene == "home":
            self.press(screen, key, label)
            screen = self.until(
                scenes,
                self.timing.page_seconds,
                label + "页面未打开",
                check=self._mailbox_ready if key == "mail" else ready,
                transition=label,
                leaving_menu=screen.in_menu and key in ("mail", "events", "warrant"),
                arrival="warrant" if key == "warrant" else "",
            )
        return screen


    def dismiss_award(self, view, name, scope, *, book=None, action_id=None):
        from .free_rewards import (
            close_button,
            confirmed_counts,
            confirmed_icon,
            record,
            unsafe_prompt,
        )

        def checked_close(page):
            close = close_button(page)
            if not close and unsafe_prompt(page):
                raise Manual("物品结果有其他选择，未关闭")
            return close

        if view.scene != "item_received":
            raise Manual("未确认物品结果和空白关闭区，不点击")
        view, fresh, close = self.confirm_control(
            view, checked_close, "物品结果已变化，未关闭", interval=.25
        )
        counts = confirmed_counts(view, fresh)
        icon = confirmed_icon(view, fresh)
        token = (self.task, self.round_number, self.recovered, scope, "dismiss", action_id)
        if self.sent[token]:
            raise Manual("已关闭过此物品结果，不重复点击")
        self.sent[token] += 1
        self.device.tap(*close.point)
        self.log(
            name
            + " · 已关闭物品结果"
            + (" · 数量 " + "、".join(map(str, counts)) if counts else "")
        )
        if book is not None:
            # Activities already hold the ledger lock. The normal event
            # handler would try to acquire it a second time.
            record(book, name, counts, scope, icon)
        else:
            self.emit(
                "free_receipt",
                name=name,
                counts=counts,
                scope=scope,
                **({"icon": icon} if icon else {}),
            )
        self.wait(self.timing.post_tap_ms / 1000)


    def _wait_closed(self, label, hint):
        def sample():
            # The menu icons typically reappear well after the first 700 ms.
            # Sample inside the existing window, respecting a longer tap delay.
            self.wait(max(0, min(0.64, 1.32 - self.timing.post_tap_ms / 1000)))
            image = self.device.screenshot()
            return image if home_visible(self.vision, image) else None

        def ready(view):
            return view.scene == "home" and (view.in_menu or view.single("menu"))

        if self.early_page(0.8, sample, ready) is None:
            self.until(
                {"home"}, self.timing.page_seconds, hint, transition="关闭" + label
            )


    def close_pc_page(self, screen):
        """Send one verified exit. The PC mailbox can ignore Escape."""
        def target(page):
            anchor = pc_ui.exit_anchor(page)
            if anchor and page.scene == "mailbox":
                close = page.single("close")
                if close and close.icon == "close" and near(close.point, (1230, 40), 14):
                    return close
            return anchor

        _, _, hit = self.confirm_control(
            screen, target, "PC 页面已变化，未执行返回", interval=.25, sliding=True
        )
        if hit.icon == "close":
            self.device.tap(*hit.point)
            self.log("已点击关闭邮箱")
        else:
            self.device.back()
            self.log("已按 Esc 返回上一级")

    def return_home(self, screen=None):
        if self.pipeline_navigation is not None:
            from .pipeline.handlers_enter import return_home

            return return_home(*self.pipeline_navigation, screen)
        screen = screen or self.until(
            entry.RETURN_PAGES,
            self.timing.page_seconds,
            "请关闭奖励提示并回到主界面",
        )
        screen = entry.unwind(self, screen)
        if screen.scene in ("coffee_menu", "coffee_peak"):
            from .coffee import exit_menu

            exit_menu(self)
        elif screen.scene == "estate":
            from .estate import leave

            leave(self, screen)
        elif screen.pc and screen.scene in (
            {"mailbox", "event_list", "signin"} | GUIDE_PAGES | set(warrant.PAGES)
        ):
            self.close_pc_page(screen)
            self._wait_closed("PC 页面", "未确认已返回 PC 主界面或菜单")
        elif screen.scene in {"mailbox", "event_list", "signin"} | GUIDE_PAGES | set(warrant.PAGES):
            from .android_navigation import close_page

            label, used_back = close_page(self, screen)
            if used_back:
                self.until(
                    {"home"},
                    self.timing.page_seconds,
                    f"无法从{label}返回主界面",
                    transition="关闭" + label,
                )
            else:
                self._wait_closed(label, f"无法从{label}返回主界面")


    def run(self, selected, *, battle=None, intent=None):
        from .pipeline import run_pipeline

        return run_pipeline(
            self,
            {
                "op": "run",
                "tasks": selected,
                "battle": battle,
                "intent": intent,
            },
        )


    def practice(self, settings, intent="lesson"):
        from .pipeline import run_pipeline

        return run_pipeline(
            self,
            {
                "op": "practice",
                "practice": settings,
                "intent": intent,
            },
        )


__all__ = [
    "EVENT_NAMES",
    "GUIDE_PAGES",
    "NAMES",
    "TASK_PAGES",
    "ActivityLocked",
    "Hit",
    "Manual",
    "Runner",
    "TaskOptions",
    "Timing",
    "paced_delay",
    "plan",
    "stable",
]
