"""Bounded, feedback-driven task runner for Android and the PC client."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from time import monotonic, sleep

from . import pc_ui, screens, warrant
from .adb import DeviceError, FocusLost
from .probes import home_visible, menu_visible, wait_for_arrival
from .states import State, identify, inactive
from .vision import EVENT_NAMES, Hit, View, Vision

NAMES = {
    "enter": "进入游戏",
    "mail": "邮件奖励",
    "sign": "活动签到",
    "warrant": "侦探行令",
    "estate": "地产收益",
    "battle": "自动战斗",
}
GUIDE_PAGES = {"guide", "tutorial", "training"}
TASK_PAGES = {
    "estate": {"estate"},
    "warrant": set(warrant.PAGES),
    "sign": {"event_list", "signin"},
    "mail": {"mailbox"},
    "battle": GUIDE_PAGES | {"battle_stage", "battle_map"},
}


@dataclass(frozen=True)
class Timing:
    """Delay between observations is independent of the time allowed for a page."""

    page_seconds: int = 12
    poll_ms: int = 650
    post_tap_ms: int = 700
    monitor_seconds: int = 3

    @classmethod
    def parse(cls, values):
        if values is None:
            return cls()
        if not isinstance(values, dict):
            raise TypeError("自动化设置格式错误。")
        limits = {
            "page_seconds": (8, 30),
            "poll_ms": (350, 1500),
            "post_tap_ms": (500, 1500),
            "monitor_seconds": (2, 10),
        }
        for field, value in values.items():
            if field not in limits or type(value) is not int:
                raise ValueError("自动化设置字段无效。")
            low, high = limits[field]
            if not low <= value <= high:
                raise ValueError(f"自动化设置超出范围：{field}")
        return cls(**values)


@dataclass(frozen=True)
class TaskOptions:
    claim_mail: bool = True
    claim_sign: bool = True
    events: tuple[str, ...] = tuple(EVENT_NAMES)
    warrant_tabs: tuple[str, ...] = tuple(warrant.TABS)
    claim_estate: bool = False
    claim_warrant: bool = False
    claim_levels: bool = False

    @classmethod
    def parse(cls, values):
        if values is None:
            return cls()
        if not isinstance(values, dict):
            raise TypeError("任务设置格式错误。")
        if values.keys() - {
            "claim_mail",
            "claim_sign",
            "claim_estate",
            "claim_warrant",
            "claim_levels",
            "events",
            "warrant_tabs",
        }:
            raise ValueError("无法识别的任务设置。")
        for key in (
            "claim_mail",
            "claim_sign",
            "claim_estate",
            "claim_warrant",
            "claim_levels",
        ):
            if not isinstance(values.get(key, True), bool):
                raise TypeError("领取设置无效。")

        def subset(key, choices):
            entries = values.get(key, list(choices))
            if (
                not isinstance(entries, list)
                or (not entries and key != "warrant_tabs")
                or any(
                    not isinstance(entry, str) or entry not in choices
                    for entry in entries
                )
                or len(set(entries)) != len(entries)
            ):
                raise ValueError("请选择有效的活动或纪事。")
            return tuple(name for name in choices if name in entries)

        if values.get("claim_warrant") and not values.get("warrant_tabs"):
            raise ValueError("领取纪事需要明确选择检查范围。")
        return cls(
            values.get("claim_mail", True),
            values.get("claim_sign", True),
            subset("events", EVENT_NAMES),
            subset("warrant_tabs", warrant.TABS),
            values.get("claim_estate", False),
            values.get("claim_warrant", False),
            values.get("claim_levels", False),
        )


class Manual(RuntimeError):
    pass


def plan(selected):
    if not selected or any(key not in NAMES for key in selected):
        raise ValueError("请选择至少一项任务。")
    return [
        "enter",
        *(k for k in ("mail", "sign", "estate", "battle", "warrant") if k in selected),
    ]


class Runner:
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
        timing: Timing = Timing(),
        options: TaskOptions = TaskOptions(),
    ):
        self.device, self.vision, self.emit = device, vision, emit
        self.serial = serial
        self.wait, self.clock = wait, clock
        self.task = ""
        self.round_number = 0
        self.stabilizer_used = False
        self.battle_tier = ""
        self.battle_name = screens.DRILL
        self.battle_total = 0
        self.repeat_stage = False
        self.same_next = False
        self.previous = ""
        self.sent = Counter()
        self.confirmed_signs = []
        self.recovered = False
        self.level_reviewed = False
        self.claim_started = False
        self.on_state = on_state
        self.auto_launch = auto_launch
        self.restart_after_update = auto_launch is True and restart_after_update is True
        self.farm_revision = farm_revision
        self.daily_stage = None
        self.single_stage = None
        self.daily_window = None
        self.timing = timing
        self.options = options
        self.timeout = max(10, min(120, int(timeout)))
        self.last_state = None

    def report(self, state):
        self.last_state = state
        if self.on_state:
            self.on_state(state)
        elif self.previous != state.key:
            self.log("识别画面 · " + state.summary)
        self.previous = state.key

    def log(self, message):
        self.emit("log", message=message)

    def observe(
        self, *, accepted_entrances=(), accept_update=False, image=None
    ) -> View:
        if image is None:
            image = self.device.screenshot()
        view = self.vision.read(image)
        state = identify(view)
        # The shop keeps rendering its order controls until the round timer ends.
        if (
            self.task == "activity"
            and self.last_state
            and self.last_state.key == "coffee_wait"
            and state.key in ("coffee_beans", "coffee_mix")
        ):
            state = self.last_state
        if (
            state.key in accepted_entrances
            and self.task == "enter"
            and state.key in ("battle_stage", "battle_map")
            and state.key == view.scene
        ):
            state = replace(state, mode="ready")
        if accept_update and self.task == "enter" and (
            state.key == "confirm_download" or
            (state.key in {"download", "verify", "unknown"} and screens.update_download(view))
        ):
            state = State("confirm_download", "核对游戏资源下载", "wait")
        if accept_update and state.key == "restart" and self.task == "enter":
            state = replace(
                state, label="更新完成 · 核对重启提示", mode="wait", hint=""
            )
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
        deadline = self.clock() + seconds
        progress = None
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
                button = screens.update_download(current)
                if not button:
                    raise Manual("无法核实游戏资源下载提示")
                self.wait(.35)
                fresh = self.observe(accept_update=True)
                if not stable(current, button, fresh, screens.update_download(fresh)):
                    raise Manual("更新提示已变化，未提交")
                if not self.sent["download"]:
                    self.device.tap(*button.point)
                    self.sent["download"] += 1
                    self.log("已确认下载游戏资源")
                if self.clock() > deadline:
                    raise Manual("游戏资源下载未开始，不重复提交")
                self.wait(1)
                continue
            if self.last_state.key == "restart":
                return current
            if startup and current.scene == "reward":
                from .warrant_rewards import receipt_button

                if receipt_button(current):
                    if "reward" in scenes:
                        return current
                    raise Manual(
                        "检测到行录奖励弹窗，请在「侦探行令 → 资源记录」核对上次结果"
                    )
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
            if (
                self.task == "enter"
                and self.last_state.mode == "wait"
                and self.last_state.progress
            ):
                value = (
                    self.last_state.key,
                    float(self.last_state.progress.rstrip("%")),
                )
                if not progress or value[0] != progress[0] or value[1] > progress[1]:
                    # As long as the client is progressing, do not time out a multi-GB update.
                    deadline = self.clock() + self.timeout
                    progress = value
            if self.clock() > deadline:
                if not transition:
                    raise Manual(hint + "。当前状态 · " + self.last_state.summary)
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

    def press(self, view: View, key: str, label: str, *, bottom=0.0, scope=""):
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
            if key not in allowed.get(view.scene, set()) or (
                key == "warrant" and not view.in_menu
            ):
                raise Manual("行令检查仅允许切换页面")

        def button(page):
            if key == "warrant_close":
                return warrant.exit_button(page)
            return page.single(key, bottom=bottom)

        target = button(view)
        if target is None:
            raise Manual(f"未找到唯一的{label}，可在识别调试中检查或校准")
        action = (
            self.task,
            self.round_number,
            self.recovered,
            scope or view.event_name or view.scene,
            key,
        )
        if self.sent[action]:
            raise Manual(f"{label}已点击过一次，等待手动核对")
        self.wait(0.22)
        fresh = self.observe()
        if (
            key == "warrant"
            and not fresh.in_menu
            or view.active_warrant != fresh.active_warrant
        ):
            raise Manual("行令页面正在变化，未点击")
        verify = button(fresh)
        if (key in {"events", "guide", "estate", "mail", "warrant"}
                and view.in_menu and fresh.in_menu and view.scene == fresh.scene == "home"
                and not stable(view, target, fresh, verify)):
            # An animating menu can expose the OCR label before the icon.
            # Wait for one stable pair in the same menu, without a second tap.
            for _ in range(3):
                self.wait(.32)
                view, target = fresh, verify
                fresh = self.observe()
                verify = button(fresh)
                if not fresh.in_menu or fresh.scene != "home" or screens.overlay(fresh):
                    raise Manual("已离开菜单，未点击" + label)
                if target and stable(view, target, fresh, verify):
                    break
        if not target or self.last_state.mode != "ready" or not stable(view, target, fresh, verify):
            raise Manual(f"{label}位置或页面已变化，未点击")
        if key == "sign_take" and (
            fresh.sign_status != "available" or view.event_name != fresh.event_name
        ):
            raise Manual("签到状态已变化，未点击")
        if key == "mail_all" and fresh.find("mail_empty"):
            raise Manual("邮件领取状态已变化，未点击")
        x, y = verify.point
        if not (0 <= x < fresh.size[0] and 0 <= y < fresh.size[1]):
            raise Manual("识别结果超出画面范围")
        if key in {"mail_all", "sign_take"}:
            self.claim_started = True
        pc = getattr(self.device, "is_pc", False) is True
        if pc and key == "menu":
            from .pc_hud import world_anchor

            if not world_anchor(view) or not world_anchor(fresh):
                raise Manual("未核实 PC 主城操作提示，未按 Esc")
            self.device.back()
            self.log("已按 Esc 打开 PC 菜单")
        else:
            self.device.tap(x, y)
            self.log("已点击" + label)
        self.sent[action] += 1
        self.wait(self.timing.post_tap_ms / 1000)
        return fresh

    def _restart_updated_game(self, view):
        button = screens.update_restart(view)
        if not button:
            raise Manual("重启提示与已知的更新完成页面不符，未点击确认")
        self.wait(0.35)
        fresh = self.observe(accept_update=True)
        confirm = screens.update_restart(fresh)
        if self.last_state.key != "restart" or not stable(view, button, fresh, confirm):
            raise Manual("重启提示已变化，未点击确认")
        self.device.tap(*confirm.point)
        self.log("已确认游戏更新完成，等待客户端重启")
        self.report(State("restarting", "更新完成 · 等待游戏重启", "wait"))
        deadline = self.clock() + self.timeout
        away = None
        launched = False
        while self.clock() < deadline:
            self.wait(0.6)
            try:
                image = self.device.screenshot()
            except FocusLost:
                if away is None:
                    away = self.clock()
                    self.report(
                        State("update_exit", "游戏已退出 · 等待自动重启", "wait")
                    )
                elif (
                    not launched
                    and self.clock() - away >= 3
                    and self.device.at_launcher()
                ):
                    self.report(State("launch", "更新后重新启动安卓国服", "wait"))
                    self.log("已返回模拟器桌面，正在重新打开游戏")
                    self.device.launch()
                    launched = True
                continue
            away = None
            state = identify(self.vision.read(image))
            if state.key == "restart":
                continue
            self.report(state)
            if state.mode == "manual":
                raise Manual(state.label + "，请在模拟器中手动处理")
            if state.key not in {"black", "portrait", "unknown"}:
                return
        raise Manual("更新后未确认游戏重新启动，不重复点击或拉起游戏")

    def enter(self, next_task, *, recovering=False, before_warrant=False):
        if not self.device.foreground():
            if getattr(self.device, "is_pc", False) is True:
                raise FocusLost("PC 游戏不在前台，请切回游戏后再运行")
            if not recovering:
                self.report(inactive(self.device))
            if not self.auto_launch:
                raise Manual("未开启自动启动，请手动进入游戏")
            if recovering and not self.device.at_launcher():
                raise Manual("已离开安卓桌面，取消自动恢复")
            self.report(State("launch", "启动安卓国服", "wait"))
            self.log("正在启动安卓国服")
            self.device.launch()
            for _ in range(25):
                if self.device.foreground():
                    break
                self.wait(0.6)
            else:
                raise Manual("游戏未切换到前台，请检查启动状态")
        valid = (
            {"home", "mailbox", "event_list", "signin", "estate", "coffee_menu"}
            | GUIDE_PAGES
            | set(warrant.PAGES)
        )
        if next_task == "battle":
            valid |= TASK_PAGES["battle"]
        elif next_task in ("mail", "sign", "estate", "warrant"):
            # A daily may start where the last run left the difficulty selector.
            # Do not accept combat, a claim dialog, or a world map as a daily.
            valid.add("battle_stage")
            if next_task in ("mail", "sign"):
                valid.add("item_received")
        if self.options.claim_levels and (next_task == "warrant" or before_warrant):
            valid.update(("reward", "item_detail", "item_received"))
        for attempt in range(2):
            screen = self.until(
                valid | {"title"}, self.timeout, "等待进入游戏超时", startup=True
            )
            if self.last_state.key != "restart" and screen.scene == "title":
                self.press(
                    screen, "start", "进入游戏", scope="更新后标题" if attempt else ""
                )
                screen = self.until(
                    valid, self.timeout, "进入游戏后未确认主界面", startup=True
                )
            if self.last_state.key != "restart":
                break
            if attempt:
                raise Manual("更新后再次出现重启提示，已停止以避免循环")
            self._restart_updated_game(screen)
        if screen.scene == "item_received" and self.options.claim_levels and (
            next_task == "warrant" or before_warrant
        ):
            from . import warrant_rewards

            previous = self.task
            try:
                self.task = "warrant"
                if warrant_rewards.resume(self):
                    self.level_reviewed = True
                    screen = self.until(
                        {"warrant_book"}, self.timing.page_seconds, "未确认返回行录"
                    )
            finally:
                self.task = previous
        if screen.scene == "item_received":
            self.dismiss_award(screen, "已有物品结果", "previous")
            screen = self.until(
                valid - {"item_received"},
                self.timing.page_seconds,
                "关闭物品结果后未确认页面",
            )
        if screen.scene in ("reward", "item_detail"):
            from . import warrant_rewards

            if screen.scene == "reward" and not warrant_rewards.receipt_button(screen):
                raise Manual("当前弹窗不是可核对的行录回执，未点击")
            if not before_warrant:
                return "done", "已确认物品画面，准备核对上次行录记录"
            # A previous run can have stopped on the final receipt. Verify it
            # before the first daily, without moving a new claim ahead of XP.
            previous = self.task
            try:
                self.task = "warrant"
                if not warrant_rewards.resume(self):
                    raise Manual("当前物品画面没有对应的行录提交记录，未操作")
                self.level_reviewed = True
            finally:
                self.task = previous
            self.log("已核对上次行录奖励，继续本次队列")
            screen = self.until(
                {"warrant_book"}, self.timing.page_seconds, "核对后未确认行录"
            )
        if screen.scene == "battle_stage" and next_task != "battle":
            from .combat_nav import close_difficulty

            stage, tier = screens.stage_name(screen), screens.tier(screen)
            if not stage or not tier or not screens.entrance(screen, tier, stage):
                raise Manual("未核实当前副本难度页，请手动返回主界面")
            self.log(f"日常任务从「{stage}·{tier}」开始，核对后关闭难度页")
            screen = close_difficulty(self, stage, tier)
        if (
            next_task
            and screen.scene != "home"
            and screen.scene not in TASK_PAGES[next_task]
        ):
            self.return_home(screen)
        return "done", "已完成更新重启并确认游戏画面" if attempt else "已确认游戏画面"

    def _mailbox_ready(self, view):
        # A sliding panel can already identify as mail before the buttons
        # reach their final positions. Only check a calibrated close icon.
        if not (view.find("mail_empty") or view.single("mail_all", bottom=0.42)):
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

    def open_page(self, key, label, scenes, *, ready=None):
        screen = self.until(
            {"home"} | scenes, self.timing.page_seconds, "未找到任务入口"
        )
        shortcut = pc_ui.SHORTCUTS.get(key)
        if (
            shortcut and screen.scene == "home" and screen.pc and not screen.in_menu
            and getattr(self.device, "is_pc", False) is True
            and (self.task not in {"warrant", "locate"} or key == "warrant")
        ):
            from .pc_hud import world_anchor

            action = (self.task, self.round_number, self.recovered, "shortcut", key)
            if self.sent[action]:
                raise Manual(f"已按过 {shortcut}，请核对{label}页面")
            self.wait(0.22)
            fresh = self.observe()
            if (
                self.last_state.key != "home"
                or not screen.single("menu")
                or not world_anchor(screen) or not world_anchor(fresh)
                or not stable(screen, screen.single("menu"), fresh, fresh.single("menu"))
            ):
                raise Manual(f"主城画面已变化，未按 {shortcut}")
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
                if not screen.single("menu"):
                    raise Manual("未确认主界面菜单图标，请在识别调试中检查菜单模板")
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

    def dismiss_award(self, view, name, scope):
        from .free_rewards import close_button, confirmed_counts, confirmed_icon

        if not close_button(view):
            raise Manual("未确认物品结果和空白关闭区，不点击")
        self.wait(0.25)
        fresh = self.observe()
        if self.last_state.mode != "ready" or not stable(
            view, close_button(view), fresh, close_button(fresh)
        ):
            raise Manual("物品结果已变化，未关闭")
        counts = confirmed_counts(view, fresh)
        icon = confirmed_icon(view, fresh)
        token = (self.task, self.round_number, self.recovered, scope, "dismiss")
        if self.sent[token]:
            raise Manual("已关闭过此物品结果，不重复点击")
        self.sent[token] += 1
        self.device.tap(*close_button(fresh).point)
        self.log(
            name
            + " · 已关闭物品结果"
            + (" · 数量 " + "、".join(map(str, counts)) if counts else "")
        )
        self.emit(
            "free_receipt",
            name=name,
            counts=counts,
            scope=scope,
            **({"icon": icon} if icon else {}),
        )
        self.wait(self.timing.post_tap_ms / 1000)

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
                and result.sign_status == "done"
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

    def sign(self):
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
                self.wait(self.timing.poll_ms / 1000)
                page = self.until(
                    {"signin", "event_list"}, self.timing.page_seconds, "未确认活动列表"
                )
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
        summary = "、".join(EVENT_NAMES[k] for k in checked)
        if available:
            return "available", "仅检查 · " + "、".join(available) + "可签，未领取"
        if not claimed:
            return "empty", summary + (
                "今日均已领取" if len(checked) > 1 else "今日已领取"
            )
        return "done", f"已检查{summary}，领取 {claimed} 项"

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

    def return_home(self, screen=None):
        screen = screen or self.until(
            {"home", "mailbox", "event_list", "signin", "estate"} | GUIDE_PAGES
            | set(warrant.PAGES),
            self.timing.page_seconds,
            "请关闭奖励提示并回到主界面",
        )
        if screen.scene == "coffee_menu":
            from .coffee import exit_menu

            exit_menu(self)
        elif screen.scene == "estate":
            from .estate import leave

            leave(self, screen)
        elif screen.pc and screen.scene in (
            {"mailbox", "event_list", "signin"} | GUIDE_PAGES | set(warrant.PAGES)
        ):
            # A direct shortcut can expose the title before its animation
            # settles. Require a stable pair on the same page before Esc.
            for _ in range(3):
                anchor = pc_ui.exit_anchor(screen)
                self.wait(0.25)
                fresh = self.observe()
                if (
                    self.last_state.mode != "ready" or fresh.scene != screen.scene
                    or fresh.event_name != screen.event_name or screens.overlay(fresh)
                ):
                    raise Manual("PC 页面已变化，未按 Esc")
                if anchor and stable(screen, anchor, fresh, pc_ui.exit_anchor(fresh)):
                    break
                screen = fresh
            else:
                raise Manual("PC 页面未稳定，未按 Esc")
            self.device.back()
            self.log("已按 Esc 返回上一级")
            self._wait_closed("PC 页面", "未确认已返回 PC 主界面或菜单")
        elif screen.scene in warrant.PAGES:
            if not warrant.exit_button(screen):
                raise Manual("未确认侦探行令关闭图标")
            self.press(screen, "warrant_close", "关闭侦探行令")
            self._wait_closed("行令", "请关闭行令返回主界面")
        elif screen.scene in {"mailbox", "event_list", "signin"} | GUIDE_PAGES:
            if screen.scene == "training":
                close = screen.single("close")
                if not close or not warrant.inside(close, (1185, 42)):
                    raise Manual("未确认历练页关闭按钮，停止切换任务")
            label = (
                "待办事项"
                if screen.scene in GUIDE_PAGES
                else "邮箱"
                if screen.scene == "mailbox"
                else "城中大事"
            )
            if screen.single("close"):
                self.press(screen, "close", "关闭" + label)
                self._wait_closed(label, f"无法从{label}返回主界面")
            else:
                if (
                    screen.scene != "mailbox"
                    or self.observe().scene != "mailbox"
                    or self.last_state.mode != "ready"
                ):
                    raise Manual("页面已变化，未发送返回键")
                self.device.back()
                self.wait(0.8)
                self.until(
                    {"home"},
                    self.timing.page_seconds,
                    f"无法从{label}返回主界面",
                    transition="关闭" + label,
                )

    def _daily(self, task):
        if task == "mail":
            return self.mail()
        if task == "sign":
            return self.sign()
        if task == "warrant":
            if getattr(self, "roam", False):
                from .roam import collect
                self.task = "roam"
                try:
                    self.return_home()
                    note = collect(self)
                    self.return_home()
                finally:
                    self.task = "warrant"
                status, summary = warrant.run_warrant(self)
                return status, note + " · " + summary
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
            raise Manual(state.label + "，请核对领取结果，不会重复点击")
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
        if (
            self.claim_started
            or not self.last_state
            or self.last_state.mode != "ready"
            or self.task not in ("mail", "sign", "estate")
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
                return view.single("menu")
            if view.scene not in TASK_PAGES[self.task]:
                return None
            if view.scene == "estate":
                if not screens.income(view):
                    return None
                return screens.at(view, "城市地产", 161, 43)
            close = view.single("close")
            if close and warrant.inside(close, (1185, 42)):
                return close
            return None

        try:
            first = self.observe()
            hit = anchor(first)
            if not hit or self.last_state.mode != "ready":
                return False
            self.wait(0.4)
            fresh = self.observe()
            if (
                self.last_state.mode != "ready"
                or not stable(first, hit, fresh, anchor(fresh))
                or bool(first.in_menu) != bool(fresh.in_menu)
            ):
                return False
            if fresh.scene != "home":
                self.return_home(fresh)
            return True
        except (Manual, DeviceError) as exc:
            self.log(f"未能安全返回，已停止 · {exc}")
            return False

    def run(self, selected, *, battle=None, intent=None):
        queue = plan(selected)
        self.level_reviewed = False
        if self.single_stage is not None or intent == "stage_single":
            from .combat import run_battles
            from .daily import validate_single

            validate_single(self, queue, battle, intent)
        elif self.daily_stage is not None or intent == "daily_single":
            from . import daily

            daily.validate(self, queue, battle, intent)
        elif "battle" in queue:
            from .combat import run_battles, validate

            validate(battle, intent)
        result = "done"
        in_warrant = False
        # A dedicated daily drill checks real progress again before a fight.
        # Restart only in the non-combat phases, never a fight or a submission.
        can_recover = (
            getattr(self.device, "is_pc", False) is not True
            and self.auto_launch is True
            and ("battle" not in queue or bool(self.daily_stage))
        )
        for index, task in enumerate(queue):
            self.task = task
            self.claim_started = False
            checking_daily = False
            self.emit(
                "task", task=task, status="running", message="正在执行" + NAMES[task]
            )
            try:
                if task == "enter":
                    next_task = queue[1] if len(queue) > 1 else None
                    if self.daily_stage and next_task == "battle":
                        next_task = "warrant"
                    try:
                        status, message = self.enter(
                            next_task, before_warrant="warrant" in queue[2:]
                        )
                    except FocusLost:
                        if not can_recover or self.recovered or self.last_state is None:
                            raise
                        status, message = self._resume_daily("enter", next_task)
                elif task == "battle":
                    if self.daily_stage:
                        try:
                            if index > 1:
                                self.return_home()
                            status, message = daily.run(self, battle)
                        except FocusLost:
                            # The Chronicle preflight is read-only. Once a
                            # target is authorised or entry begins, never
                            # replay the battle, even if no receipt arrived.
                            if (
                                not can_recover
                                or self.recovered
                                or self.daily_window is not None
                                or self.round_number
                                or self.claim_started
                            ):
                                raise
                            self._resume_daily("enter", "warrant")
                            self.task = "battle"
                            self.log("已恢复游戏，重新核对当日纪事")
                            status, message = daily.run(self, battle)
                        in_warrant = self.last_state.key == "warrant_log"
                    else:
                        if index > 1:
                            self.return_home()
                        status, message = run_battles(self, battle)
                    if status == "failed":
                        result = "failed"
                    if status == "manual" or (
                        self.single_stage and status in {"limited", "quota"}
                    ):
                        result = "manual"
                    if index + 1 < len(queue) and self.last_state.key == "battle_stage":
                        from .combat_nav import close_difficulty

                        close_difficulty(self)
                else:
                    try:
                        if index > 1 and not (task == "warrant" and in_warrant):
                            self.return_home()
                        checking_daily = True
                        status, message = self._daily(task)
                        if status == "manual" and result == "done":
                            result = "manual"
                    except FocusLost:
                        if not can_recover or self.recovered:
                            raise
                        status, message = self._resume_daily(task)
                        if status == "manual" and result == "done":
                            result = "manual"
            except FocusLost:
                state = inactive(self.device)
                self.report(state)
                self.emit(
                    "task",
                    task=task,
                    status="manual",
                    message=state.label + "，已停止操作",
                )
                return "manual"
            except (Manual, DeviceError) as exc:
                status = "manual" if isinstance(exc, Manual) else "failed"
                self.emit("task", task=task, status=status, message=str(exc))
                if (
                    checking_daily
                    and isinstance(exc, Manual)
                    and index + 1 < len(queue)
                    and self._daily_handoff()
                ):
                    result = "manual"
                    self.log(
                        f"{NAMES[task]}仍需处理 · 已确认安全返回，继续{NAMES[queue[index + 1]]}"
                    )
                    continue
                return status
            self.emit("task", task=task, status=status, message=message)
        return result

    def practice(self, settings, intent="lesson"):
        from .combat import operate
        from .practice import run_practice

        self.task = "practice"
        self.emit("task", task=self.task, status="running", message="正在核对战斗画面")
        try:
            if intent == "lesson" and settings.mode == "lesson":
                status, message = run_practice(self, settings)
            elif intent in ("locate", "refill"):
                status, message = operate(self, settings, intent)
            else:
                raise Manual("自动战斗请从任务队列启动")
        except (DeviceError, Manual) as exc:
            status, message = "manual", str(exc)
        self.emit("task", task=self.task, status=status, message=message)
        return status


def stable(old: View, a: Hit, new: View, b: Hit | None):
    return (
        old.scene == new.scene
        and old.event_name == new.event_name
        and old.size == new.size
        and b is not None
        and (a.text, a.icon) == (b.text, b.icon)
        and max(abs(x - y) for x, y in zip(a.point, b.point)) <= 12
    )
