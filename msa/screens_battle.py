"""Battle-stage, map and difficulty panels split from screens_base."""

from __future__ import annotations

import re

from .dungeons import GROUP_BY_NAME, energy_cost
from .screens_base import (
    BASE,
    GOAL,
    TIERS,
    _name_at,
    at,
    energy,
    entrance,
    estate_header,
    monthly_card_claim,
    monthly_card_close,
    overlay,
    refill_layout,
    stage_name,
    tier,
    value,
)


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
