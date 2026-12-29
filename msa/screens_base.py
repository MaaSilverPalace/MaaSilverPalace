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


def dialog_label(hit, size):
    w, h = size
    return (hit.text in {"提示", "确定", "确认"} and .25 * w <= hit.point[0] <= .75 * w
            and .15 * h <= hit.point[1] <= .85 * h)


def unexpected_charge(view, *, allow_cost=False):
    """Ignore prose such as 累计消耗60点精力. A priced screen must check its own cost."""
    for hit in view.hits:
        if hit.icon or hit.score < .55:
            continue
        if dialog_label(hit, view.size):
            return True
        text = hit.text
        if allow_cost and re.fullmatch(r"消耗[:：x×X]?\d*", text):
            continue
        if re.fullmatch(r"(?:花费|付费|支付|充值|购买|消耗|兑换)(?:[:：x×X]?\d.*|.*晶体.*)?", text):
            return True
    return False


def free_claim_blocked(view):
    return unexpected_charge(view)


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
    if any(re.search(_MONTHLY_CARD_BLOCK, h.text) for h in lines) or free_claim_blocked(view):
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
    label = r"协助完成[，,]可领取奖励"
    if getattr(view, "pc", False):
        reminder = at(view, r"协助完成[，,]?可领取奖励", 1114, 111, 24, 10, .92)
        if reminder:
            return reminder
        # OCR may split at the comma. Exempt only the reward fragment that
        # belongs to this hint, never an independent reward dialog.
        first = at(view, r"协助完成[，,]?", 1078, 111, 16, 9, .92)
        last = at(view, "可领取奖励", 1150, 111, 16, 9, .92)
        if (first and last and abs(first.point[1] - last.point[1]) <= 5
                and abs(first.box[0] + first.box[2] - last.box[0]) <= 14):
            return last
        return view.single("estate_assist_ready")
    if reminder := at(view, label, 1040, 130, 26, 10, .90):
        return reminder
    # The last glyph can wrap to a second line of the same inline hint.
    first = at(view, r"协助完成[，,]可领取奖", 1049, 118, 18, 7, .90)
    last = at(view, "励", 981, 141, 10, 7, .94)
    if first and last and abs(first.box[0] - last.box[0]) <= 8:
        return first


def assistance_button(view):
    """Locate the action on a report, never the notification on the estate itself."""
    if view.transition or view.guard or view.dark:
        return None
    if view.pc:
        title = at(view, "协助报告", 640, 166, 28, 40, .93)
        if not title:
            return None
        close = at(view, "关闭", 450, 655, 72, 22, .93)
        start = at(view, "一键协助", 830, 655, 72, 22, .95)
        if (close and start and abs(close.point[1] - start.point[1]) <= 5
                and abs(close.point[0] + start.point[0] - 1280) <= 12
                and sum(h.text == "一键协助" for h in view.hits) == 1):
            return start
        return None
    return (at(view, "协助报告", 640, 190, 30, 16)
            and at(view, "关闭", 428, 664, 30, 15)
            and at(view, "一键协助", 854, 664, 30, 15))


def assistance_blocked(view):
    return overlay(view) or free_claim_blocked(view) or any(
        re.search("购买|消耗|花费|兑换|充值|不足|支付|付费", h.text)
        for h in view.hits if not h.icon and h.score >= .6
    )


def overlay(view, *, estate=False, reward=False):
    # The assistance reminder on the right is distinct from both the income
    # control and a reward pop-up. Ignore only that exact inline reminder.
    if estate and (
        free_claim_blocked(view)
        or at(view, "协助报告", 640, 178, 60, 56, .6)
        or at(view, "一键协助", 840, 660, 88, 32, .6)
        or any(not h.icon and h.score >= .6 and re.search("消耗|花费|付费|支付|充值", h.text)
               for h in view.hits)
    ):
        return True
    reminder = assistance(view) if estate else None
    return view.guard or any(
        not h.icon
        and h is not reminder
        and not (reward and h.text in {"获得道具", "获得奖励"})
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
TOUCH_ENERGY_PLUS_X = {"battle_stage": 1097, "training": 1049}


def refill_layout(view):
    return PC_REFILL if view.pc else TOUCH_REFILL


def refill_icon(view):
    """Require both a unique balance and its own refill control on this page."""
    if (view.scene not in {"training", "battle_stage"} or getattr(view, "transition", False)
            or view.guard or overlay(view) or not energy(view)):
        return None
    if view.scene == "battle_stage" and not entrance(view, tier(view), stage_name(view)):
        return None
    if getattr(view, "pc", False):
        center, plus = (1118, 1159) if view.scene == "battle_stage" else (1079, 1121)
        if at(view, r"\d+/240[+＋]", center, 40, 16, 10, .90):
            return plus, 41
        return None
    x = TOUCH_ENERGY_PLUS_X[view.scene]
    if (getattr(view, "refill_plus", None) == (x, 41)
            and at(view, r"\d+/240", x - 49, 40, 12, 10, .90)):
        return x, 41


def refill_cancel(view):
    if (view.scene == "energy_refill" and not view.transition and not view.guard
            and sum(h.text == "取消" for h in view.hits) == 1):
        return at(view, "取消", *refill_layout(view).cancel, 16, 9, .95)


def _exchange_labels_clear(view):
    if view.guard or view.transition or view.dark:
        return False
    words = [h for h in view.hits if not h.icon and h.score >= .50]
    lines = [h.text for h in words]
    return (
        lines.count("确认") == lines.count("取消") == lines.count("稳定剂") == 1
        and sum("兑换次数" in t for t in lines) == 1
        and not any(re.search("晶体|购买|支付|充值|不足|消耗|付费|溢出|额外|是否|重试|上限", t)
                    for t in lines)
        and sum(955 <= h.point[0] <= 1245 and 25 <= h.point[1] <= 55 and "/" in h.text
                for h in words) == 1
    )


def _exchange_number(view, pattern, x, y, dx, dy, threshold):
    # Check uniqueness before matching the expected number. A fading 2/6
    # overlapping a fresh 1/6 must veto the tap even if the 1/6 is confident.
    hit = at(view, r".*\d.*", x, y, dx, dy, .50)
    return hit.text if hit and hit.score >= threshold and re.fullmatch(pattern, hit.text) else ""


def pc_stabilizer_exchange(view):
    """One stabilizer for 60 energy. Never use the amount selector or a paid offer."""
    if not getattr(view, "pc", False) or not _exchange_labels_clear(view):
        return None
    ratio = _exchange_number(view, r"1/[1-9]\d{0,3}", 574, 335, 14, 9, .95)
    have = _exchange_number(view, r"(?:0|[1-9]\d{0,2})/240", 1208, 40, 22, 10, .92)
    confirm = at(view, "确认", 754, 479, 14, 8, .96)
    cancel = at(view, "取消", 525, 479, 14, 8, .96)
    if not (ratio and have and confirm and cancel
            and at(view, "精力补充", 426, 224, 19, 11, .94)
            and at(view, "稳定剂", 560, 359, 12, 9, .95)
            and at(view, "精力", 718, 359, 14, 9, .95)
            and _exchange_number(view, "60", 740, 335, 12, 8, .95)
            and _exchange_number(view, r"兑换次数[：:]1", 640, 395, 15, 9, .95)
            and _exchange_number(view, "1", 450, 428, 10, 8, .94)
            and _exchange_number(view, ratio[2:], 764, 428, 12, 8, .94)):
        return None
    return int(ratio[2:]), have, confirm.point, cancel.point


def stabilizer_exchange(view):
    """One stabilizer for 60 energy on either PC or Android."""
    if getattr(view, "pc", False):
        return pc_stabilizer_exchange(view)
    if not _exchange_labels_clear(view):
        return None
    ratio = _exchange_number(view, r"1/[1-9]\d{0,3}", 557, 328, 16, 10, .95)
    have = _exchange_number(view, r"(?:0|[1-9]\d{0,2})/240[+＋]?", 1174, 40, 24, 10, .92).rstrip("+＋")
    confirm = at(view, "确认", 780, 506, 16, 10, .96)
    cancel = at(view, "取消", 496, 507, 16, 10, .96)
    if not (ratio and have and confirm and cancel
            and at(view, r"精力补充.*", 443, 192, 55, 14, .75)
            and at(view, "稳定剂", 539, 357, 14, 10, .95)
            and at(view, "精力", 738, 358, 14, 10, .95)
            and _exchange_number(view, "60", 767, 327, 14, 10, .95)
            and _exchange_number(view, r"兑换次数[：:]1", 640, 403, 16, 10, .95)
            and _exchange_number(view, ratio[2:], 794, 443, 14, 10, .94)):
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
        and sum(h.text == "领取奖励" for h in view.hits if not h.icon) <= 1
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
    # The PC heading shares the button's text. OCR may merge it with the
    # ornament or omit it entirely. Only count actions outside the banner.
    if view.pc and sum(
        h.text == "领取奖励" and not (295 <= h.point[0] <= 520 and 155 <= h.point[1] <= 220)
        for h in view.hits if not h.icon and h.score >= .52
    ) != 1:
        return None
    x, y = (754, 507) if view.pc else (782, 544)
    return at(view, "领取奖励", x, y, 18, 9, 0.95)


def _blocked_offer(view):
    return view.guard or view.dark or view.transition or any(
        re.search("补充|购买|支付|充值|不足|晶体|稳定剂|额外|取消|花费|付费|兑换", hit.text)
        or (hit.score >= .52 and dialog_label(hit, view.size))
        for hit in view.hits if not hit.icon
    )


def pc_offer_layout(view, *, weekly, partial=False):
    """Match the priced rows and actions. A partial match can only request a new frame."""
    if not view.pc or _blocked_offer(view):
        return False
    lines = [h.text for h in view.hits if not h.icon]
    if (lines.count("放弃奖励") > 1
            or any(re.search("重试|再来|道具|次数", t) for t in lines)
            or (weekly and any(re.search("双倍|2倍", t) for t in lines))):
        return False
    prices = (
        [at(view, "消耗[x×X]60获取奖励", 534, 318, 20, 10)]
        if weekly else [
            at(view, "消耗[x×X]30获取奖励", 534, 318, 20, 10),
            at(view, "消耗[x×X]60获取2倍奖励", 547, 408, 20, 10),
        ]
    )
    charges = sum("消耗" in t and bool(re.search(r"\d", t)) for t in lines)
    cancel = at(view, "放弃奖励", 525, 507)
    claim = claim_button(view)
    if partial:
        # Re-read a flickering amount in place, never an extra charge or dialog.
        # Both actions can fade together. Only the ordinary offer has two
        # distinct price rows to corroborate its caption during that gap.
        faded = not weekly and all(prices) and not any(
            h.point[1] > 220 and h.text in ("领取奖励", "放弃奖励") for h in view.hits
        )
        return charges <= len(prices) and bool(
            (any(prices) and (claim or cancel))
            or ((claim and cancel or faded) and at(view, "可消耗精力领取对应奖励[，,]请确认是否领取", 513, 249, 30, 11))
        )
    return bool(charges == len(prices) and all(prices) and cancel and claim)


def reward_prompt(view):
    if view.pc:
        return pc_offer_layout(view, weekly=False)
    # Both clients offer exactly two energy charges. The explanatory line
    # also says “消耗” but carries no price.
    if (_blocked_offer(view)
            or sum("消耗" in h.text and bool(re.search(r"\d", h.text))
                   for h in view.hits if not h.icon) != 2):
        return False
    return bool(
        at(view, "领取奖励", 295, 151)
        and at(view, "可消耗精力领取对应奖励[，,]请确认是否领取", 479, 220, 30, 11)
        and at(view, "消耗[x×X]30获取奖励", 506, 308, 24, 12, 0.94)
        and at(view, "消耗[x×X]60获取2倍奖励", 520, 419, 24, 12, 0.94)
        and at(view, "放弃奖励", 496, 544)
        and claim_button(view)
    )


def pc_weekly_layout(view):
    """Recognize the single 60-energy row before reading the separate balance."""
    return claim_button(view) if pc_offer_layout(view, weekly=True) else None


def pc_weekly_offer(view):
    """PC field offer. The remaining weekly quota is on the stage page only."""
    return pc_weekly_layout(view) if energy(view).endswith("/240") else None


def weekly_offer(view):
    # Never route the single/double dialog through the weekly button.
    if view.pc and (button := pc_weekly_offer(view)):
        return button
    cancel = (525, 507) if view.pc else (496, 544)
    if (
        _blocked_offer(view)
        or not energy(view)
        or (not view.pc and not at(view, "领取奖励", 295, 151))
        or not at(view, r"本周可收取奖励次数[：:][1-3]/3", 640, 332, 275, 140, 0.94)
        or len({h.text[-3:] for h in view.hits if not h.icon and h.score >= .52
                and re.fullmatch(r"本周可收取奖励次数[：:]\d/3", h.text)}) != 1
        or not at(
            view, r"消耗(?:精力)?[：:x×X]60(?:获取奖励)?", 640, 332, 265, 140, 0.95
        )
        or not at(view, "放弃奖励", *cancel, 18, 9, 0.95)
        or (not view.pc and sum(h.text == "领取奖励" for h in view.hits if not h.icon) != 2)
        or sum("消耗" in h.text and re.search(r"\d", h.text) is not None
               for h in view.hits if not h.icon) != 1
        or any(re.search("双倍|2倍|重试|再来|道具", h.text) for h in view.hits)
    ):
        return None
    return claim_button(view)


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


def tier(view):
    name = stage_name(view)
    if name and enemies(view):
        x, y = (1026, 81) if view.pc else (931, 91)
        text = value(
            view, re.escape(name) + r"·?[一二三四五六]阶", x, y, 32, 13, 0.85
        )
        return text[-2:] if text else ""
    return ""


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


def enemies(view):
    # The description above this section wraps to a stage-dependent height.
    if view.pc:
        return at(view, "敌方情报", 997, 253, 18, 97)
    return at(view, "敌方情报", 896, 291, 18, 104)


def stage_price(view, digits=r"\d+"):
    x, y = (1113, 621) if view.pc else (1039, 617)
    return at(view, r"消耗[：:]" + digits, x, y, 18, 8, 0.94)


def weekly_left(view):
    at_xy = (99, 78) if view.pc else (157, 88)
    text = value(view, r"本周可收取奖励次数[：:][0-3]/3", *at_xy, 32, 10, 0.9)
    return int(text[-3]) if text else None
