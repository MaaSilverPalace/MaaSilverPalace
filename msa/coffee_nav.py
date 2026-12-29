"""Navigate to the café, select a stage and exit an idle shop."""

from __future__ import annotations

import re
from itertools import combinations

from . import pc_coffee, screens, warrant
from .coffee_view import STAGES, counter, selected, shop_anchor, shop_machine
from .flow import Manual
from .warrant import inside

# Match screens.at on ordinary PC navigation. Stage and cost checks are separate.
_PC_NAV_SCORE = .90
_SHOP = "咖啡工坊"
# Full-frame OCR can drop glyphs while both tight crops read the whole name.
_SHOP_FRAGMENTS = {"".join(part) for n in (2, 3) for part in combinations(_SHOP, n)}


class ScheduleTooLow(Manual):
    """No order was started. A queue may proceed to its next task."""


def _navigation_blocked(view):
    return screens.overlay(view) or screens.free_claim_blocked(view)


def route_to_shop(runner, first, *, city_only=False, peak_reserve=None):
    """An independent visit need not have a still-open season mission."""
    from .jobs import button, stable

    pc = first.pc
    threshold = _PC_NAV_SCORE if pc else .92
    city = (300, 399) if pc else (215, 413)
    if first.scene in warrant.PAGES:
        runner.return_home(first)
        first = runner.observe()
    if first.scene == "home" and not first.in_menu:
        if not city_only and shop_anchor(first):
            return first
        runner.press(first, "menu", "菜单", scope="空闲行程" if city_only else "")
        first = runner.until(
            {"home"},
            runner.timing.page_seconds,
            "未打开游戏菜单",
            # On cold login the menu header appears before the lower row.
            check=lambda f: f.in_menu and any(
                h.text == "城中动向" and h.score >= threshold and inside(h, city, 24, 14)
                for h in f.hits
            ),
        )
    for scene, label, x, y, dest in (
        ("home", "城中动向", *city, "city_events"),
        ("city_events", "万能事务", 640, 268 if pc else 326, "city_tasks"),
        ("city_tasks", "咖啡工坊", 121 if pc else 183, 522 if pc else 566, "coffee_map"),
    ):
        if city_only and first.scene == "city_events":
            return first
        if first.scene != scene:
            continue
        allowed = None

        def item(f, scene=scene, label=label, x=x, y=y, size=first.size):
            nonlocal allowed
            if f.pc != pc or f.size != size or f.scene != scene or (scene == "home" and not f.in_menu):
                raise Manual("工坊入口已变化，没有继续点击")
            if any(not h.icon and h.score >= threshold and inside(h, (x, y), 24, 14)
                   and h.text not in label and re.fullmatch(r"[\u4e00-\u9fff]{2,}", h.text)
                   for h in f.hits):
                raise Manual(f"「{label}」位置出现其他入口，未点击")
            have = None
            if pc and peak_reserve is not None and scene == "city_events":
                from .leisure import balance, check_change

                have = balance(f)
                if have is None and allowed is not None:
                    return None
                if have is not None:
                    allowed = check_change(allowed, have)
            return have, button(f, label, x, y, 24, 14, threshold=threshold)

        # A natural tick starts a fresh pair before we evaluate the reserve.
        have, pt = stable(runner, item, same=lambda a, b: a == b, tolerance=8, blocked=_navigation_blocked)
        if have is not None and have - peak_reserve < STAGES["peak"].reward:
            # Only skip on a stable low balance. A missing value still goes
            # through the usual shop price and balance checks before a run.
            runner.return_home(first)
            required = peak_reserve + STAGES["peak"].reward
            raise ScheduleTooLow(f"当前行程 {have}，需 {required}（含预留 {peak_reserve}），未前往工坊")
        runner.wait(0)
        runner.device.tap(*pt)
        runner.log("已点击" + label)
        runner.wait(1.0)
        first = runner.until(
            {dest}, max(30, runner.timing.page_seconds), "未确认" + label + "页面"
        )
    return first


def prepare(runner, stage, *, peak_reserve=None):
    """Reach the selected stage without starting a round."""
    from .jobs import button, stable

    first = runner.observe()
    if first.scene in {"unknown", "black", "world_loading"}:
        first = runner.until({"home", "city_events", "city_tasks", "coffee_map",
                              "coffee_menu", "coffee_peak", *warrant.PAGES},
                             3, "未确认咖啡工坊入口")
    first = route_to_shop(runner, first, peak_reserve=peak_reserve)
    if first.scene == "coffee_map":

        def travel(f):
            if f.scene != "coffee_map" or any(
                re.search("消耗|领取|购买|确认", h.text) for h in f.hits
            ):
                raise Manual("请核对咖啡工坊的快速移动入口")
            if f.pc:
                return f.scene, button(f, "快速移动", 1079, 657, threshold=_PC_NAV_SCORE)
            return f.scene, button(f, "快速移动", 995, 663)

        _, pt = stable(runner, travel, tolerance=8, blocked=_navigation_blocked)
        runner.device.tap(*pt)
        runner.log("正在前往临河区 · 等待咖啡工坊招牌")
        runner.wait(2)
        first = runner.until(
            {"home", "coffee_menu", "coffee_peak"},
            80,
            "请走到咖啡工坊前",
            check=lambda view: view.scene in ("coffee_menu", "coffee_peak") or shop_anchor(view),
        )
    if first.scene == "home":
        first = _enter_shop(runner, first)

    if first.scene not in ("coffee_menu", "coffee_peak"):
        raise Manual("未定位到咖啡工坊营业页")
    destination = "coffee_peak" if stage.id == "peak" else "coffee_menu"
    if first.scene != destination:
        label, x = ("峰值营业", 383) if stage.id == "peak" else ("日常营业", 181)

        def tab(f):
            if (f.pc != first.pc or f.size != first.size or f.scene != first.scene
                    or screens.overlay(f)):
                raise Manual("工坊标签已变化")
            if f.pc:
                return label, button(f, label, 130 if label == "日常营业" else 300, 92, 95, 36,
                                     threshold=_PC_NAV_SCORE)
            return label, button(f, label, x, 92, 22, 12)

        _, pt = stable(runner, tab, tolerance=8, blocked=_navigation_blocked)
        runner.device.tap(*pt)
        first = runner.until({destination}, 12, "未确认切换到" + label)
    select_stage(runner, first, stage)


def _enter_shop(runner, first):
    from .jobs import button, stable
    from .pc_hud import PROMPT_SCORE, prompt

    def near(f):
        return bool(counter(f))

    if not near(first):

        def landmark(f):
            if f.pc != first.pc or f.size != first.size or f.scene != "home" or f.in_menu:
                raise Manual("请走近咖啡工坊")
            if hit := counter(f):
                return "counter", hit.point
            # After fast travel the label may never spawn. The machine
            # permits one approach only, never a second walk or interaction.
            if hit := shop_machine(f):
                return "machine", hit.point
            return "sign", button(f, "咖啡工坊", 559, 249, 84, 92)

        origin = None
        for step in range(2):
            # The camera can still be settling after fast travel. Re-read
            # only while the same landmark remains in view, without moving.
            kind, sign = stable(runner, landmark, same=lambda a, b: a == b, blocked=_navigation_blocked,
                                timeout_message="未连续确认咖啡工坊招牌，未继续移动")
            if kind == "counter":
                break
            if origin is not None and not (
                520 <= sign[0] <= 575
                and 156 <= sign[1] <= 177
                and 10 <= origin[1] - sign[1] <= 40
            ):
                raise Manual("工坊招牌未按预期靠近，已停止移动")
            origin = sign
            runner.log(f"正在靠近咖啡工坊 · 第 {step + 1} 段")
            runner.wait(0)
            if first.pc:
                runner.device.walk(0, -100, 430)
            else:
                runner.device.gesture(226, 569, 226, 469, 430)
            runner.wait(1.4)
            page = runner.until(
                {"home"},
                10,
                "等待咖啡工坊交互入口",
                check=lambda f, approach=kind == "sign" and step == 0 and sign[1] <= 205: (
                    near(f) or (approach and shop_anchor(f))
                ),
            )
            if near(page):
                break

    missing = "咖啡工坊柜台入口未连续显示，未进入营业页"
    reason = missing

    def blocked(f):
        if _navigation_blocked(f):
            return True
        if (f.pc != first.pc or f.size != first.size or f.in_menu
                or (not f.dark and not f.transition and f.scene not in ("home", "unknown"))):
            raise Manual("咖啡工坊附近的页面已变化，未进入营业页")
        return False

    def enter(f):
        # The interaction label can disappear again as the camera stops.
        # Discard that sample without walking or using the earlier position.
        nonlocal reason
        if f.scene != "home":
            return None
        hit = counter(f)
        for h in f.hits:
            if (h.icon or h.score < (PROMPT_SCORE if f.pc else .92) or h.text == _SHOP
                    or not re.fullmatch(r"[\u4e00-\u9fff]{2,}", h.text)):
                continue
            # A fragment can only duplicate this caption, never authorize F.
            if h.text in _SHOP_FRAGMENTS and (not hit or inside(h, hit.point, 24, 11)):
                continue
            other = prompt(f, h.text) if f.pc else inside(h, (759, 380), 64, 25)
            if other:
                raise Manual("柜台交互目标已变化，未进入营业页")
        if not hit:
            reason = missing
            return None
        reason = "咖啡工坊柜台入口位置尚未稳定，未进入营业页"
        if f.pc:
            return "F", hit.point
        return f.scene, button(f, "咖啡工坊", 759, 380, 64, 25)

    action, pt = stable(runner, enter, tolerance=8, blocked=blocked, timeout_message=lambda: reason)
    runner.wait(0)
    if action == "F":
        runner.device.interact()
    else:
        runner.device.tap(*pt)
    runner.log("已到柜台，正在读取日常营业")
    return runner.until({"coffee_menu", "coffee_peak"}, 40, "未识别咖啡工坊营业页")


def select_stage(runner, first, stage):
    from .jobs import button, stable

    # After a first clear the game selects the next title but resets the
    # scrolling list. Bring the row back into view to verify its unlock state.
    already_selected = selected(first) == stage
    if not already_selected or (stage.id != "peak" and not first.single("coffee_unlocked")
                                and any(h.icon == "coffee_best" and h.text == "暂无记录"
                                        for h in first.hits)):
        def visible(f):
            if (f.pc != first.pc or f.size != first.size
                    or f.scene != "coffee_menu" or screens.overlay(f)):
                raise Manual("请打开日常营业")
            if f.pc:
                match = pc_coffee.row(f, stage)
                return [match.point] if match else []
            return [
                h.point
                for h in f.hits
                if h.score >= 0.90
                and h.text.replace("?", "？") == stage.name
                and abs(h.point[0] - stage.menu[0]) <= 24 and 150 <= h.point[1] <= 636
            ]

        def target(f):
            hits = visible(f)
            if not hits:
                return None
            if len(hits) > 1:
                raise Manual(f"未唯一定位「{stage.name}」，未开始营业")
            return stage.id, hits[0]

        # The menu header can appear before the list. Only scroll if the
        # requested row is still absent on two frames with the same anchor.
        scroll = not first.pc and not visible(first)

        def row_or_anchor(f):
            row = target(f)
            if row or not scroll:
                return row
            return "scroll", button(f, "奶与咖的交织", 162, 302, 26, 70)

        action, pt = stable(
            runner, row_or_anchor, tolerance=8, blocked=_navigation_blocked, same=lambda a, b: a == b,
            timeout_message="当前 PC 列表未显示所选关卡，未开始营业" if first.pc else None,
        )
        if action == "scroll":
            up = stage.id in ("theory", "challenge")
            runner.device.gesture(248, 539 if up else 231, 248, 231 if up else 539, 620)
            runner.wait(1.3)
            if not already_selected:
                _, pt = stable(runner, target, tolerance=8, blocked=_navigation_blocked)
        if already_selected:
            return
        runner.device.tap(*pt)
        runner.wait(0.8)


def exit_menu(runner):
    """Close an idle order list. Never leave an in-progress order or settlement."""
    from .jobs import button, ensure, stable

    def close(f):
        if f.pc:
            if f.scene not in ("coffee_menu", "coffee_peak") or screens.overlay(f):
                raise Manual("未确认 PC 咖啡工坊关卡页")
            return "Esc", button(f, "日常营业", 130, 92, 95, 36, threshold=_PC_NAV_SCORE)
        icon = f.single("close")
        if (f.scene not in ("coffee_menu", "coffee_peak") or len(f.find("close")) > 1
                or (icon and not inside(icon, (1185, 42), 12, 10))):
            raise Manual("未确认工坊关卡页关闭按钮")
        if f.scene == "coffee_menu":
            ensure(f)
        elif any(re.search("确认|是否|取消|支付", h.text) for h in f.hits):
            raise Manual("峰值营业存在弹窗，未退出")
        return (f.scene, icon.point) if icon else None

    def leave(f):
        if f.scene != "coffee_exit":
            raise Manual("未确认退出工坊的提示")
        ensure(f)
        if f.pc:
            return f.scene, button(f, "退出", 754, 426, threshold=_PC_NAV_SCORE)
        return f.scene, button(f, "退出", 782, 443)

    action, pt = stable(runner, close, blocked=_navigation_blocked)
    if action == "Esc":
        runner.device.back()
    else:
        runner.device.tap(*pt)
    runner.wait(0.8)
    page = runner.until({"coffee_exit", "home"}, 15, "等待工坊退出提示")
    if page.scene == "coffee_exit":
        _, pt = stable(runner, leave)
        runner.device.tap(*pt)
        runner.wait(1)
        runner.until({"home"}, 60, "等待返回城市")
    runner.log("已离开咖啡工坊")
