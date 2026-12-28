"""Privacy-preserving screen state names, progress and observation records."""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import asdict, dataclass, replace
from datetime import datetime

from . import mission, pc_events, screens, warrant
from .adb import DeviceError
from .dungeons import GROUPS, catalogue
from .growth import growth_view
from .vision import ASSETS, SCENES, USER, View

RULES = json.loads((ASSETS / "states.json").read_text(encoding="utf-8"))
LOG_PATH = USER / "observations.jsonl"
LESSONS = json.loads((ASSETS / "combat_lessons.json").read_text(encoding="utf-8"))
MANUAL_HINTS = {
    "relogin": "请在模拟器内处理登录提示",
    "network": "请检查网络连接和游戏提示",
    "maintenance": "请在维护结束后重试",
    "update_failed": "请在游戏内检查更新提示",
    "makeup": "不会自动补签",
    "purchase": "不会自动购买",
    "delete": "不会自动删除",
}


@dataclass(frozen=True)
class State:
    key: str
    label: str
    mode: str = "ready"
    progress: str = ""
    amount: str = ""
    speed: str = ""
    hint: str = ""

    @property
    def summary(self):
        return " · ".join(
            filter(None, (self.label, self.progress, self.amount, self.speed))
        )


def inactive(device) -> State:
    try:
        reason = device.exit_reason()
    except DeviceError:
        reason = None
    if reason in (4, 5):
        return State("crash", "游戏异常退出 · 客户端崩溃", "manual")
    if reason == 6:
        return State("crash", "游戏异常退出 · 无响应", "manual")
    if reason == 3:
        return State("crash", "游戏异常退出 · 内存不足", "manual")
    if reason == 1:
        return State("exit", "游戏已退出", "manual")
    return State("away", "游戏不在前台", "manual")


def identify(view: View) -> State:
    lines = [h.text for h in view.hits if not h.icon and h.score >= 0.52]
    if getattr(view, "pc", False) and ("历练完成" in lines or view.single("trial_complete")):
        from .pc_hud import completed_trial

        if completed_trial(view):
            if screens.world_reward_label(view):
                return State("weekly_arrived", "已到达周奖励点", "wait", hint="尚未领取")
            return State("weekly_complete", "历练完成，等待定位奖励点", "wait")
    if "历练成功" in lines and screens.victory(view):
        return State(
            "battle_success",
            "历练成功 · " + ("双倍奖励" if "双倍" in lines else "结算"),
            "manual",
        )
    if "历练成功" in lines and getattr(view, "pc", False):
        from .pc_weekly import result_exit

        if result_exit(view):
            return State("battle_success", "历练成功 · 周奖励结算", "manual")
    if "领取奖励" in lines and not view.guard:
        if screens.weekly_offer(view):
            return State(
                "weekly_claim",
                "重案回顾 · 确认领取周奖励",
                "manual",
                amount="精力 60 · 周奖励 1 次",
            )
        if screens.reward_prompt(view):
            return State(
                "battle_claim",
                "历练领奖确认",
                "manual",
                amount=f"精力 {screens.energy(view)} · 单倍 30 · 双倍 60",
            )
    if (not view.guard and ("领取奖励" in lines or any(
            h.icon == "field_action" and h.text == "领取奖励" for h in view.hits))
            and screens.reward_button(view)):
        return State(
            "battle_arrived", "已到达历练奖励点", "manual", hint="尚未领取"
        )
    if "稳定剂" in lines and (exchange := screens.stabilizer_exchange(view)):
        return State(
            "energy_exchange", "精力补充 · 兑换确认", "manual",
            amount=f"精力 {exchange[1]} · 稳定剂 1/{exchange[0]} · 补充 60",
            hint="仅在同一笔已授权的补充流程中确认",
        )
    if "选择精力补充方式" in lines and view.scene == "energy_refill":
        have = screens.energy(view)
        return State(
            "energy_refill",
            "精力补充 · 选择方式",
            "manual",
            amount=" · ".join(
                filter(
                    None, ("精力 " + have if have else "", screens.refill_detail(view))
                )
            ),
            hint="未确认，不消耗稳定剂或晶体",
        )
    for key, label, pattern, mode in RULES:
        if any(re.search(pattern, line) for line in lines):
            if key == "restart" and screens.update_restart(view):
                return State(
                    key,
                    "游戏更新完成 · 等待重启",
                    "manual",
                    hint="可在「进入游戏」设置中开启更新后自动重启",
                )
            if mode == "manual":
                return State(key, label, mode, hint=MANUAL_HINTS.get(key, ""))
            text = " ".join(lines)
            percent = re.search(r"(?<![\d.])(\d{1,3}(?:\.\d+)?)\s*[%％]", text)
            progress = percent[1] + "%" if percent and float(percent[1]) <= 100 else ""
            amount = re.search(
                r"\d{1,5}(?:\.\d+)?[GMK]B/\d{1,5}(?:\.\d+)?[GMK]B", text, re.IGNORECASE
            )
            speed = re.search(r"\d{1,5}(?:\.\d+)?[GMK]B/s", text, re.IGNORECASE)
            return State(
                key,
                label,
                mode,
                progress,
                amount[0] if amount else "",
                speed[0] if speed else "",
            )
    if any(t in ("登入", "登录", "登人", "立即登录") for t in lines) and not view.find(
        "start"
    ):
        return State("login_pending", "等待登录", "wait")
    key = view.scene
    if key == "unknown" and screens.assistance_button(view):
        if screens.assistance_blocked(view):
            return State("estate_report", "协助报告有弹窗或消耗提示", "manual")
        return State("estate_report", "城市地产 · 协助报告")
    if key == "estate":
        info = screens.income(view)
        if not info:
            return State(key, SCENES[key] + " · 正在核对收益", "wait")
        return State(
            key,
            SCENES[key] + (" · 当前可领取" if info.ready else " · 收益冷却"),
            progress=info.wait,
            amount=info.summary,
        )
    if key == "battle_stage":
        have = screens.energy(view)
        price = screens.stage_price(view)
        return State(
            key,
            screens.stage_name(view) + " · " + screens.tier(view),
            "manual",
            amount=" · ".join(
                filter(
                    None,
                    (
                        "精力 " + have if have else "",
                        "标价 " + price.text[3:] if price else "",
                        f"本周剩余 {n}/3"
                        if (n := screens.weekly_left(view)) is not None
                        else "",
                    ),
                )
            ),
        )
    if key == "battle_goal":
        count, total = screens.goal_meter(view)
        return State(key, SCENES[key], "manual", f"{count}/{total}")
    if key == "battle_defeat":
        return State(
            key,
            SCENES[key],
            "manual",
            hint="本局未领奖，不重试。返回历练目录后可核对精力。",
        )
    if key == "battle_map":
        return State(key, screens.map_name(view) + " · 地图", "manual")
    if key == "battle_tip":
        return State(key, "首次战斗教学 · " + screens.tip_step(view), "manual")
    if key == "battle_squad":
        return State(key, "历练 · 确认出战队伍", "manual")
    if key == "battle_closer":
        return State(key, "当前位置更近 · 核对快速移动", "manual")
    if key in ("battle_pin", "battle_assist"):
        return State(key, SCENES[key], "manual")
    if key in mission.LABELS:
        return State(key, mission.LABELS[key], amount=mission.detail(view))
    if key in warrant.PAGES:
        if key == "warrant_preview":
            return State(key, SCENES[key])
        name = warrant.TABS.get(view.active_warrant, warrant.PAGES[key])
        meta = warrant.metadata(view)
        detail = " · ".join(
            s
            for s in (
                meta["level"] + " 级" if meta["level"] else "",
                meta["xp"],
                "本周 " + meta["weekly"] if meta["weekly"] else "",
            )
            if s
        )
        return State(key, "侦探行令 · " + name, amount=detail)
    if key in {
        "practice",
        "practice_entry",
        "practice_unlock",
        "practice_hold",
        "battle_hud",
    }:
        return State(key, SCENES[key], "manual")
    if key == "combat_article":
        w, h = view.size
        # Ignore the permanently visible contents list and arbitrary OCR text.
        titles = {
            hit.text
            for hit in view.hits
            if not hit.icon
            and hit.score >= 0.80
            and 0.55 * w < hit.point[0] < 0.80 * w
            and 0.62 * h < hit.point[1] < 0.69 * h
            and hit.text in LESSONS
        }
        if len(titles) == 1:
            title = titles.pop()
            return State(key, "战斗教程 · " + title, "manual", hint=LESSONS[title])
        return State(key, SCENES[key], "manual")
    if key == "world_loading":
        if pending := getattr(view, "pending_content", None):
            label = SCENES.get(pending.scene, "游戏菜单")
            return State(key, f"{label} · {pending.reason}", "wait")
        return State(key, SCENES[key], "wait")
    if key == "unknown" and view.loading_progress is not None:
        return State("world_loading", "加载游戏场景", "wait", view.loading_progress)
    if key == "monthly_card":
        days = screens.monthly_card_days(view)
        return State(key, SCENES[key], amount=f"剩余 {days} 天" if days else "")
    if key == "monthly_card_reward":
        days = screens.monthly_card_days(view)
        qty = screens.monthly_card_amount(view)
        detail = " · ".join(
            filter(None, (f"剩余 {days} 天" if days else "", f"数量 {qty}" if qty else ""))
        )
        return State(key, SCENES[key], amount=detail)
    if key == "home":
        return (
            State("menu", "游戏菜单") if view.in_menu else State("home", "游戏主界面")
        )
    if key == "training":
        page = catalogue(view)
        energy = "精力 " + page.energy if page.energy else ""
        if goal := growth_view(view):
            hint = "、".join(row.name for row in goal.rows)
            return State("growth", "培养目标 · " + goal.name, amount=energy, hint=hint)
        if page.group:
            return State(
                page.group, "历练 · " + GROUPS[page.group]["label"], amount=energy
            )
        return State("training", "待办事项 · 历练", amount=energy)
    if key == "mailbox" and view.find("mail_empty"):
        return State("mail_empty", "邮箱 · 无待领取附件")
    if key == "signin" and view.event_name:
        label = "十四日推演" if view.event_name == "fortnight" else "开幕签到"
        if view.sign_status == "done":
            label += " · 明日可领" if view.find("tomorrow") else " · 今日已领取"
        elif view.sign_status == "other_week":
            if view.event_name == "opening":
                label += (
                    " · 需向右滑动查看"
                    if view.single("opening_next")
                    else " · 需向左滑动查看"
                )
            else:
                label += (
                    " · 本页均待签到"
                    if view.single("fortnight_prev")
                    else " · 第一周已领取"
                )
        elif view.sign_status == "available":
            label += " · 今日可领"
        elif view.sign_status in ("blocked", "ambiguous"):
            return State(view.event_name, label + " · 领取条件待确认", "manual")
        elif view.pc and view.sign_status == "unknown" and pc_events.completed_event(view, view.event_name):
            return State(view.event_name, label + " · 已显示完成标记，正在核对")
        else:
            return State(view.event_name, label + " · 等待确认奖励状态", "wait")
        return State(view.event_name, label)
    mode = (
        "wait"
        if key in ("black", "unknown", "portrait", "title_loading")
        else "manual"
        if key == "manual"
        else "ready"
    )
    return State(key, SCENES[key], mode)


class Journal:
    """Append observable state only, never raw OCR, UIDs or screenshots."""

    def __init__(self, serial, source="任务", path=LOG_PATH, clock=time.monotonic):
        self.serial = serial
        self.source = source
        self.path = path
        self.clock = clock
        self.previous = None
        self.last = self.began = clock()
        self.session = f"{datetime.now():%Y%m%d-%H%M%S}-{os.getpid()}"

    def write(self, state, event, reason=""):
        elapsed = max(0, int(self.clock() - self.began))
        record = dict(
            at=datetime.now().isoformat(timespec="seconds"),
            session=self.session,
            serial=self.serial,
            source=self.source,
            event=event,
            seconds=elapsed,
            reason=reason,
            **asdict(state),
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record

    def observe(self, state: State):
        now = self.clock()
        records = []
        if (
            self.previous
            and self.previous.key == state.key
            and self.previous.progress
            and (
                not state.progress
                or (
                    state.key == "world_loading"
                    and int(state.progress.rstrip("%")) < int(self.previous.progress.rstrip("%"))
                )
            )
        ):
            # The rotating progress ring can briefly obscure a digit (96% → 6%).
            state = replace(state, progress=self.previous.progress)
        if self.previous is None or (self.previous.key, self.previous.label) != (
            state.key,
            state.label,
        ):
            if self.previous:
                records.append(self.write(self.previous, "结束", "转到" + state.label))
            self.began = now
            records.append(self.write(state, "进入"))
        elif (
            now - self.last >= 30
            or (
                state.amount.startswith("精力 ")
                and self.previous.amount != state.amount
            )
            or (state.progress and self.previous.progress != state.progress)
        ):
            records.append(self.write(state, "进度" if state.progress else "持续"))
        if records:
            self.last = now
        self.previous = state
        return records

    def finish(self, reason):
        if self.previous:
            result = self.write(self.previous, "结束", reason)
            self.previous = None
            return result
        return None
