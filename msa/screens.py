"""Fixed, normalized game panels. Keep positional checks separate from runner input."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .dungeons import GROUP_BY_NAME, energy_cost

BASE = (1280, 720)
DRILL = "实战锻炼"
TIERS = ("最高已解锁", "一阶", "二阶", "三阶", "四阶", "五阶", "六阶")
REFILL = {"tab": "refill", "name": "稳定剂", "progress": ""}


def battle_task(level, name=DRILL):
    if level not in TIERS[1:] or name not in GROUP_BY_NAME:
        raise ValueError("未确认计划副本和难度")
    return {"tab": "battle", "name": name + "·" + level, "progress": ""}


def is_battle(task):
    if not isinstance(task, dict) or not isinstance(task.get("name"), str):
        return False
    name, _, level = task["name"].rpartition("·")
    return (
        name in GROUP_BY_NAME
        and level in TIERS[1:]
        and task == battle_task(level, name)
    )


STAGE = "实战锻炼·一阶"
BATTLE = {"tab": "battle", "name": STAGE, "progress": ""}
ESTATE = {"tab": "estate", "name": "城市地产", "progress": ""}
GOAL = re.compile(r"击败所有敌人[：:]?(\d{1,2})/([1-9]\d?)")
CLOCK = re.compile(r"(0[0-5])[:：]([0-5]\d)[.。]\d{2}$")
WEEKLY_CLOCK = re.compile(r"(0\d|10)[:：]([0-5]\d)[.。]\d{2}$")
NUMBER = r"(?:[1-9]\d{0,2}(?:,\d{3})+|0|[1-9]\d{0,8})"


def health(text, *, allow_zero=False):
    """Read the HUD fraction. A run of digits without a separator is ambiguous."""
    if match := re.fullmatch(r"(0|[1-9]\d{0,4})/([1-9]\d{2,4})", text):
        life, maximum = map(int, match.groups())
        if (life or allow_zero) and life <= maximum:
            return life, maximum


def at(view, pattern, x, y, dx=18, dy=10, threshold=0.90):
    if view.size != BASE or view.dark:
        return None
    hits = [
        h
        for h in view.hits
        if not h.icon
        and h.score >= threshold
        and abs(h.point[0] - x) <= dx
        and abs(h.point[1] - y) <= dy
        and re.fullmatch(pattern, h.text)
    ]
    return hits[0] if len(hits) == 1 else None


def value(view, pattern, *area):
    hit = at(view, pattern, *area)
    return hit.text if hit else ""


def update_download(view):
    """Only a game resource download dialog may consent to an update."""
    lines = [h for h in view.hits if not h.icon and h.score >= 0.52]
    if view.size != BASE or view.dark or view.transition or any(
        re.search("购买|支付|充值|晶体|协议|隐私|登录|验证|删除|退出游戏|失败|第三方|应用商店|安装包", h.text)
        for h in lines
    ):
        return None
    if not any(
        h.score >= .87 and 360 <= h.point[0] <= 920 and 160 <= h.point[1] <= 440
        and re.search(r"资源.*(?:下载|更新)|(?:更新|下载).*资源|是否.*更新|需要下载.*[MGK]B|版本更新|下载更新", h.text, re.IGNORECASE)
        for h in lines
    ):
        return None
    buttons = [h for h in lines if h.score >= .92 and 580 <= h.point[0] <= 945
               and 420 <= h.point[1] <= 585 and re.fullmatch("确认|确定|立即更新|更新|立即下载|确认下载|下载|继续下载", h.text)]
    return buttons[0] if len(buttons) == 1 else None


def update_restart(view):
    """The game's one-button update notice, not a generic confirmation."""
    if (
        view.guard
        or len([h for h in view.hits if not h.icon and h.score >= 0.52]) != 3
        or not at(view, "提示", 643, 238, 15, 10, 0.94)
        or not at(view, r"更新已完成[，,]请重新启动游戏[。.]?", 640, 356, 20, 12, 0.95)
    ):
        return None
    return at(view, "确认", 643, 504, 16, 10, 0.95)


_MONTHLY_CARD_BLOCK = (
    r"购买|支付|充值|续费|解锁|确认|取消|补充|消耗|删除|退出|登录|协议|隐私|补签|商店"
)
_MONTHLY_CARD_DISMISS = (
    r"点击空白区域关闭|点击空白处关闭|点击任意位置关闭|点击空白处继续"
)


def monthly_card_days(view):
    """Return remaining monthly card days on the daily login card overlay, else None."""
    if view.size != BASE or view.dark or view.transition or view.guard:
        return None
    lines = [h for h in view.hits if not h.icon and h.score >= 0.52]
    if any(re.search(_MONTHLY_CARD_BLOCK, h.text) for h in lines):
        return None
    if view.pc:
        combined = at(view, r"剩余天数[:：]\d{1,3}", 657, 202, 48, 14, .90)
        if combined:
            return re.split(r"[:：]",combined.text)[1]
        if at(view, r"剩余天数[:：]?", 639, 202, 36, 14, .90):
            digits = at(view, r"\d{1,3}", 711, 202, 17, 14, .92)
            return digits.text if digits else None
        return None
    combined = [
        (h, m.group(1))
        for h in lines
        if h.score >= 0.85
        and 500 <= h.point[0] <= 780
        and 135 <= h.point[1] <= 205
        and (m := re.fullmatch(r"剩余天数\s*[:：]?\s*(\d{1,3})", h.text))
    ]
    if len(combined) == 1:
        return combined[0][1]
    if len(combined) > 1:
        return None
    label = at(view, r"剩余天数[:：]?", 620, 168, 80, 30, 0.85)
    digits = at(view, r"\d{1,3}", 725, 168, 60, 30, 0.85) if label else None
    return digits.text if digits else None


def monthly_card_claim(view):
    """Return the '点击领取' control on the daily monthly card overlay."""
    if monthly_card_days(view) is None:
        return None
    y = 566 if view.pc else 620
    if at(view, _MONTHLY_CARD_DISMISS, 640, y, 80, 30, 0.85):
        return None
    return at(view, "点击领取", 640, y, 60, 16 if view.pc else 30, 0.90)


def monthly_card_close(view):
    """Return the dismiss prompt after claiming the daily monthly card reward."""
    if monthly_card_days(view) is None:
        return None
    y = 566 if view.pc else 620
    if at(view, "点击领取", 640, y, 60, 30, 0.85):
        return None
    return at(view, _MONTHLY_CARD_DISMISS, 640, y, 80, 30, 0.90)


def monthly_card_amount(view):
    """Best-effort displayed reward quantity on the monthly card reward screen."""
    if monthly_card_days(view) is None:
        return ""
    return value(view, r"[1-9]\d{0,4}", 640, 405, 40, 25, 0.78)


def amount(view, x, y, dx=35):
    text = value(view, NUMBER, x, y, dx, 9, 0.87)
    return int(text.replace(",", "")) if text else None


def assistance(view):
    x, y, dx = (1114, 111, 24) if getattr(view, "pc", False) else (1040, 130, 26)
    return at(view, "协助完成[，,]可领取奖励", x, y, dx, 10, .92 if getattr(view, "pc", False) else .90)


def overlay(view, *, estate=False):
    # The assistance reminder on the right is distinct from both the income
    # control and a reward pop-up. Ignore only that exact inline reminder.
    reminder = assistance(view) if estate else None
    return view.guard or any(
        not h.icon
        and h is not reminder
        and not (h.text == "领取奖励" and getattr(view, "pc", False)
                 and h is world_reward_label(view))
        and h.score >= 0.6
        and re.search(
            r"确认|取消|立即购买|支付|补充精力|是否|重新挑战|立即领取|领取奖励|消耗精力不足|再来一次|返回登录|获得道具|(?<!可)获得奖励",
            h.text,
        )
        for h in view.hits
    )


def estate_header(view):
    if getattr(view, "pc", False) is True:
        from .pc_ui import estate_header as pc_header

        return pc_header(view)
    return bool(
        at(view, "城市地产", 161, 43)
        and at(view, "计划阶段", 639, 115)
        and at(view, "里程碑", 122, 213)
        and not overlay(view, estate=True)
    )


@dataclass(frozen=True)
class Income:
    bonds: int
    coins: int
    ready: tuple[int, int] | None
    wait: str
    production: tuple[int, int] | None = None

    def balances(self):
        return {"item": "城市地产", "bonds": self.bonds, "coins": self.coins}

    @property
    def summary(self):
        return f"证券 {self.bonds:,} · 古董币 {self.coins:,}"


def income(view):
    if getattr(view, "pc", False) is True:
        from .pc_ui import income as pc_income

        return pc_income(view)
    if not estate_header(view):
        return None
    bonds, coins = amount(view, 900, 40, 25), amount(view, 1026, 40, 26)
    ready = at(view, "当前可领取", 324, 85, 16, 7, 0.95)
    cooldown = value(view, r"[0-5]\d[:：][0-5]\d后可领取收益", 292, 84, 29, 9, 0.85)
    if bonds is None or coins is None or bool(ready) == bool(cooldown):
        return None
    production = None
    if ready:
        left, right = amount(view, 180, 120, 36), amount(view, 353, 120, 28)
        if (
            left
            and right
            and at(view, r"\+\d+/分钟", 123, 154, 32, 8, 0.86)
            and at(view, r"\+\d+/分钟", 342, 154, 32, 8, 0.86)
        ):
            production = left, right
    return Income(
        bonds,
        coins,
        ready.point if ready else None,
        cooldown[:5].replace("：", ":"),
        production,
    )


def energy(view):
    labels = [
        h.text.rstrip("+＋")
        for h in view.hits
        if not h.icon
        and h.score >= 0.90
        and (955 <= h.point[0] <= 1090 or 1125 <= h.point[0] <= 1168
             or (getattr(view, "pc", False) and 1090 < h.point[0] <= 1210))
        and 28 <= h.point[1] <= 52
        and re.fullmatch(r"(?:0|[1-9]\d{0,3})/[1-9]\d{1,3}[+＋]?", h.text)
    ]
    return labels[0] if view.size == BASE and len(labels) == 1 else ""


def reward_energy_hint(view):
    # The circular plus button can leave a stray arc on the OCR line.
    # Keep it out of general balance parsing. Only a matching crop may confirm it.
    if energy(view) or not reward_prompt(view):
        return None
    rows = [
        h
        for h in view.hits
        if not h.icon
        and h.score >= 0.6
        and 955 <= h.point[0] <= 1168
        and 28 <= h.point[1] <= 52
        and "/" in h.text
    ]
    if len(rows) == 1:
        return at(view, r"(?:0|[1-9]\d{0,2})/240[(（]", 1143, 41, 18, 10, 0.90)


@dataclass(frozen=True)
class RefillLayout:
    title: tuple[int, int]
    item: tuple[int, int]
    crystal: tuple[int, int]
    wallet_x: int
    cost_y: int
    cancel: tuple[int, int]
    confirm: tuple[int, int]
    preview: tuple[int, int]


TOUCH_REFILL = RefillLayout((375, 200), (580, 343), (700, 343), 1175, 399,
                            (495, 544), (782, 544), (700, 281))
PC_REFILL = RefillLayout((428, 232), (592, 345), (688, 345), 1223, 392,
                         (525, 508), (754, 508), (688, 300))


def refill_layout(view):
    return PC_REFILL if view.pc else TOUCH_REFILL


def refill_icon(view):
    """The plus sign must be part of the unique balance on the expected page."""
    if (view.scene not in {"training", "battle_stage"} or getattr(view, "transition", False)
            or overlay(view) or not energy(view)):
        return None
    pc = getattr(view, "pc", False)
    if view.scene == "battle_stage":
        if not entrance(view, tier(view), stage_name(view)):
            return None
        center, plus = (1118, 1159) if pc else (1055, 1097)
    else:
        center, plus = (1079, 1121) if pc else (1007, 1049)
    if at(view, r"\d+/240[+＋]", center, 40, 16, 10, .91):
        return plus, 41


def refill_cancel(view):
    if (view.scene == "energy_refill" and not view.transition and not view.guard
            and sum(h.text == "取消" for h in view.hits) == 1):
        return at(view, "取消", *refill_layout(view).cancel, 16, 9, .95)


def pc_stabilizer_exchange(view):
    """One stabilizer for 60 energy. Never use the amount selector or a paid offer."""
    if not getattr(view, "pc", False) or view.guard or view.transition or view.dark:
        return None
    lines = [h.text for h in view.hits if not h.icon and h.score >= .52]
    if (lines.count("确认") != 1 or lines.count("取消") != 1
            or lines.count("稳定剂") != 1 or sum("兑换次数" in t for t in lines) != 1
            or any(re.search("晶体|购买|支付|充值|不足|消耗|付费|溢出|额外|是否|重试|上限", t) for t in lines)):
        return None
    ratio = value(view, r"1/[1-9]\d{0,3}", 574, 335, 14, 9, .95)
    have = value(view, r"(?:0|[1-9]\d{0,2})/240", 1208, 40, 22, 10, .92)
    confirm = at(view, "确认", 754, 479, 14, 8, .96)
    cancel = at(view, "取消", 525, 479, 14, 8, .96)
    if not (ratio and have and confirm and cancel
            and at(view, "精力补充", 426, 224, 19, 11, .94)
            and at(view, "稳定剂", 560, 359, 12, 9, .95)
            and at(view, "精力", 718, 359, 14, 9, .95)
            and at(view, "60", 740, 335, 12, 8, .95)
            and at(view, r"兑换次数[：:]1", 640, 395, 15, 9, .95)
            and at(view, "1", 450, 428, 10, 8, .94)
            and at(view, ratio[2:], 764, 428, 12, 8, .94)):
        return None
    return int(ratio[2:]), have, confirm.point, cancel.point


def refill_detail(view):
    layout = refill_layout(view)
    line = value(
        view, r"消耗\d{1,4}(?:稳定剂|反应釜晶体)补充\d{1,3}精力", 640, layout.cost_y, 24, 12
    )
    remaining = value(view, r"今日还可补充\d+次", 640, layout.cost_y + 20, 27, 10)
    stock = amount(view, *layout.item, 15)
    crystals = amount(view, *layout.crystal, 17)
    count = f"稳定剂 {stock} · 晶体 {crystals}" if None not in (stock, crystals) else ""
    return " · ".join(filter(None, (line, remaining, count)))


def world_reward_label(view):
    """One interaction at the world HUD position, never a claim dialog."""
    if (
        not view.guard
        and sum(h.text == "领取奖励" for h in view.hits if not h.icon) == 1
        and not any(
            re.search("确认|取消|消耗|放弃|补充|购买|支付|是否|开启历练", h.text)
            for h in view.hits
            if not h.icon
        )
    ):
        if view.pc:
            from .pc_hud import prompt

            return prompt(view, "领取奖励")
        return at(view, "领取奖励", 757, 379, 13, 9, 0.95)


def reward_button(view):
    if view.scene == "home" and not view.in_menu and view.single("menu"):
        return world_reward_label(view)


def claim_button(view):
    x, y = (754, 507) if view.pc else (782, 544)
    return at(view, "领取奖励", x, y, 18, 9, 0.95)


def reward_prompt(view):
    if view.pc:
        return bool(
            not view.guard
            and at(view, "领取奖励", 364, 192)
            and at(view, "可消耗精力领取对应奖励[，,]请确认是否领取", 513, 249, 30, 11)
            and at(view, "消耗[x×X]30获取奖励", 534, 318, 20, 10, .94)
            and at(view, "消耗[x×X]60获取2倍奖励", 547, 408, 20, 10, .94)
            and at(view, "放弃奖励", 525, 507)
            and claim_button(view)
            and not any(re.search("补充|购买|支付|充值|不足", h.text) for h in view.hits)
        )
    return bool(
        not view.guard
        and at(view, "领取奖励", 295, 151)
        and at(view, "可消耗精力领取对应奖励[，,]请确认是否领取", 479, 220, 30, 11)
        and at(view, "消耗[x×X]30获取奖励", 506, 308, 24, 12, 0.94)
        and at(view, "消耗[x×X]60获取2倍奖励", 520, 419, 24, 12, 0.94)
        and at(view, "放弃奖励", 496, 544)
        and claim_button(view)
        and not any(re.search("补充|购买|支付|充值|不足", h.text) for h in view.hits)
    )


def pc_weekly_layout(view):
    """Recognize the single 60-energy row before reading the separate balance."""
    if not view.pc or view.guard or view.dark or view.transition:
        return None
    lines = [h.text for h in view.hits if not h.icon and h.score >= .52]
    if (lines.count("领取奖励") != 2 or lines.count("放弃奖励") != 1
            or sum("消耗" in t and bool(re.search(r"\d", t)) for t in lines) != 1
            or any(re.search("补充|购买|支付|充值|不足|双倍|2倍|晶体|稳定剂|重试|再来|道具|额外|次数|取消", t)
                   for t in lines)
            or not at(view, "领取奖励", 364, 192, 16, 9, .95)
            or not at(view, "可消耗精力领取对应奖励[，,]请确认是否领取", 513, 249, 28, 10, .94)
            or not at(view, "消耗[x×X]60获取奖励", 534, 318, 16, 9, .95)
            or not at(view, "放弃奖励", 525, 507, 16, 9, .95)):
        return None
    return claim_button(view)


def pc_weekly_offer(view):
    """PC field offer. The remaining weekly quota is on the stage page only."""
    return pc_weekly_layout(view) if energy(view).endswith("/240") else None


def weekly_offer(view):
    # Never route the single/double dialog through the weekly button.
    if view.pc and (button := pc_weekly_offer(view)):
        return button
    title = (364, 192) if view.pc else (295, 151)
    cancel = (525, 507) if view.pc else (496, 544)
    if (
        view.guard or view.transition
        or not energy(view)
        or not at(view, "领取奖励", *title)
        or not at(view, r"本周可收取奖励次数[：:][1-3]/3", 640, 332, 275, 140, 0.94)
        or not at(
            view, r"消耗(?:精力)?[：:x×X]60(?:获取奖励)?", 640, 332, 265, 140, 0.95
        )
        or not at(view, "放弃奖励", *cancel, 18, 9, 0.95)
        or sum(h.text == "领取奖励" for h in view.hits if not h.icon) != 2
        or sum("消耗" in h.text and re.search(r"\d", h.text) is not None
               for h in view.hits if not h.icon) != 1
        or any(
            re.search(
                "补充|购买|支付|充值|不足|双倍|2倍|晶体|稳定剂|重试|再来|道具|额外",
                h.text,
            )
            for h in view.hits
        )
    ):
        return None
    return claim_button(view)


def victory(view):
    if view.pc:
        if (
            not view.guard
            and not any(re.search("确认|取消|是否|支付|补充", h.text) for h in view.hits)
            and at(view, "历练成功", 639, 159, 23, 10, .84)
            and at(view, "获得", 639, 189)
            and at(view, "再来一次", 809, 657, 16, 7, .95)
        ):
            return at(view, "退出历练", 469, 658, 16, 7, .95)
        return None
    if (
        not view.guard
        and not any(re.search("确认|取消|是否|支付|补充", h.text) for h in view.hits)
        and at(view, "历练成功", 639, 190, 24, 13)
        and at(view, "获得", 639, 226)
        and at(view, "再来一次", 851, 663, 15, 10)
    ):
        return at(view, "退出历练", 427, 663, 15, 10, 0.94)


def _name_at(view, x, dx):
    if view.size != BASE or view.dark:
        return ""
    matches = [
        hit.text
        for hit in view.hits
        if not hit.icon
        and hit.score >= 0.88
        and hit.text in GROUP_BY_NAME
        and abs(hit.point[0] - x) <= dx
        and abs(hit.point[1] - 42) <= 13
    ]
    return matches[0] if len(matches) == 1 else ""


def stage_name(view):
    return _name_at(view, 108, 31) if view.pc else _name_at(view, 163, 29)


def map_name(view):
    return _name_at(view, 984, 44) if view.pc else _name_at(view, 877, 45)


def map_target(view, name):
    """The title and a single matching cost must survive a panel transition."""
    if not name or view.guard or map_name(view) != name:
        return False
    x, y = (1083, 613) if view.pc else (1001, 607)
    cost = value(view, r"消耗精力[：:]\d+", x, y, 25, 12, 0.88)
    return cost.replace("：", ":") == f"消耗精力:{energy_cost(name)}"


def map_action(view, name):
    if view.pc:
        if (view.transition or not map_target(view, name)
                or not at(view, "可获得奖励[：:]?", 964, 513, 32, 12, .9)):
            return None
        # The same stage can have either layout depending on map unlocks.
        # Reject mixed frames. The pair is evidence for a manual stop only.
        controls = [
            h for h in view.hits if not h.icon and h.score >= .60
            and h.text in ("快速移动", "前往", "追踪", "取消追踪")
        ]
        if len(controls) == 1:
            return at(view, "快速移动", 1083, 657, 18, 10, .94)
        if len(controls) == 2 and at(view, "追踪|取消追踪", 1168, 658, 24, 10, .94):
            return at(view, "前往", 993, 658, 18, 10, .94)
        return None
    if not map_target(view, name) or not at(
        view, "可获得奖励[：:]?", 853, 483, 32, 12, 0.86
    ):
        return None
    fast = at(view, "快速移动", 1002, 663, 18, 10, 0.94)
    pin = (
        at(view, "前往", 890, 663, 18, 10, 0.94)
        if at(view, "追踪|取消追踪", 1107, 663, 33)
        else None
    )
    return (fast or pin) if bool(fast) != bool(pin) else None


def pin_confirm(view):
    return travel_confirmation(
        view, r"是否快速移动到距离最近的思维图钉处并追踪目标[?？]"
    )


def closer_confirm(view):
    return travel_confirmation(
        view, r"当前位置更接近目标点[，,]是否确认使用快速移动[?？]"
    )


def travel_confirmation(view, prompt):
    if (
        view.guard
        or view.dark
        or len(
            [
                h
                for h in view.hits
                if not h.icon and h.score >= 0.55 and h.point[1] < 683
            ]
        )
        != 4
        or not at(view, "提示", 640, 256)
        or not at(view, prompt, 635, 349, 18, 12, 0.95)
        or not at(view, "取消", 496, 443, 15, 10, 0.94)
    ):
        return None
    return at(view, "确认", 782, 442, 15, 10, 0.95)


def weekly_left(view):
    at_xy = (99, 78) if view.pc else (157, 88)
    text = value(view, r"本周可收取奖励次数[：:][0-3]/3", *at_xy, 32, 10, 0.9)
    return int(text[-3]) if text else None


def _squad_controls(view):
    if (
        view.guard
        or view.transition
        or overlay(view)
        or (not view.pc and not view.single("close"))
        or any(
            re.search("花费|精力|消耗|道具|晶体|购买", h.text)
            for h in view.hits
            if not h.icon
        )
    ):
        return None
    if view.pc:
        form = at(view, "快速编队", 910, 658, 115, 14, .95)
        battle = at(view, "开始战斗", 1125, 658, 58, 14, .96)
        if (form and battle and abs(form.point[1] - battle.point[1]) <= 6
                and 140 <= battle.point[0] - form.point[0] <= 310
                and sum(h.text == "开始战斗" for h in view.hits) == 1):
            return battle
        return None
    if at(view, "快速编队", 795, 663, 21, 10, 0.93):
        return at(view, "开始战斗", 1076, 663, 16, 10, 0.95)


def squad_button(view):
    # The PC title can merge with its crest while the characters fade in.
    if at(view, "搭档", 80 if view.pc else 143, 44, 18, 10, .93):
        return _squad_controls(view)


def pc_squad_loading(view):
    """The character animation can cover the title. Allow waiting, never a tap."""
    return bool(
        view.pc and _squad_controls(view)
        and at(view, "调整反应釜", 84, 660, 22, 10, .90)
        and view.single("close")
    )


def enemies(view):
    # The description above this section wraps to a stage-dependent height.
    if view.pc:
        return at(view, "敌方情报", 997, 253, 18, 97)
    return at(view, "敌方情报", 896, 291, 18, 104)


def tier(view):
    name = stage_name(view)
    if name and enemies(view):
        x, y = (1026, 81) if view.pc else (931, 91)
        text = value(
            view, re.escape(name) + r"·?[一二三四五六]阶", x, y, 32, 13, 0.85
        )
        return text[-2:] if text else ""
    return ""


def stage_price(view, digits=r"\d+"):
    x, y = (1113, 621) if view.pc else (1039, 617)
    return at(view, r"消耗[：:]" + digits, x, y, 18, 8, 0.94)


def entrance(view, expected="一阶", name=DRILL):
    level = tier(view)
    x, offset = (1021, 54) if view.pc else (923, 67)
    enemy = r"阅历[1-9]\d{0,2}"
    if name == DRILL:
        enemy = {"一阶": "阅历5", "二阶": "阅历29"}.get(level, enemy)
    if (
        view.guard
        or overlay(view)
        or not name
        or name != stage_name(view)
        or (GROUP_BY_NAME[name] == "cases" and weekly_left(view) is None)
        or not level
        or level != expected
        or not at(view, enemy, x, enemies(view).point[1] + offset, 22, 11)
        or not stage_price(view, str(energy_cost(name)))
    ):
        return None
    x, y = (1112, 657) if view.pc else (1038, 663)
    return at(view, "进入历练", x, y, 17, 9, 0.95)


def combat_tip(view):
    if view.guard or overlay(view) or view.size != BASE:
        return None
    if at(view, "蓝光攻击", 400, 107, 20, 12, 0.94):
        if blue_intro(view):
            return view.single("blue_next")
        if at(
            view,
            r"发动更加强力的攻击[，,]以打断敌人的攻击[。.]?",
            635,
            505,
            25,
            10,
            0.92,
        ):
            return at(view, "确定", 640, 663, 14, 10, 0.95)
        return None
    if not at(view, "红光攻击", 400, 107, 20, 12, 0.94):
        return None
    if not at(
        view,
        r"敌人预备攻击时出现红光[，,]意味着本次攻击无法被化解[，,]需点击[“\x22]闪避按钮[”\x22]进行闪避[。.]",
        629,
        505,
        35,
        12,
        0.9,
    ):
        return None
    return at(view, "确定", 640, 663, 14, 10, 0.95)


def blue_intro(view):
    return at(view, "蓝光攻击", 400, 107, 20, 12, 0.94) and at(
        view,
        r"敌人预备攻击时出现蓝光[，,]意味着本次攻击可被打断[。.]?",
        637,
        505,
        30,
        10,
        0.92,
    )


def tip_step(view):
    if not combat_tip(view):
        return ""
    if blue_intro(view):
        return "蓝光攻击 · 下一页"
    if at(view, "蓝光攻击", 400, 107, 20, 12, 0.94):
        return "蓝光攻击 · 确定"
    return "红光攻击 · 确定"


def goal_meter(view):
    hit = at(view, GOAL, 178, 223, 24, 13, 0.85)
    if hit:
        count, total = map(int, GOAL.fullmatch(hit.text).groups())
        if count <= total:
            return count, total


def goal(view):
    meter = goal_meter(view)
    return meter[0] if meter else None


def defeat_title(view):
    return at(view, "战斗失败", 639, 159 if view.pc else 190, 22, 12, .90)


def defeat_panel(view, *, weekly):
    title = defeat_title(view)
    if not title or title.score < .95 or overlay(view) or view.transition:
        return False
    if view.pc:
        if not at(view, "提示", 640, 209, 26, 24, .90):
            return False
        labels = [at(view, t, x, 493, 45, 43, .91) for t, x in
                  zip(("角色阅历", "动机", "演绎", "手法"), (450, 576, 704, 830))]
        return bool(all(labels) and max(h.point[1] for h in labels) - min(h.point[1] for h in labels) <= 6)
    y = 503 if weekly else 518
    cols = (401, 560, 717, 876) if weekly else (402, 560, 717, 877)
    return at(view, "提示", 640, 247) and all(
        at(view, label, x, y) for label, x in zip(("角色阅历", "动机", "演绎", "手法"), cols)
    )


def defeat(view):
    # This is the end-of-party results panel, not a mid-fight revive offer.
    if (
        not defeat_panel(view, weekly=False)
        or any(
            re.search(
                r"消耗|不足|晶体|稳定剂|使用|购买|花费|付费|道具|精力|复活|重试|再战|[0-9]",
                h.text,
            )
            for h in view.hits
            if not h.icon and not (h.point[1] > 684 and h.point[0] < 325)
        )
    ):
        return None
    return at(view, "复苏", 640, 658 if view.pc else 663, 14, 9, 0.96)


def weekly_exit(view):
    # The 60-point retry is a separate control on the right. Only exit.
    retry = (809, 657) if view.pc else (852, 662)
    cost = (809, 621) if view.pc else (851, 620)
    leave = (469, 658) if view.pc else (427, 663)
    if (
        not defeat_panel(view, weekly=True)
        or not energy(view)
        or not at(view, "重试", *retry, 14, 9, 0.94)
        or not at(view, r"消耗[：:]60", *cost, 20, 10, 0.92)
        or any(re.search("晶体|付费|复活|购买|不足|补充", h.text) for h in view.hits)
    ):
        return None
    return at(view, "退出历练", *leave, 15, 10, 0.95)


def scene(view):
    if view.size != BASE or view.dark:
        return ""
    if at(view, "选择精力补充方式", *refill_layout(view).title, 25, 12, 0.82):
        return "energy_refill"
    if at(view, r"是否开启辅助化解.*", 640, 347, 80, 28, 0.82):
        return "battle_assist"
    if defeat_title(view):
        return "battle_defeat"
    if monthly_card_claim(view):
        return "monthly_card"
    if monthly_card_close(view):
        return "monthly_card_reward"
    if estate_header(view):
        return "estate"
    if tier(view):
        return "battle_stage"
    if map_action(view, map_name(view)):
        return "battle_map"
    if pin_confirm(view):
        return "battle_pin"
    if closer_confirm(view):
        return "battle_closer"
    if combat_tip(view):
        return "battle_tip"
    if squad_button(view):
        return "battle_squad"
    if view.single("battle_exit") and goal(view) is not None:
        return "battle_goal"
    return ""


def unlocked_tier(view, image):
    """Check all difficulty rows, including the selected row and the contiguous lock icons."""
    import numpy as np

    selected = tier(view)
    if (
        not selected
        or image.size != BASE
        or overlay(view)
        or not entrance(view, selected, stage_name(view))
    ):
        return 0
    gray = np.asarray(image.convert("L"))
    highest = 0
    seen_lock = False
    stage = stage_name(view)
    rows = TIERS[1:5] if GROUP_BY_NAME[stage] == "cases" and not view.pc else TIERS[1:]
    if selected not in rows:
        return 0
    for i, name in enumerate(rows, 1):
        y = tier_row(stage, i, pc=view.pc)
        if view.pc:
            bright = float(gray[y - 8 : y + 8, 167:201].mean())
            # The 新 badge touches the top of the tile above the padlock.
            # Retain the full highlight check on the selected difficulty.
            top = y - (11 if name == selected else 8)
            pixels = gray[top : y + 11, 209:231]
        else:
            bright = float(gray[y - 10 : y + 10, 242:285].mean())
            pixels = gray[y - 12 : y + 15, 294:320]
        lock = int((pixels > 48).sum())
        if name == selected:
            if bright < 125 or lock < (380 if view.pc else 520):
                return 0
        elif bright > 52:
            return 0
        elif (90 <= lock <= 240 if view.pc else 115 <= lock <= 365) and pixels.max() < 165:
            seen_lock = True
            continue
        elif lock > 18:
            return 0
        if seen_lock:
            return 0
        highest = i
    return highest


def tier_row(name, level, *, pc=False):
    if pc:
        top = 115 if GROUP_BY_NAME[name] == "cases" else 96
        return top + (level - 1) * 54
    if GROUP_BY_NAME[name] == "cases":
        return 134 + (level - 1) * 71
    return 110 + (level - 1) * 68


def stabilizer_selected(image, *, pc=False):
    if image.size != BASE:
        return False
    import numpy as np

    gray = np.asarray(image.convert("L"))

    if pc:
        # Verify all four sides of the item and reject a lit second tile.
        def edge(x):
            return int((gray[260:353, x - 1:x + 3] > 160).sum())

        return (
            min(edge(547), edge(636)) > 125
            and max(edge(643), edge(732)) < 45
            and all((gray[y - 1:y + 3, 553:632] > 160).sum() > 105 for y in (253, 356))
        )

    def border(x):
        return int((gray[225:355, x : x + 4] > 160).sum())

    return min(border(523), border(634)) > 120 and max(border(643), border(752)) < 45
