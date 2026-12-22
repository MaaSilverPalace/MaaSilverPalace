"""Manual, read-only navigation from one selected Warrant row to a verified page."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import gift_profile, gifting, warrant
from .warrant import inside, unique

GUIDES = json.loads(
    (Path(__file__).resolve().parents[1] / "assets" / "warrant_guides.json").read_text(
        encoding="utf8"
    )
)
# Only these six tested destinations may ever receive a single "前往" click.
DESTINATIONS = {
    "gift": "profile_gift",
    "craft": "materials_craft",
    "energy": "training",
    "leisure": "city_events",
    "coffee": "coffee_map",
    "cards": "cards_map",
}
LABELS = {
    "coffee_result": "咖啡工坊 · 营业完成",
    "coffee_clear": "咖啡工坊 · 营业奖励结算",
    "coffee_item": "咖啡工坊 · 核对首通物品",
    "coffee_exit": "咖啡工坊 · 退出确认",
    "coffee_heat": "咖啡工坊 · 火候控制",
    "coffee_foam": "咖啡工坊 · 牛奶打发",
    "coffee_score": "咖啡工坊 · 峰值营业成绩",
    "coffee_failed": "咖啡工坊 · 营业失败",
    "coffee_beans": "咖啡工坊 · 选择咖啡豆和杯型",
    "coffee_mix": "咖啡工坊 · 选择配料",
    "coffee_menu": "咖啡工坊 · 日常营业",
    "coffee_peak": "咖啡工坊 · 峰值营业",
    "inner_page": "游戏内页 · 可返回主界面",
    "gift_roles": "赠礼 · 角色列表",
    "gift_identity": "角色身份 · 同谋",
    "gift_visit": "赠礼 · 前往事务所",
    "gift_talk": "事务所 · 访客对话",
    "gift_bag": "赠礼 · 礼物库存",
    "gift_selected": "赠礼 · 已选礼物",
    "item_received": "物品结果 · 已获得",
    "coffee_map": "活动地图 · 咖啡工坊",
    "cards_map": "活动地图 · 红藤秘弈",
    "profile_gift": "角色侧写 · 赠礼",
    "gift_grid": "赠礼 · 选择角色",
    "gift_locked": "赠礼 · 侧写未解锁",
    "city_events": "城中动向",
    "materials_craft": "材料合成",
    "city_tasks": "城中动向 · 万能事务",
}


def peak_portions(view):
    """Selected and available portions in the reward chest counter."""
    counts = [
        (int(m[1]), int(m[2]))
        for h in view.hits
        if h.score >= .92 and inside(h, (640, 415), 30, 15)
        and (m := re.fullmatch(r"([1-9]\d?)/([1-9]\d?)", h.text.replace(" ", "")))
    ]
    if len(counts) == 1 and counts[0][0] <= counts[0][1] <= 50:
        return counts[0]


def coffee_buttons(view):
    if view.size != (1280, 720) or view.dark:
        return ""

    def at(label, x, y):
        return (
            sum(
                h.text == label and h.score >= 0.87 and inside(h, (x, y), 23, 12)
                for h in view.hits
            )
            == 1
        )

    if not at("营业完成", 640, 156):
        return ""
    normal = (
        at("跳过并退出", 357, 663)
        and at("重新挑战", 639, 663)
        and at("领取奖励", 922, 663)
    )
    first = at("跳过", 427, 663) and at("领取奖励", 851, 663)
    if normal == first:
        return ""
    if not at("经营评分", 556, 197):
        if normal and at("获得道具", 640, 252) and peak_portions(view):
            return "peak"
        return ""
    return "skip" if first else "exit"


def coffee_result(view):
    return bool(coffee_buttons(view))


def coffee_failed(view):
    return view.size == (1280, 720) and not view.dark and all(
        sum(h.text == label and h.score > .9 and inside(h, (x, y), 24, 14)
            for h in view.hits) == 1
        for label, x, y in (
            ("营业失败", 640, 156), ("经营评分", 556, 230),
            ("营业失败，确认后退出", 639, 465), ("退出", 427, 664), ("重新挑战", 851, 663)
        )
    )


def coffee_clear(view):
    if (
        view.size != (1280, 720)
        or view.dark
        or any(re.search("领取|购买|跳过|消耗", h.text) for h in view.hits)
    ):
        return False
    # The peak-mode score was shown on a separate page. Its receipt
    # contains a single, centred coin card in place of the rating row.
    if not any(
        h.score > .92 and (
            (h.text == "经营评分" and inside(h, (556, 196), 24, 14))
            or (re.fullmatch(r"\d{4,6}", h.text) and 2000 <= int(h.text) <= 100000
                and int(h.text) % 2000 == 0 and inside(h, (640, 415), 16, 12))
        ) for h in view.hits
    ):
        return False
    return all(
        any(
            h.text == label and h.score > 0.89 and inside(h, (x, y), 24, 14)
            for h in view.hits
        )
        for label, x, y in (
            ("营业完成", 639, 156),
            ("获得道具", 639, 267),
            ("退出", 427, 664),
            ("重新挑战", 851, 663),
        )
    )


def scene(view):
    if view.size != (1280, 720) or view.dark:
        return ""
    labels = {t.text: t for t in view.hits if not t.icon and t.score >= 0.84}

    def at(text, x, y, dx=48, dy=18):
        return text in labels and inside(labels[text], (x, y), dx, dy)

    if at("已获得", 640, 194) and at("点击空白区域关闭", 640, 664):
        return "item_received"
    # The peak score card slides up by ~14 px. Start the two-frame
    # verification only after its bottom prompt reaches the resting position.
    if (at("营业完成", 640, 156) and at("经营评分", 640, 324)
            and at("完成订单数量", 442, 457) and at("完成时间", 827, 457)
            and at("点击空白处继续", 640, 675, 18, 4)):
        return "coffee_score"
    if (
        at("道具详情", 294, 112)
        and at("当前拥有数量", 378, 406)
        and at("反应釜晶体", 597, 168)
        and at("货币", 999, 171)
    ):
        if (
            len(view.detail_icons) == 2
            and view.single("item_focus")
            and view.single("item_x")
        ):
            return "item_detail"
        return "coffee_item"
    if (
        at("结束经营", 638, 254)
        and (at("是否退出咖啡工坊？", 635, 349) or at("是否退出咖啡工坊?", 635, 349))
        and at("返回", 496, 442)
        and at("退出", 782, 443)
    ):
        return "coffee_exit"
    if (at("咖啡工坊", 163, 44) and at("日常营业", 181, 92)
            and at("历史最高营收额", 774, 302) and at("营业奖励", 746, 447)
            and any(h.text == "峰值营业" and h.score >= .90 and inside(h, (788,193), 32,16)
                    for h in view.hits)):
        return "coffee_peak"
    if (
        at("咖啡工坊", 163, 44)
        and at("日常营业", 181, 92)
        and at("营业目标", 542, 334)
        and at("营业奖励", 541, 482)
    ):
        return "coffee_menu"
    if at("火候控制", 1085, 682):
        from .orders import heat_target

        if heat_target(view):
            return "coffee_heat"
    if at("牛奶打发", 114, 569, 20, 12):
        return "coffee_foam"
    if at("咖啡豆", 912, 138) and at("杯型", 902, 325):
        return "coffee_beans"
    if at("基础配料选择", 942, 138) and at("糖浆", 905, 325):
        return "coffee_mix"
    if (
        at("相关活动地点", 123, 128)
        and at("快速移动", 996, 663)
        and at("奖励预览", 840, 507)
    ):
        return unique(
            code
            for text, code in (("咖啡工坊", "coffee_map"), ("红藤秘弈", "cards_map"))
            if any(t.text == text and inside(t, (140, 225), 48, 22) for t in view.hits)
        )
    if at("角色列表", 116, 30) and gift_profile.role_grid(view):
        return "gift_roles"
    if at("角色身份", 153, 31) and gift_profile.identity(view):
        return "gift_identity"
    if at("侧写", 139, 31) and gift_profile.locked(view):
        return "gift_locked"
    if at("选择角色", 116, 30) and gift_profile.grid(view):
        return "gift_grid"
    if at("侧写", 139, 31) and at("默契等级", 600, 122) and at("赠礼", 732, 96):
        return "profile_gift"
    if (
        at("万能事务", 640, 324)
        and at("内幕交换", 1007, 402)
        and at("知名度", 639, 664)
    ):
        return "city_events"
    if (
        at("城中动向", 155, 31)
        and at("万能事务", 163, 55)
        and at("咖啡工坊", 183, 566)
        and at("红藤秘弈", 689, 566)
    ):
        return "city_tasks"
    if at("材料合成", 164, 43) and at("所需材料", 885, 399) and at("合成", 887, 663):
        return "materials_craft"
    return gifting.scene(view)


def craft_fields(view, read):
    """Read one recipe without touching the quantity slider. Its ratio can exceed 1."""
    from .vision import Hit

    if not any(
        t.text in ("合成数量：1", "合成数量:1") and inside(t, (885, 549), 70, 16)
        for t in view.hits
    ):
        return
    for kind, box, pattern in (
        ("owned", (829, 135, 115, 27), r"拥有数量[:：]\d{1,7}"),
        ("stock", (876, 488, 54, 29), r"\d{1,4}/[1-9]\d{0,3}"),
        ("maximum", (1086, 567, 26, 28), r"\d{1,3}"),
    ):
        value = read(box)
        if re.fullmatch(pattern, value):
            view.hits.append(Hit(value, box, 1, kind))


def detail(view):
    if view.scene in ("coffee_menu", "coffee_peak", "coffee_result", "coffee_clear"):
        balance = unique(t.text for t in view.hits if t.icon == "schedule")
        cost = unique(t.text for t in view.hits if t.icon == "coffee_cost")
        return ("空闲行程 " + balance if balance else "请核对空闲行程") + (
            (" · 每份 " if view.scene == "coffee_peak" else " · 领奖需 ") + cost if cost else ""
        )
    if view.scene in ("gift_bag", "gift_selected"):
        return gifting.detail(view)
    if view.scene == "city_events":
        points = unique(
            t.text
            for t in view.hits
            if inside(t, (1026, 40), 57, 18) and warrant.ratio(t.text)
        )
        return "空闲行程 " + points if points else "可查看万能事务"
    if view.scene == "materials_craft":
        name = unique(
            t.text
            for t in view.hits
            if inside(t, (884, 115), 55, 15)
            and re.fullmatch(r"[\u4e00-\u9fff]{2,12}", t.text)
        )
        stock = unique(
            t.text
            for t in view.hits
            if inside(t, (909, 501), 22, 14)
            and re.fullmatch(r"\d{1,6}/[1-9]\d{0,4}", t.text)
        )
        maximum = unique(t.text for t in view.hits if t.icon == "maximum")
        if name and stock and maximum:
            have, cost = map(int, stock.split("/"))
            if have // cost == int(maximum):
                return f"{name} · 材料 {stock} · 可合成 {maximum} 份"
        return (name + " · " if name else "") + "请核对材料和合成数量"
    if view.scene in ("coffee_map", "cards_map"):
        return "已定位活动地点，未快速移动"
    if view.scene == "profile_gift":
        return (gift_profile.name(view) or "可查看角色偏好") + " · 未赠礼"
    if view.scene == "gift_locked":
        return gift_profile.condition(view)
    if view.scene == "gift_grid":
        return "正在核对侧写角色，未赠礼"
    return ""


def resolve(request):
    if not isinstance(request, dict) or set(request) != {"name", "tab", "progress"}:
        raise ValueError("请选择一条有效的纪事任务。")
    name, tab, meter = (request[k] for k in ("name", "tab", "progress"))
    if not all(isinstance(s, str) for s in (name, tab, meter)) or not warrant.ratio(
        meter
    ):
        raise ValueError("纪事进度无法确认。")
    done, target = map(int, meter.split("/"))
    if done >= target:
        raise ValueError("任务已达标，无需定位。")
    routes = [
        g["Route"]
        for g in GUIDES
        if g.get("Route") in DESTINATIONS
        and g["Tab"] == tab
        and g["Task"].replace("{n}", str(target)) == name
    ]
    if len(routes) != 1:
        raise ValueError("该纪事没有已验证的入口。")
    return warrant.Mission(tab, name, meter, "进行中"), DESTINATIONS[routes[0]]


def target(view, row):
    """Match a complete row and its own button, never general action text."""
    from .flow import Manual

    if (
        view.scene != "warrant_log"
        or view.active_warrant != row.tab
        or [m for m in warrant.missions(view) if m.name == row.name] != [row]
    ):
        raise Manual("纪事任务或进度已变化，请重新检查行令")
    titles = [
        t
        for t in view.hits
        if not t.icon
        and t.score >= 0.92
        and t.text == row.name
        and ((310 < t.point[0] < 660 and 254 < t.point[1] < 523) if view.pc
             else (516 < t.point[0] < 810 and 221 < t.point[1] < 546))
    ]
    if len(titles) != 1:
        raise Manual("无法唯一确认纪事标题")
    y = titles[0].point[1]
    center = (1126, y + 17) if view.pc else (1055, y + 20)
    buttons = [
        t
        for t in view.hits
        if not t.icon
        and inside(t, center, 23, 12)
        and t.score >= 0.93
        and t.text == "前往"
    ]
    if len(buttons) > 1 or any(
        t.point[0] > 950
        and abs(t.point[1] - center[1]) < 34
        and re.search("领|购买|解锁|确认", t.text)
        for t in view.hits
    ):
        raise Manual("未确认该行的「前往」，已停止定位")
    return buttons[0].point if buttons else None


def confirm_target(runner, view, row):
    from .flow import Manual

    last = None
    for attempt in range(4):
        if attempt:
            runner.wait(0.32)
            view = runner.observe()
        if runner.last_state.mode != "ready":
            raise Manual("游戏画面已变化，已停止定位")
        point = target(view, row)
        if point and last:
            if any(abs(x - y) > 4 for x, y in zip(last, point)):
                raise Manual("列表仍在移动，请稍后重试")
            return point
        last = point
    raise Manual("未连续确认该行的「前往」，已停止定位")


def locate(runner, request):
    from .flow import Manual

    row, goal = resolve(request)
    runner.task = "locate"
    if not runner.device.foreground():
        raise Manual("请先将游戏切换到前台")
    runner.log("正在查找 · " + row.name)
    view, _ = warrant.open_warrant(runner, [row.tab])
    view = warrant.open_tab(runner, view, row.tab)
    pages = (
        (view,)
        if any(m.name == row.name for m in warrant.missions(view))
        else warrant.walk_tab(runner, view, row.tab)
    )
    for current in pages:
        if not any(m.name == row.name for m in warrant.missions(current)):
            continue
        return _go_to_row(runner, current, row, goal)
    raise Manual("没有找到所选任务，请重新检查行令")


def locate_activity(runner, kind):
    """Use only a live, unambiguous weekly shortcut. Never claim a reward here."""
    from .flow import NAMES, Manual

    runner.task = "locate"
    view, _ = warrant.open_warrant(runner, ["week"])
    view = warrant.open_tab(runner, view, "week")
    from itertools import chain

    for current in chain((view,), warrant.walk_tab(runner, view, "week")):
        for row in warrant.missions(current):
            if row.status != "进行中":
                continue
            try:
                expected, goal = resolve({"tab": row.tab, "name": row.name, "progress": row.progress})
            except ValueError:
                continue
            if goal == DESTINATIONS[kind] and expected == row:
                return _go_to_row(runner, current, row, goal)
    raise Manual(f"未找到「{NAMES[kind]}」的本周纪事入口，可在游戏中打开对应页面后单独运行")


def _go_to_row(runner, current, row, goal):
    from .flow import Manual

    point = confirm_target(runner, current, row)
    runner.device.tap(*point)
    runner.log("已点击该行「前往」，正在核对目标页面")
    # No further input, even on an unknown destination, timeout or dialog.
    arrived = runner.until(
        {goal, "gift_locked"} if goal == "profile_gift" else {goal},
        max(18, runner.timing.page_seconds),
        "未确认目标页面，请在游戏内查看，不会重复点击",
    )
    if arrived.scene == "gift_locked":
        gift_profile.stop_locked(runner, arrived, leave=True)
    if goal == "materials_craft":
        # The recipe icon and slider arrive after the title during the transition.
        for _ in range(2):
            if "可合成" in runner.last_state.amount:
                break
            runner.wait(0.45)
            if runner.observe().scene != goal or runner.last_state.mode != "ready":
                raise Manual("材料页面已变化，请手动核对配方")
    runner.log("已定位 · " + runner.last_state.summary)
    return "done"
