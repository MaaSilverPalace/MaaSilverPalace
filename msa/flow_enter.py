"""Runner mixin for the `enter` startup/restart task."""

from __future__ import annotations

from dataclasses import dataclass, field

from . import entry, pc_ui, screens
from .adb import FocusLost
from .flow_types import TASK_PAGES, Manual, stable
from .states import State, identify, inactive
from .ui_stability import stable_pair


@dataclass
class LaunchBudget:
    """A real increase in a loading phase can extend a single cold-start deadline."""

    deadline: float
    progress: dict[str, float] = field(default_factory=dict)

    def advancing(self, state):
        if state.mode == "wait" and state.progress and state.progress.endswith("%"):
            percent = float(state.progress.rstrip("%"))
            if self.progress.get(state.key, 0) < percent <= 100:
                return percent

    def observe(self, state, now, timeout):
        if percent := self.advancing(state):
            self.progress[state.key] = percent
            self.deadline = now + timeout


class EnterTasks:
    def confirm_update(self, view, *, restart=False):
        """Update dialogs include a confirmation word, so use their own controls."""
        key = "restart" if restart else "confirm_download"
        token = "restart" if restart else "download"
        control = screens.update_restart if restart else screens.update_download
        if self.sent[token]:
            return
        if not control(view):
            raise Manual("重启提示与已知的更新完成页面不符，未点击确认" if restart
                         else "无法核实游戏资源下载提示")

        def sample(index):
            frame = self.observe(accept_update=True) if index else view
            if frame.pc != view.pc or frame.size != view.size:
                raise Manual("更新窗口已变化，未提交")
            if frame.dark or frame.transition or self.last_state.key == "unknown":
                return None
            if self.last_state.key != key:
                raise Manual("更新提示已变化，未提交")
            button = control(frame)
            return (frame, button) if button else None

        pair = stable_pair(self.wait, sample, lambda a, b: stable(*a, *b), interval=.35)
        if not pair:
            raise Manual("未连续确认更新提示，未提交")
        self.wait(0)
        self.sent[token] += 1
        self.device.tap(*pair[1][1].point)
        if not restart:
            self.log("已确认下载游戏资源")
            return
        self.log("已确认游戏更新完成，等待客户端重启")
        self.report(State("restarting", "更新完成 · 等待游戏重启", "wait"))

    def wait_for_restart(self, deadline):
        """Wait for automatic restart or one authorized launch from Android HOME."""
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
                raise Manual(state.label + "，请在游戏中手动处理")
            if state.key not in {"black", "portrait", "unknown"}:
                return
        raise Manual("更新后未确认游戏重新启动，不重复点击或拉起游戏")


    def prepare_entry(self, *, recovering=False):
        """Share one launch budget across foreground detection and initial loading."""
        deadline = self.clock() + self.timeout
        pc = getattr(self.device, "is_pc", False) is True
        if pc:
            # ScreenDevice forwards attribute reads, not writes. Consume the
            # underlying launch deadline so a later recovery can set a new one.
            from .viewport import ScreenDevice

            client = self.device.raw if isinstance(self.device, ScreenDevice) else self.device
            cold_deadline = getattr(client, "startup_deadline", None)
            if isinstance(cold_deadline, (int, float)):
                deadline = min(deadline, cold_deadline)
                client.startup_deadline = None
        if self.device.foreground():
            if self.clock() >= deadline:
                raise Manual("启动游戏超时，请检查当前窗口")
            return LaunchBudget(deadline)
        if pc:
            raise FocusLost("PC 游戏不在前台，请切回游戏后再运行")
        if not recovering:
            self.report(inactive(self.device))
        if not self.auto_launch:
            raise Manual("未开启自动启动，请手动进入游戏")
        if recovering and not self.device.at_launcher():
            raise Manual("已离开安卓桌面，取消自动恢复")
        self.report(State("launch", "启动安卓国服", "wait"))
        self.log(f"正在启动安卓国服，等待游戏进入前台，限时 {self.timeout} 秒")
        deadline = self.clock() + self.timeout
        self.device.launch()
        while self.clock() < deadline:
            if self.device.foreground() and self.clock() < deadline:
                self.log("游戏已进入前台，等待游戏画面")
                return LaunchBudget(deadline)
            self.wait(max(0, min(.6, deadline - self.clock())))
        raise Manual("游戏未切换到前台，请检查启动状态")

    def monthly_action(self, scene):
        """A lingering claim or receipt is a wait state, never a second input."""
        if self.sent["monthly_card_close"]:
            return None
        if scene == "monthly_card" and not self.sent["monthly_card_claim"]:
            return "monthly_card_claim"
        if scene == "monthly_card_reward":
            return "monthly_card_close"

    def handle_monthly(self, view):
        action = self.monthly_action(view.scene)
        if not action:
            return
        claim = action == "monthly_card_claim"
        days = screens.monthly_card_days(view)
        control = screens.monthly_card_claim if claim else screens.monthly_card_close
        amount = ""

        def button(frame):
            nonlocal amount
            observed = screens.monthly_card_days(frame)
            if observed is not None and observed != days:
                raise Manual("月卡剩余天数已变化，未点击")
            if not claim and (qty := screens.monthly_card_amount(frame)):
                if amount and amount != qty:
                    raise Manual("月卡奖励数量已变化，未点击")
                amount = qty
            return control(frame)

        previous, fresh, target = self.confirm_control(
            view, button, "未能连续确认月卡画面，未点击", interval=.35,
            blocked=lambda f: screens.overlay(f) or screens.free_claim_blocked(f),
        )
        self.wait(0)
        self.sent[action] += 1
        # Record the intent before dispatch. Only a stable receipt proves a claim.
        self.claim_started = claim
        self.device.tap(*target.point)
        if claim:
            self.log(f"检测到月卡每日奖励（剩余 {days} 天），已点击领取")
        else:
            qty = screens.monthly_card_amount(fresh)
            extra = f" · 数量 {qty}" if qty and qty == screens.monthly_card_amount(previous) else ""
            self.log(f"已关闭月卡奖励弹窗（剩余 {days} 天{extra}）")
        self.wait(self.timing.post_tap_ms / 1000)

    def settle_monthly(self, screen):
        """Do not infer a reward from the disappearance of a free login popup."""
        if not self.sent["monthly_card_claim"] or self.sent["monthly_card_close"]:
            return screen

        def home(index):
            frame = self.observe() if index else screen
            if frame.dark or frame.transition or frame.scene == "unknown":
                return None
            if (frame.scene != "home" or screen.pc != frame.pc or screens.overlay(frame)
                    or self.last_state.mode != "ready"):
                raise Manual("月卡已点击领取，未看到奖励回执，请核对游戏画面")
            return frame

        pair = stable_pair(self.wait, home, lambda a, b: bool(a.in_menu) == bool(b.in_menu))
        if not pair:
            raise Manual("月卡已点击领取，未确认主界面，不重复提交")
        self.monthly_unconfirmed = True
        self.claim_started = False
        self.log("月卡已点击领取，未看到奖励回执，继续其他任务")
        return pair[1]

    def entry_message(self, attempt):
        message = "已完成更新重启并确认游戏画面" if attempt else "已确认游戏画面"
        if self.sent["monthly_card_close"]:
            message += "（已领取月卡奖励）"
        elif self.sent["monthly_card_claim"]:
            message += "（月卡已点击领取，未看到奖励回执）"
        return message

    def enter(self, next_task, *, recovering=False, before_warrant=False):
        budget = self.prepare_entry(recovering=recovering)
        valid = entry.entrances(
            next_task, self.options.claim_levels, before_warrant,
            pc=getattr(self.device, "is_pc", False) is True,
        )
        monthly_scenes = {"monthly_card", "monthly_card_reward"}

        def ready(frame):
            if frame.scene in monthly_scenes:
                return bool(self.monthly_action(frame.scene))
            return not (logo_opened and frame.scene == "title" and pc_ui.is_title_logo(frame))

        for attempt in range(2):
            accept_title = True
            logo_opened = False
            hint = "等待进入游戏超时"
            while True:
                scenes = valid | monthly_scenes | ({"title"} if accept_title else set())
                screen = self.until(
                    scenes, self.timeout, hint, startup=budget, check=ready,
                )
                if self.last_state.key == "restart" or screen.scene in valid:
                    break
                if screen.scene == "title":
                    if pc_ui.is_title_logo(screen):
                        scope = "更新后 PC 标题标志" if attempt else "PC 标题标志"
                        self.press(screen, "start", "显示 PC 开始提示", scope=scope)
                        logo_opened = True
                    else:
                        self.press(screen, "start", "进入游戏", scope="更新后标题" if attempt else "")
                        accept_title = False
                    hint = "进入游戏后未确认主界面"
                else:
                    self.handle_monthly(screen)
                    accept_title = False
                    hint = "月卡操作后未确认结果，不重复点击"
            if self.last_state.key != "restart":
                break
            if attempt:
                raise Manual("更新后再次出现重启提示，已停止以避免循环")
            self.confirm_update(screen, restart=True)
            self.wait_for_restart(self.clock() + self.timeout)
            budget = LaunchBudget(self.clock() + self.timeout)
        screen = self.settle_monthly(screen)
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
        if next_task:
            screen = entry.unwind(self, screen, TASK_PAGES[next_task])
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
        return "done", self.entry_message(attempt)
