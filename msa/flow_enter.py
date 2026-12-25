"""Runner mixin for the `enter` startup/restart task."""

from __future__ import annotations

from . import entry, pc_ui, screens
from .adb import FocusLost
from .flow_types import TASK_PAGES, Manual, stable
from .states import State, identify, inactive


class EnterTasks:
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
        valid = entry.entrances(
            next_task, self.options.claim_levels, before_warrant,
            pc=getattr(self.device, "is_pc", False) is True,
        )
        monthly_card_claimed = False
        monthly_card_taps = 0
        monthly_scenes = {"monthly_card", "monthly_card_reward"}
        for attempt in range(2):
            screen = self.until(
                valid | {"title"} | monthly_scenes,
                self.timeout,
                "等待进入游戏超时",
                startup=True,
            )
            if screen.scene == "title" and pc_ui.is_title_logo(screen):
                self.press(screen, "start", "显示 PC 开始提示", scope="PC 标题标志")
                screen = self.until(
                    valid | {"title"} | monthly_scenes, self.timeout,
                    "等待 PC 开始提示超时", startup=True,
                    check=lambda v: v.scene != "title" or not pc_ui.is_title_logo(v),
                )
            if self.last_state.key != "restart" and screen.scene == "title":
                self.press(
                    screen, "start", "进入游戏", scope="更新后标题" if attempt else ""
                )
                screen = self.until(
                    valid | monthly_scenes,
                    self.timeout,
                    "进入游戏后未确认主界面",
                    startup=True,
                )
            while self.last_state.key != "restart" and screen.scene in monthly_scenes:
                if monthly_card_taps >= 4:
                    raise Manual("月卡奖励界面未能关闭，请在游戏中手动处理")
                if screen.scene == "monthly_card":
                    button = screens.monthly_card_claim(screen)
                    if not button:
                        raise Manual("无法核实月卡领取按钮")
                    self.wait(0.35)
                    fresh = self.observe()
                    if fresh.scene == "monthly_card":
                        confirm = screens.monthly_card_claim(fresh)
                        if not stable(screen, button, fresh, confirm):
                            raise Manual("月卡画面已变化，未点击领取")
                        days = screens.monthly_card_days(fresh)
                        self.device.tap(*confirm.point)
                        self.sent["monthly_card_claim"] += 1
                        monthly_card_taps += 1
                        monthly_card_claimed = True
                        self.log(f"检测到月卡每日奖励（剩余 {days} 天），已点击领取")
                        self.wait(self.timing.post_tap_ms / 1000)
                else:
                    button = screens.monthly_card_close(screen)
                    if not button:
                        raise Manual("无法核实月卡关闭区域")
                    self.wait(0.35)
                    fresh = self.observe()
                    if fresh.scene == "monthly_card_reward":
                        confirm = screens.monthly_card_close(fresh)
                        if not stable(screen, button, fresh, confirm):
                            raise Manual("月卡奖励画面已变化，未点击关闭")
                        days = screens.monthly_card_days(fresh)
                        qty = screens.monthly_card_amount(fresh)
                        self.device.tap(*confirm.point)
                        self.sent["monthly_card_close"] += 1
                        monthly_card_taps += 1
                        monthly_card_claimed = True
                        extra = f" · 数量 {qty}" if qty else ""
                        self.log(f"已关闭月卡奖励弹窗（剩余 {days} 天{extra}）")
                        self.wait(self.timing.post_tap_ms / 1000)
                screen = self.until(
                    valid | monthly_scenes,
                    self.timeout,
                    "领取月卡后未确认主界面",
                    startup=True,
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
        message = "已完成更新重启并确认游戏画面" if attempt else "已确认游戏画面"
        if monthly_card_claimed:
            message += "（已领取月卡奖励）"
        return "done", message
