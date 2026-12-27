"""Select and revalidate a planned stage, navigate to its gate and follow its reward."""

from __future__ import annotations

import re
from dataclasses import replace
from itertools import count, pairwise

from . import screens as s
from .combat import check_stage_labels, line, read
from .dungeons import GROUP_BY_NAME, GROUPS, card_controls, catalogue, energy_cost
from .flow import GUIDE_PAGES, Manual
from .probes import world_controls_absent
from .states import State, identify
from .ui_stability import near, stable_pair
from .vision import as_bgr

REPEAT_GATE_SECONDS = 5
REWARD_POLL = 0.4


def training(runner):
    page = runner.open_page("guide", "待办事项", GUIDE_PAGES)
    if page.scene != "training" and not page.single("training"):
        page = runner.until(
            GUIDE_PAGES,
            runner.timing.page_seconds,
            "等待历练入口超时",
            check=lambda v: v.scene == "training" or v.single("training"),
            transition="待办事项",
        )
    if page.scene != "training":
        runner.press(page, "training", "历练")
        page = runner.until(
            {"training"},
            runner.timing.page_seconds,
            "未进入历练目录",
            check=lambda v: bool(
                s.energy(v) and sum(bool(v.single(key)) for key in GROUPS) >= 4
            ),
            transition="历练目录",
        )
    return page


def wait_for(runner, keys, seconds=15, *, check=None, transient=()):
    end = runner.clock() + seconds
    stop = end + min(2 * seconds, 120)
    progress = 0
    while runner.clock() < end:
        runner.wait(0.35)
        view = read(runner)
        state = runner.last_state
        if state.key in keys and (not check or check(view)):
            return view
        if state.key == "world_loading" and state.progress and seconds >= 25:
            percent = float(state.progress.rstrip("%"))
            if progress < percent <= 100:
                progress = percent
                end = min(stop, runner.clock() + seconds)
        if state.mode == "manual" and state.key not in ("battle_stage", "battle_map", *transient):
            raise Manual(state.summary + "，已停止")
    raise Manual(f"未核实目标页面，已停止 · {runner.last_state.summary}")


def _tap_charge(view, which):
    if which in (s.defeat, s.weekly_exit):
        # The defeat selectors verify the native hint and weekly retry price
        # at their own locations. A second occurrence still blocks the exit.
        expected = {"提示"}
        if which is s.weekly_exit:
            expected.add("消耗:60")
        other = []
        for h in view.hits:
            text = h.text.replace("：", ":")
            if not h.icon and text in expected:
                expected.remove(text)
            else:
                other.append(h)
        return s.unexpected_charge(replace(view, hits=other))
    return s.unexpected_charge(view, allow_cost=view.scene == "battle_stage")


def stable_tap(runner, first, which, label, *, settling=None, settle_until=None):
    def checked(view):
        if view.pc != first.pc or view.size != s.BASE or s.overlay(view) or _tap_charge(view, which):
            raise Manual("未确认" + label + "，没有点击")
        if view.dark or view.transition:
            return None
        return which(view)

    a = checked(first)
    if which is s.squad_button and first.pc and a and settling is None:
        # The title can vanish between the initial panel and the final lineup.
        # A missing title invalidates the pair, even when both buttons stay put.
        settling = s.pc_squad_loading
    if which is open_gate and settling is None:
        settling = _gate_settling
    # Only an explicitly recognised settling state may extend the read window.
    # The tap itself is never retried.
    for attempt in count():
        runner.wait(0.22)
        view = read(runner)
        b = checked(view)
        if a and b and near(a.point, b.point, 8):
            runner.wait(0)
            if which is open_gate and getattr(runner.device, "is_pc", False) is True:
                runner.device.interact()
            else:
                runner.device.tap(*b.point)
            runner.log(("已按 F " if which is open_gate and view.pc else "已点击") + label)
            runner.wait(1.45)
            return True
        if not settling or not (view.dark or view.transition or settling(view)):
            break
        if settle_until is None:
            if attempt >= 8:
                break
        elif runner.clock() >= settle_until:
            return False
        if not attempt:
            runner.log(label + "尚未稳定，等待连续两帧确认")
        a = b
    raise Manual("未确认" + label + "，没有点击")


def card(view, name):
    """Join a single title, cost and button within the same catalogue card."""
    group = GROUP_BY_NAME[name]
    if view.scene != "training" or view.transition or view.guard or s.overlay(view):
        return None
    listing = catalogue(view)
    if listing.group != group or not any(
        stage.name == name and stage.cost == energy_cost(name) and stage.entry == "前往"
        for stage in listing.stages
    ):
        return None
    titles = [
        h
        for h in view.hits
        if not h.icon
        and h.score >= 0.87
        and h.text == name
        and h.point[0] > 294
        and 155 < h.point[1] < 575
    ]
    if len(titles) != 1:
        return None
    x, y = titles[0].point
    cx, cy, bx, by = card_controls(view, GROUPS[group]["layout"], x, y)
    if by > 630 or not s.at(view, str(energy_cost(name)), cx, cy, 36, 18, 0.83):
        return None
    return s.at(view, "前往", bx, by, 45, 22, 0.92)


def _scroll_titles(page, order):
    return sorted(
        (order.index(h.text), h.point)
        for h in page.hits if not h.icon and h.score >= .87 and h.text in order
        and h.point[0] > 294 and 155 < h.point[1] < 575
    )


def _scroll_direction(page, name):
    """Use catalogue order only to scroll. A tap still needs the exact card."""
    key = GROUP_BY_NAME[name]
    group = GROUPS[key]
    axis = group.get("scroll")
    if (
        not axis or page.size != s.BASE or page.dark or page.guard or page.transition
        or s.overlay(page) or identify(page).key != key
    ):
        return 0
    order = tuple(group["stages"])
    index = order.index(name)
    titles = _scroll_titles(page, order)
    visible = [i for i, _ in titles]
    if not visible or len(set(visible)) != len(visible):
        return 0
    if axis == "x" and any(a[0] >= b[0] for (_, a), (_, b) in pairwise(titles)):
        return 0
    if index < visible[0]:
        return -1
    if index > visible[-1]:
        return 1
    # At the left clip the title can still be legible, but a card body
    # starts roughly 50 px before its title centre in the PC strip.
    if page.pc and axis == "x" and index == visible[0] and titles[0][1][0] < 390:
        return -1
    if index == visible[-1]:
        # A clipped card can show the title before its price or button.
        cx, _, _, by = card_controls(page, group["layout"], *titles[-1][1])
        # PC cards use the smaller centred panel (90 vs 114 px to grid controls).
        right, bottom = (1100, 576) if page.pc else (1210, 630)
        if (axis == "x" and cx > right) or (axis == "y" and by > bottom):
            return 1
    return 0


def _pc_card_shift(previous, current, direction):
    """Measure motion relative to the requested direction in normalized pixels."""
    common = previous.keys() & current.keys()
    if not common:
        # A large scroll can replace the entire window in one motion.
        if min(k * direction for k in current) > max(k * direction for k in previous):
            return None
        raise Manual("目录标题顺序与滚动方向冲突，已停止")
    if all(near(previous[k], current[k], 8) for k in common):
        if previous.keys() == current.keys():
            return 0
        raise Manual("目录标题有缺失，无法确认是否移动，已停止")
    offsets = [(previous[k][0] - current[k][0]) * direction for k in common]
    if min(offsets) <= 8 or max(offsets) - min(offsets) > 16:
        raise Manual("目录位移不一致或方向相反，已停止")
    return round(sum(offsets) / len(offsets))


def _pc_scroll_preview(runner, name, title_y):
    """Only the first observation after a drag can use the catalogue header strip."""
    from .probes import native_frame, regions_still
    from .vision import Hit, View, transition_card

    image = runner.device.screenshot()
    # Coasting can outlast a short drag. Spend a few cheap captures on the
    # title row only, never use pixel similarity as one of the two OCR reads.
    strip = ((340, title_y - 10, 1100, title_y + 10),)
    deadline = runner.clock() + .75
    for _ in range(6):
        if not native_frame(image) or runner.clock() >= deadline:
            break
        runner.wait(.06)
        previous, image = image, runner.device.screenshot()
        if regions_still(previous, image, strip):
            break
    if (native_frame(image) and not transition_card(image)
            and getattr(runner.vision, "pc", False) is True):
        from maa.pipeline import JOCR, JRecognitionType

        # Includes the guide header, two sidebar groups and the moving title
        # row. The travel buttons below the strip require a full fresh read.
        rows = runner.vision.recognize(
            JRecognitionType.OCR, JOCR(roi=(0, 0, s.BASE[0], 380), threshold=.5), as_bgr(image)
        )
        hits = [Hit(re.sub(r"\s+", "", h.text), tuple(h.box), h.score) for h in rows]
        preview = View(image.size, hits, pc=True)
        # A clipped last title can be visible with its price still outside
        # the panel. It can only support another scroll, never a selection.
        if _scroll_direction(preview, name) and not card(preview, name):
            return preview
    # An in-range target or incomplete header goes through normal recognition
    # on this very frame. Never turn a partial read into a tap target.
    return read(runner, image)


def _find_pc_horizontal_card(runner, page, name, order):
    """Track the scrolling strip by title positions, including partial-card moves."""
    group = GROUP_BY_NAME[name]
    diagnostic = getattr(runner, "pc_scroll_mode", None)
    mode = diagnostic or "auto"
    previous = {}
    heading = 0
    corrected = False

    def log_positions(label, titles):
        if diagnostic:
            positions = "、".join(f"{order[k]} x={point[0]}" for k, point in titles.items())
            runner.log(f"{label} · {positions}")

    def observe(index):
        view = page if index == 0 else read(runner)
        if view.size != s.BASE or view.guard or s.overlay(view):
            raise Manual("历练目录发生变化，未滑动")
        if view.transition or view.dark or identify(view).key == "unknown":
            return None
        if not view.pc or identify(view).key != group:
            raise Manual("已离开目标历练目录，未滑动")
        if card(view, name):
            return 0, dict(_scroll_titles(view, order)), view
        direction = _scroll_direction(view, name)
        if direction:
            return direction, dict(_scroll_titles(view, order)), view

    def settled(a, b):
        return (a[0] == b[0] and a[1].keys() == b[1].keys()
                and all(near(point, b[1][key], 8) for key, point in a[1].items()))

    # Wheel movement can be smaller than one card. Every subsequent
    # action requires a fresh pair and measured progress.
    limit = 2 * len(order)
    for step in range(limit + 1):
        if card(page, name):
            if previous and diagnostic:
                log_positions("移动后", dict(_scroll_titles(page, order)))
            return page
        # Only observation zero can be a preview. The latest matching frame
        # must always pass full-page recognition before any further movement.
        pair = stable_pair(runner.wait, observe, settled, interval=.06)
        if not pair:
            raise Manual(f"未能稳定核对「{name}」所在目录，未点击")
        direction, current, page = pair[1]
        if not direction:
            log_positions("移动后", current)
            return page
        if previous:
            log_positions("移动后", current)
            shifted = _pc_card_shift(previous, current, heading)
            if shifted == 0:
                raise Manual("目录位置未变化，已停止操作")
            elif direction != heading:
                if corrected:
                    raise Manual("目录再次越过目标，已停止操作")
                corrected = True
                runner.log("目录已越过目标，反向微调")
            elif diagnostic and shifted is not None:
                runner.log(f"已核实目录移动 {shifted} 像素")
        if step == limit:
            break
        previous, heading = current, direction
        log_positions("移动前", current)
        runner.wait(0)
        first, last = min(current), max(current)
        edge = last if direction > 0 else first
        gap = abs(order.index(name) - edge)
        pitch = (round((current[last][0] - current[first][0]) / (last - first))
                 if first != last else 188)
        if not 150 <= pitch <= 225:
            raise Manual("目录卡片间距异常，已停止移动")
        # Eight native detents moved the strip 48–51 px. Project only to
        # choose a gesture. Selection always needs the actual card and cost.
        boundary = 996 if direction > 0 else 398
        remaining = gap * pitch + direction * (current[edge][0] - boundary)
        fine = gap == 0 or (gap == 1 and 0 < remaining <= 58)
        if mode == "wheel" or (mode == "auto" and fine):
            # Hover over the body of the central visible card, away from
            # the price and travel button. A wheel event never clicks.
            x, y = min(current.values(), key=lambda p: abs(p[0] + 39 - 732))
            _, _, bx, by = card_controls(page, "vertical", x, y)
            if not (380 <= bx <= 1080 and 310 <= by - 200 <= 410):
                raise Manual("未确认历练卡片中部，未滚动")
            runner.device.wheel_pc_cards(bx, by - 200, direction)
            action = (f"系统竖向滚轮 {-120 * direction:+d} × 8 · 已核实悬停 ({bx}, {by - 200})"
                      if diagnostic else "滚轮微调")
        else:
            # A long flick keeps its release velocity. Near the target use
            # the measured card spacing for a slower, bounded correction.
            flick = not corrected and gap > 1
            distance = 640
            if not flick:
                distance = pitch if corrected or not gap else round(1.7 * pitch)
            runner.device.scroll_pc_cards(direction, distance, flick=flick)
            action = "加速滑动" if flick else "短距微调"
            if diagnostic:
                action += f" {distance} 像素"
        runner.log(f"{GROUPS[group]['label']} · {action} · 查找「{name}」")
        title_y = sorted(point[1] for point in current.values())[len(current) // 2]
        page = _pc_scroll_preview(runner, name, title_y)
    raise Manual(f"滑动目录后仍未确认「{name}」，未点击")


def _find_card(runner, page, name):
    group = GROUP_BY_NAME[name]
    spec = GROUPS[group]
    order = tuple(spec["stages"])
    if page.pc and spec.get("scroll") == "x":
        return _find_pc_horizontal_card(runner, page, name, order)
    previous_edge = None
    direction = _scroll_direction(page, name)
    while direction and not card(page, name):
        # Missing OCR hits alone must never count as progress through the list.
        window = _scroll_titles(page, order)
        edge = window[-1 if direction > 0 else 0][0]
        if previous_edge is not None and (edge - previous_edge) * direction <= 0:
            break
        previous_edge = edge
        runner.wait(.25)
        fresh = read(runner)
        if fresh.pc != page.pc:
            raise Manual("历练目录平台变化，未滑动")
        if card(fresh, name):
            return fresh
        current = _scroll_titles(fresh, order)
        if (_scroll_direction(fresh, name) != direction
                or len(current) != len(window)
                or any(i != j or abs(x - u) > 8 or abs(y - v) > 8
                       for (i, (x, y)), (j, (u, v)) in zip(window, current))):
            raise Manual("历练目录仍在变化，未滑动")
        runner.wait(0)
        if spec["scroll"] == "x":
            start, end = (1000, 508) if direction > 0 else (508, 1000)
            runner.device.gesture(start, 355, end, 355, 600)
        elif direction > 0:
            runner.device.scroll_training(fresh.size)
        else:
            runner.device.gesture(704, 340, 704, 553, 400)
        runner.log(f"已滑动{spec['label']}目录，查找「{name}」")
        runner.wait(1.2)
        page = wait_for(runner, {group})
        if page.pc != fresh.pc:
            raise Manual("历练目录平台变化，未点击")
        if _scroll_direction(page, name) != direction:
            break
    return page


def select_stage(runner, page, name):
    group = GROUP_BY_NAME[name]
    if identify(page).key != group:
        runner.press(page, group, GROUPS[group]["label"])
        page = wait_for(runner, {group})
    spec = GROUPS[group]
    if not card(page, name):
        if not page.pc and not _scroll_titles(page, (name,)):
            runner.wait(0.52)
            page = read(runner)
        page = _find_card(runner, page, name)

    anchors = _scroll_titles(page, (name,))
    anchor = anchors[0][1] if len(anchors) == 1 else None

    def target(view):
        # Check for replaced or competing labels before accepting either
        # frame. catalogue() treats duplicate or merged prices as missing.
        nonlocal anchor
        titles = _scroll_titles(view, (name,))
        if len(titles) == 1:
            anchor = titles[0][1]
        if anchor and view.scene == "training":
            cx, cy, bx, by = card_controls(view, spec["layout"], *anchor)
            for h in view.hits:
                if h.icon or h.score < .78:
                    continue
                if h.text in GROUP_BY_NAME and h.text != name and near(h.point, anchor, 16):
                    raise Manual("历练卡片标题变化，未点击")
                if h.text in ("未解锁", "暂未开放", "未开放") and (
                        abs(h.point[0] - bx) < 45 and abs(h.point[1] - by) < 22):
                    raise Manual(f"「{name}」入口不可用，未点击")
                price = re.fullmatch(r"(\d{1,3})(前往)?", h.text)
                if not price or int(price[1]) == energy_cost(name):
                    continue
                x, tolerance = ((cx + bx) // 2, 17) if price[2] else (cx, 36)
                if abs(h.point[0] - x) < tolerance and abs(h.point[1] - cy) < 18:
                    raise Manual(f"「{name}」标价变化，未点击")
        return card(view, name)

    def settling(view):
        # A missing grid button or a final snap of the sliding list requires
        # a fresh pair. Discard the previous position while the card moves.
        if view.transition or view.scene == "unknown":
            return True
        listing = catalogue(view)
        return (view.scene == "training" and listing.group in ("", group)
                and not any(h.text in GROUP_BY_NAME and GROUP_BY_NAME[h.text] != group
                            and h.score >= .78 and h.point[0] > 294 and 155 < h.point[1] < 575
                            for h in view.hits if not h.icon)
                and all(stage.cost in (None, energy_cost(name)) and stage.entry in ("前往", "待确认")
                        for stage in listing.stages if stage.name == name))

    if not settling(page):
        raise Manual(f"「{name}」目录或标价变化，未点击")
    if not anchor and identify(page).key == group and _scroll_direction(page, name):
        raise Manual(f"未确认{name} · 前往，没有点击")
    stable_tap(runner, page, target, name + " · 前往", settling=settling)
    return wait_for(runner, {"battle_map", "battle_stage"}, 22)


def _map_action(view, name):
    # map_target validates the price under the title. A second price over
    # the map may belong to a confirmation even when both amounts agree.
    prices = [h for h in view.hits if not h.icon and h.score >= .88
              and re.fullmatch(r"消耗精力[:：×xX]?\d+", h.text)]
    if len(prices) > 1 or s.unexpected_charge(view):
        raise Manual("副本地图出现额外消耗或确认提示，没有点击")
    return s.map_action(view, name)


def travel_to(runner, view, name):
    action = _map_action(view, name)
    if not action:
        raise Manual(f"地图未匹配「{name}」及标价，未移动")
    if action.text != "快速移动":
        raise Manual(f"「{name}」没有快速移动，请靠近目标沙漏或在该副本难度页重新运行")

    def settling(v):
        return s.map_target(v, name) and not any(
            h.text in ("追踪", "取消追踪", "前往") for h in v.hits
        )

    def same(v):
        hit = _map_action(v, name)
        return hit if hit and hit.text == action.text and settling(v) else None

    stable_tap(runner, view, same, name + " · 快速移动", settling=settling)
    runner.report(State("battle_travel", "等待到达" + name, "wait"))
    wait_for(runner, {"home"}, 55)
    from .route import seek_gate

    return seek_gate(runner, name, after_travel=True)


def _gate_settling(view):
    """Once a gate prompt appears, wait in place through brief HUD gaps."""
    return (not view.in_menu and identify(view).key in ("home", "unknown")
            and not any(h.text in ("对话", "领取奖励", "咖啡工坊", "解锁训练")
                        for h in view.hits))


def open_gate(view):
    if (identify(view).key != "home" or not view.single("menu") or s.overlay(view)
            or s.unexpected_charge(view)
            or any(h.text in ("对话", "领取奖励", "咖啡工坊", "解锁训练") for h in view.hits)):
        return None
    if view.pc:
        from .pc_hud import interaction

        return interaction(view, "开启历练")
    return s.at(view, "开启历练", 756, 379, 14, 9, 0.95)


def gate_step(runner, image, view):
    if (identify(view).key != "home" or s.overlay(view) or not view.single("menu")
            or s.unexpected_charge(view)):
        return None
    if open_gate(view):
        return "gate"
    for name, box1, box2 in (
        ("far", (522, 229, 590, 249), (523, 250, 589, 270)),
        ("near", (491, 193, 571, 216), (490, 217, 570, 240)),
    ):
        if (
            line(runner.vision, image, box1) == "实战锻炼"
            and line(runner.vision, image, box2) == "日常筹备"
        ):
            return name
    return None


def world_motion(device, x, y, xx, yy, ms):
    """Only called after two matching world observations, never for UI scrolling."""
    if getattr(device, "is_pc", False) is not True:
        device.gesture(x, y, xx, yy, ms)
    elif (x, y) == (225, 570):
        device.walk(xx - x, yy - y, ms)
    else:
        device.turn(xx - x, yy - y, ms)


def approach(runner):
    # Only the two calibrated camera positions immediately after fast travel.
    # Never replay a movement if the next landmark is missing.
    steps = {"far": (225, 460, 400), "near": (218, 460, 465)}
    allowed = set(steps)
    for _ in range(3):
        previous = None
        for _ in range(5):
            runner.wait(0.38)
            img = runner.device.screenshot()
            view = runner.vision.read(img)
            key = gate_step(runner, img, view)
            if key and previous == key:
                break
            previous = key
        else:
            raise Manual("未定位到实战锻炼沙漏，请手动靠近")
        if key == "gate":
            stable_tap(runner, view, open_gate, "开启历练")
            return wait_for(runner, {"battle_stage"})
        if key not in allowed:
            break
        runner.report(State("battle_gate", "正在靠近实战锻炼沙漏", "wait"))
        runner.wait(0)
        world_motion(runner.device, 225, 570, *steps[key])
        allowed = {"near"} if key == "far" else set()
        runner.wait(0.7)
    raise Manual("沙漏位置未按预期变化，已停止移动")


def _after_exit(runner, view):
    if identify(view).key in ("unknown", "black", "world_loading", "battle_success"):
        # The previous round already submitted its one exit tap.
        return wait_for(
            runner, {"home", "menu", "battle_stage", *GUIDE_PAGES, "growth", *GROUPS}, 25,
            transient=("battle_success",),
        )
    return view


def pc_reopen_in_place(runner, view, target):
    """After a verified exit, try the same local gate without walking or turning."""
    if (getattr(runner.device, "is_pc", False) is not True or not view.pc
            or target != runner.battle_name or getattr(runner, "expected_name", target) != target
            or target not in GROUP_BY_NAME or energy_cost(target) != 30):
        raise Manual("原地续战目标不符，未按 F")
    if view.guard or s.overlay(view):
        raise Manual("返回原地时出现弹窗，未继续挑战")
    if identify(view).key != "home":
        return view

    def observe(index):
        nonlocal view
        if index:
            view = read(runner)
        if s.overlay(view) or s.unexpected_charge(view) or view.in_menu or view.size != s.BASE:
            raise Manual("原地入口页面已变化，未按 F")
        if view.dark or view.transition or view.scene == "unknown":
            return None
        if not view.pc or identify(view).key != "home":
            raise Manual("已离开原地入口，未按 F")
        if any(not h.icon and h.score >= .82 and h.text in GROUP_BY_NAME
               and h.text != target and 300 <= h.point[0] < 1040 and 55 <= h.point[1] < 395
               for h in view.hits):
            raise Manual("附近显示其他副本名称，未按 F")
        if not any(h.text == "解锁训练" for h in view.hits) and (gate := open_gate(view)):
            return gate.point

    pair = stable_pair(runner.wait, observe, lambda a, b: near(a, b, 8), interval=.22)
    if not pair:
        runner.log(f"原地未确认稳定的「开启历练」，从目录前往「{target}」")
        return _after_exit(runner, view)

    def ready(page):
        if (not page.pc or page.guard or s.overlay(page)
                or s.stage_name(page) not in ("", target)):
            raise Manual(f"原地入口与「{target}」不符，未进入历练")
        return bool(page.unlocked_tier and s.energy(page) and s.entrance(page, s.tier(page), target))

    runner.wait(0)
    runner.device.interact()
    runner.log(f"同关连刷 · 已按 F 原地开启历练，核对「{target}」难度页")
    return wait_for(runner, {"battle_stage"}, 22, check=ready)


def navigation_start(runner, target):
    """Only a verified same-stage return may bypass planned catalogue navigation."""
    returned = getattr(runner, "pc_returned_stage", "")
    if returned:
        runner.pc_returned_stage = ""
    view = read(runner)
    planned = getattr(runner, "expected_name", None) == target
    # Black and loading frames have no platform metadata. Keep a pending
    # same-stage return through the transition, never through an input.
    pc = getattr(runner.device, "is_pc", False) is True
    if planned and pc and identify(view).key in ("unknown", "black", "world_loading"):
        # The world legends can fade between the entry and navigation reads.
        # Never hand a blank frame to the difficulty selector.
        view = wait_for(runner, {"home", "menu", "battle_map", "battle_stage",
                                 *GUIDE_PAGES, "growth", *GROUPS}, 10)
    if returned and planned and returned == target and view.pc:
        view = pc_reopen_in_place(runner, view, target)
    if planned and not view.pc and runner.round_number > 1 and not runner.repeat_stage:
        view = _after_exit(runner, view)
    exited = other_stage(runner, view, target)
    if exited:
        return exited, False
    if planned and not runner.repeat_stage and view.scene == "home":
        runner.log(f"按计划从历练目录前往「{target}」")
    return view, not planned


def repeat_at_gate(runner, view):
    """Keep the local gate unless the PC post-battle check opened the catalogue."""
    if not getattr(runner, "repeat_stage", False):
        return False
    if (
        view.pc and getattr(runner.device, "is_pc", False) is True
        and runner.round_number > 1 and runner.task == "battle"
        and getattr(runner, "expected_name", None) == runner.battle_name
        and view.scene == "training" and not view.guard and not view.transition
        and not s.overlay(view) and s.energy(view)
    ):
        # The gate can be behind the camera after a win. Reuse the directory
        # we just read instead of leaving it to walk towards an invisible gate.
        # The normal route checks the named card, cost, travel action and tier.
        runner.log(f"同关连刷 · 从核账后的历练目录重新定位「{runner.battle_name}」")
        return False
    return True


def _menu_close(page):
    button = page.single("close")
    if (
        identify(page).key == "menu"
        and page.in_menu
        and not s.overlay(page)
        and button
        and abs(button.point[0] - 1185) <= 12
        and abs(button.point[1] - 42) <= 10
    ):
        return button
    return None


def _reopen_in_place(runner, view):
    """Return from the Android result screen without moving the character."""
    # A late or flickering prompt shares one deadline, starting on the world HUD.
    def settling(page):
        return not page.pc and not page.transition and _gate_settling(page)

    if not settling(view):
        raise Manual("未确认原地历练入口，未移动")
    runner.log(f"同关连刷 · 原地等待「开启历练」最多 {REPEAT_GATE_SECONDS} 秒")
    opened = stable_tap(
        runner, view, open_gate, "开启历练", settling=settling,
        settle_until=runner.clock() + REPEAT_GATE_SECONDS,
    )
    if not opened:
        fresh = read(runner)
        if (fresh.scene == "home" and fresh.single("menu")
                and settling(fresh) and not s.overlay(fresh)):
            return fresh
        raise Manual("未确认原地历练入口，未移动")
    return wait_for(runner, {"battle_stage"}, 22)


def local_stage(runner, view, target, *, pc=None):
    """Reuse the last cleared gate or return to the catalogue for a verified plan."""
    from .route import seek_gate

    view = _after_exit(runner, view)
    use_pc = view.pc if pc is None else pc
    can_redirect = not use_pc and getattr(runner, "expected_name", None) == target
    if view.scene in GUIDE_PAGES:
        if can_redirect:
            return view
        runner.return_home(view)
        view = wait_for(runner, {"home", "menu"}, 8)
    if view.scene == "home" and view.in_menu and use_pc:
        if not view.pc:
            raise Manual("PC 菜单已变化，未按 Esc")
        fresh = read(runner)
        if not fresh.pc or not fresh.in_menu or s.overlay(fresh):
            raise Manual("PC 菜单已变化，未按 Esc")
        runner.device.back()
        view = wait_for(runner, {"home"}, 10)
    elif view.scene == "home" and view.in_menu:
        if not _menu_close(view):
            view = wait_for(runner, {"menu"}, 6, check=_menu_close)
        stable_tap(runner, view, _menu_close, "关闭游戏菜单")
        view = wait_for(runner, {"home"}, 10)
    if view.scene == "home":
        view = seek_gate(runner, target) if use_pc else _reopen_in_place(runner, view)
    if can_redirect:
        if view.scene == "home":
            runner.log(f"未等到稳定的「开启历练」，从目录重新前往「{target}」")
            return view
        if exited := other_stage(runner, view, target, from_repeat=True):
            return exited
    if view.scene != "battle_stage" or s.stage_name(view) != target:
        raise Manual(f"未核实原地「{target}」入口，未重新传送")
    runner.log(f"同关连刷 · 沿用「{target}」入口")
    return view


def other_stage(runner, view, target, *, from_repeat=False):
    """A previous run may leave a difficulty page or a map open across queues."""
    if (view.transition or s.overlay(view)
            or getattr(runner, "expected_name", None) != target
            or (getattr(runner, "repeat_stage", False) and not from_repeat)
            or target not in GROUP_BY_NAME):
        return None
    if view.scene == "battle_stage" and (name := s.stage_name(view)) and name != target:
        level = s.tier(view)
        if not view.pc and not s.stage_price(view):
            # A title may precede the price. close_difficulty still requires
            # two complete, matching views of this exact stage and tier.
            runner.wait(.35)
        elif not s.entrance(view, level, name):
            return None
        runner.log(f"从「{name}」难度页退出，按计划定位「{target}」")
        return close_difficulty(runner, name, level)
    if view.scene == "battle_map" and (name := s.map_name(view)) and name != target:
        runner.log(f"从「{name}」地图退出，按计划定位「{target}」")
        return close_map(runner, view)
    return None


def close_map(runner, view):
    """Return to the catalogue without selecting travel or tracking."""
    name = s.map_name(view)
    if (view.scene != "battle_map" or s.overlay(view)
            or not (action := _map_action(view, name))):
        raise Manual("未核实当前副本地图，未退出")
    runner.wait(.25)
    fresh = read(runner)
    if (fresh.pc != view.pc or fresh.transition or fresh.scene != "battle_map" or s.overlay(fresh)
            or not (current := _map_action(fresh, name))
            or current.text != action.text
            or max(abs(a - b) for a, b in zip(action.point, current.point)) > 6):
        raise Manual("副本地图已变化，未退出")
    runner.wait(0)
    runner.device.back()
    runner.wait(.8)
    return wait_for(runner, {"home", "menu", "training", "growth", *GROUPS}, 15)


def open_local_gate(runner, view, target):
    """Tap the nearby gate prompt and leave another stage's difficulty page if shown."""
    stable_tap(runner, view, open_gate, "开启历练")
    view = wait_for(runner, {"battle_stage"})
    if s.stage_name(view) and s.stage_name(view) != target:
        runner.log(
            "附近入口为「"
            + s.stage_name(view)
            + "」，返回目录查找「"
            + target
            + "」"
        )
        view = close_difficulty(runner, s.stage_name(view), s.tier(view))
    return view


def locate_training(runner, target, settings=None):
    """Open the training catalogue, check the budget and select the target card."""
    page = training(runner)
    if settings and s.energy(page) and not s.overlay(page):
        from . import energy

        have = s.energy(page)
        remaining = getattr(runner, "battle_budget", energy.budget(settings))
        current = energy.balance(have)
        if not energy.choose(
            settings, current, remaining, energy_cost(target) == 60
        ) and not energy.may_restore(runner, settings, current, remaining):
            # Avoid travelling when we already know there's no playable round.
            runner.wait(0.25)
            fresh = read(runner)
            if (
                fresh.scene != "training"
                or s.overlay(fresh)
                or s.energy(fresh) != have
            ):
                raise Manual("精力读数变化，尚未前往历练")
            raise energy.Insufficient(
                f"精力 {have} · 预留 {settings.reserve} · 不足一局，未前往"
            )
    return select_stage(runner, page, target)


def select_tier(runner, view, target, tier):
    """Verify the target stage's tier and switch to it when permitted."""
    if type(tier) is not int or tier not in range(7):
        raise Manual("阶数无效，未进入历练")

    # On arrival the difficulty title can precede the price and lock icons.
    # Recheck that same page before considering any difficulty selection.
    if (not view.pc and view.scene == "battle_stage" and s.stage_name(view) == target
            and not view.unlocked_tier and not s.stage_price(view) and not s.overlay(view)):
        initial = s.tier(view)
        runner.wait(.35)
        view = read(runner)
        if s.tier(view) != initial or s.overlay(view):
            raise Manual("难度页正在变化，未进入历练")

    def level_of(page):
        if s.stage_name(page) != target:
            raise Manual(
                f"计划为「{target}」，当前副本「{s.stage_name(page) or '未识别'}」，未进入"
            )
        if page.scene != "battle_stage" or not page.unlocked_tier:
            raise Manual("难度页未稳定，未确认最高已解锁阶数")
        check_stage_labels(page, target, s.tier(page), energy_cost(target))
        if tier > page.unlocked_tier:
            raise Manual(f"{s.TIERS[tier]}尚未解锁，未进入其他难度")
        return tier or page.unlocked_tier

    level = level_of(view)
    name = s.TIERS[level]
    if s.tier(view) != name:

        def choice(page):
            if level_of(page) == level and s.tier(page) == s.tier(view):
                return s.at(
                    page,
                    re.escape(target) + r"·?" + name,
                    107 if page.pc else 173,
                    s.tier_row(target, level, pc=page.pc),
                    38,
                    14,
                    0.81,
                )
            return None

        stable_tap(runner, view, choice, name)

        # The game may render the old difficulty for multiple frames after
        # accepting the change. Never re-tap or accept a different target.
        def switched(page):
            if s.stage_name(page) != target or s.overlay(page):
                raise Manual("切换阶数时副本或页面发生变化，未进本")
            return (
                s.tier(page) == name
                and page.unlocked_tier
                and s.entrance(page, name, target)
            )

        view = wait_for(runner, {"battle_stage"}, check=switched)
    if level_of(view) != level or not s.entrance(view, name, target):
        raise Manual(f"未确认{target}{name}，未进入历练")
    runner.battle_tier = name
    runner.log(f"{target} · 最高已解锁{s.TIERS[view.unlocked_tier]} · 选择{name}")
    return view, name


def locate(runner, tier=0, *, settings=None):
    if getattr(runner, "pipeline_navigation", None) is not None:
        from .pipeline.handlers_battle import _run_nav_locate

        return _run_nav_locate(*runner.pipeline_navigation, tier=tier, settings=settings)

    from .route import landmark, seek_gate

    target = runner.battle_name
    view, allow_nearby = navigation_start(runner, target)
    if repeat_at_gate(runner, view):
        view = local_stage(runner, view, target)
    elif (
        view.scene == "home"
        and allow_nearby
        and not open_gate(view)
        and view.single("menu")
        and not s.overlay(view)
        and landmark(view, target)
    ):
        runner.log("已在历练入口附近，靠近后打开难度页核对副本")
        view = seek_gate(runner, target)
    elif allow_nearby and view.scene == "home" and open_gate(view):
        view = open_local_gate(runner, view, target)
    if view.scene in GUIDE_PAGES or view.scene == "home":
        view = locate_training(runner, target, settings)
    if view.scene == "battle_map":
        view = travel_to(runner, view, target)
    view, name = select_tier(runner, view, target, tier)
    return f"已定位{target}{name} · {s.energy(view)} · 尚未进入"

def close_difficulty(runner, stage=None, tier=None):
    name = stage or runner.battle_name
    selected = tier or runner.battle_tier
    first = read(runner)

    def exit_control(index):
        page = read(runner) if index else first
        if page.pc != first.pc or page.size != s.BASE or s.overlay(page):
            raise Manual("副本页面发生变化，未退出")
        if page.dark or page.transition:
            return None
        if page.scene not in ("battle_stage", "unknown"):
            raise Manual("副本页面发生变化，未退出")
        check_stage_labels(page, name, selected, energy_cost(name), "未退出")
        control = s.entrance(page, selected, name)
        if page.scene != "battle_stage" or not control:
            return None
        if page.pc:
            return control.point
        close = page.single("close")
        if close:
            if abs(close.point[0] - 1185) > 12 or abs(close.point[1] - 42) > 10:
                raise Manual("难度页关闭图标位置不符，未退出")
            return close.point

    pair = stable_pair(runner.wait, exit_control, lambda a, b: near(a, b, 6))
    if not pair:
        raise Manual("未能再次确认副本和难度，未退出")
    runner.wait(0)
    if first.pc:
        # Escape does not depend on the user's close-button template.
        runner.device.back()
        runner.wait(.8)
    else:
        runner.device.tap(*pair[1])
        runner.log("已点击关闭" + name + "难度页")
        runner.wait(1.45)
    return wait_for(runner, {"home", "menu", "training", "growth", *GROUPS}, 25)


def open_refill_preview(runner):
    from .energy import gained_one

    baseline = None

    def observe(_):
        nonlocal baseline
        page = read(runner)
        if (s.overlay(page) or s.unexpected_charge(page) or page.size != s.BASE
                or getattr(page, "pc", False) != (getattr(runner.device, "is_pc", False) is True)):
            raise Manual("请从历练目录预览补充方式")
        if page.dark or getattr(page, "transition", False) or page.scene == "unknown":
            return None
        if page.scene != "training":
            raise Manual("请从历练目录预览补充方式")
        have = s.energy(page)
        if not have:
            return None
        if baseline and have != baseline and not gained_one(baseline, have):
            raise Manual("精力读数变化，未打开补充预览")
        baseline = have
        point = s.refill_icon(page)
        return (point, have) if point else None

    pair = stable_pair(runner.wait, observe, lambda a, b: a[1] == b[1] and near(a[0], b[0], 5),
                       interval=.15)
    if not pair:
        raise Manual("未稳定确认精力加号，未打开补充预览")
    runner.wait(0)
    runner.device.tap(*pair[1][0])
    runner.wait(0.95)


def refill(runner):
    # No positive dialog button. Only the two known option tiles and Cancel.
    from .energy import preview_valid

    open_refill_preview(runner)
    info = []
    for i, pattern in enumerate(
        ("消耗1稳定剂补充60精力", "消耗60反应釜晶体补充60精力")
    ):
        for _ in range(2):
            view = read(runner)
            if not preview_valid(view, pattern):
                raise Manual("补充方式未核实，已停止，不会点击确认")
            runner.wait(0.15)
        info.append(s.refill_detail(view))
        runner.device.tap(
            *(s.refill_layout(view).preview if i == 0 else s.refill_cancel(view).point)
        )
        runner.wait(0.85)
    if read(runner).scene != "training":
        raise Manual("未确认返回历练目录，未点补充")
    return "仅预览，已取消 · " + " / ".join(info)


def prize_edges(vision, image, x, y, w, h, *, threshold=.84):
    import numpy as np
    from PIL import Image, ImageFilter

    from .vision import ASSETS, USER

    def edge(icon):
        gray = icon.convert("L")
        a = np.asarray(gray, dtype=np.float32)
        low = np.asarray(gray.filter(ImageFilter.GaussianBlur(2)), dtype=np.float32)
        return a - low

    def core(detail):
        inner = detail[3:-3, 3:-3].ravel()
        return inner - inner.mean()

    def phases(detail, axis):
        # A 1080p pin resampled to 720p can land halfway between pixels.
        # Only interpolate the template. The cropped border excludes wraparound.
        yield detail
        for direction in (-1, 1):
            yield (detail + np.roll(detail, direction, axis=axis)) * 0.5

    if min(w, h) < 14:
        return False
    if not hasattr(vision, "prize_reference"):
        try:
            folder = "templates-pc" if getattr(vision, "pc", False) else "templates"
            user_path = USER / folder / "battle_prize.png"
            path = user_path if user_path.is_file() else ASSETS / folder / "battle_prize.png"
            with Image.open(path) as source:
                if source.size != (w, h):
                    return False
                refs = np.stack([
                    core(shifted)
                    for row in phases(edge(source), 0)
                    for shifted in phases(row, 1)
                ])
                vision.prize_reference = refs / np.maximum(
                    1, np.linalg.norm(refs, axis=1, keepdims=True)
                )
        except OSError:
            return False
    a = vision.prize_reference
    b = core(edge(image.crop((x, y, x + w, y + h))))
    return (
        a.shape[1] == b.size
        and b.std() >= 10
        and (a @ b).max() > threshold * np.linalg.norm(b)
    )


def _pc_prize_core(vision, image, x, y, w, h):
    """A clamped side marker can overlap the bright text of a tracked quest."""
    import numpy as np
    from PIL import Image

    from .vision import ASSETS, USER

    if getattr(vision, "pc", False) is not True or (w, h) != (28, 22):
        return False
    try:
        user_path = USER / "templates-pc" / "battle_prize.png"
        prize_path = user_path if user_path.is_file() else ASSETS / "templates-pc" / "battle_prize.png"
        with Image.open(prize_path) as source:
            if source.size != (w, h):
                return False
            ref = np.asarray(source.convert("L"))[3:-3, 3:-3]
    except OSError:
        return False
    crop = image.crop((x + 3, y + 3, x + w - 3, y + h - 3))
    live = np.asarray(crop.convert("L"))
    return bool(
        (ref > 191).sum() >= 100 and (ref < 80).sum() >= 80
        and (live[ref > 191] > 165).mean() > .82
        and (live[ref < 80] < 117).mean() > .70
        and np.corrcoef(ref.ravel(), live.ravel())[0, 1] > .78
    )


def _pc_pin_on_bright_background(vision, image, params):
    """Look inside the icon first, then verify the original outline."""
    from dataclasses import replace

    from maa.pipeline import JRecognitionType
    from PIL import Image

    from .vision import ASSETS, USER

    if getattr(vision, "pc", False) is not True:
        return None
    key = "pc_prize_center.png"
    if not getattr(vision, "_prize_center_loaded", False):
        path = USER / "templates-pc" / "battle_prize.png"
        try:
            with Image.open(path if path.is_file() else ASSETS / "templates-pc" / "battle_prize.png") as source:
                if source.size != (28, 22):
                    return None
                core = source.convert("RGB").crop((4, 4, 24, 18))
                if not vision.resource.override_image(key, as_bgr(core)):
                    return None
        except OSError:
            return None
        vision._prize_center_loaded = True
    query = replace(params, template=[key], threshold=[.76])
    matches = vision.recognize(JRecognitionType.TemplateMatch, query, as_bgr(image))
    pins = []
    for match in matches:
        x, y, w, h = match.box
        if (w, h) == (20, 14) and prize_edges(
                vision, image, x - 4, y - 4, 28, 22, threshold=.78):
            pins.append((x + 10, y + 7))
    return pins


def marker(vision, image):
    from maa.pipeline import JRecognitionType, JTemplateMatch
    from PIL import ImageChops, ImageFilter

    if (image.size != s.BASE or "battle_prize" not in vision.templates
            or not hasattr(image, "crop")):
        return None
    params = JTemplateMatch(
        template=["battle_prize.png"],
        threshold=[0.46],
        roi=(95, 65, 1090, 525),
        order_by="Score",
    )
    matches = vision.recognize(JRecognitionType.TemplateMatch, params, as_bgr(image))
    viable = [
        m for m in matches[:12] if m.score >= 0.80 or prize_edges(vision, image, *m.box)
        or (m.score >= 0.70 and _pc_prize_core(vision, image, *m.box))
    ]
    if (not viable and getattr(vision, "pc", False) is True
            and (pins := _pc_pin_on_bright_background(vision, image, params))):
        return pins[0] if len(pins) == 1 else None
    if not viable:
        # The reward's glow can hide the pin before it even reaches the
        # candidate list. Remove diffuse light only for locating candidates.
        # Always verify the outline against the original, unfiltered frame.
        gray = image.convert("L")
        detail = ImageChops.subtract(gray, gray.filter(ImageFilter.GaussianBlur(2)), offset=128)
        matches = vision.recognize(JRecognitionType.TemplateMatch, params, as_bgr(detail))
        viable = [m for m in matches[:12] if prize_edges(vision, image, *m.box)]
    if len(viable) == 1:
        x, y, w, h = viable[0].box
        return x + w // 2, y + h // 2


def reward_field(view):
    """Reject interruptions before a post-battle turn, step or interaction."""
    if (view.size != s.BASE or view.dark or view.transition or view.guard or s.unexpected_charge(view)
            or view.in_menu or s.energy(view)
            or any(h.icon in ("battle_exit", "battle_attack", "close", "inner_home")
                   or h.text in ("开启历练", "对话", "咖啡工坊", "战斗失败", "复苏", "重试")
                   for h in view.hits)):
        return False
    if view.pc:
        # An F prompt takes priority over 'home' in identify(). A partial
        # reward prompt must not fall through to steering by a pin.
        if s.overlay(view) or any(
            s.GOAL.fullmatch(h.text) or s.CLOCK.fullmatch(h.text) or s.health(h.text)
            or re.search("击败|放弃|支付|购买|消耗|补充精力|是否|重试", h.text)
            for h in view.hits if not h.icon and h.score >= .60
        ):
            return False
        state = identify(view).key
        if not view.single("menu"):
            # After combat, grass can mask the entire right control strip.
            # Only a verified, stable pin can authorize movement here.
            return bool(state == "unknown"
                        and s.at(view, "(?i)alt", 1225, 68, 22, 12, .82)
                        and s.at(view, "(?i)(?:…|\\.{3})?enter", 84, 687, 27, 13, .88)
                        and not any(h.text in ("领取奖励", "化解", "闪避", "Esc", "Q", "E")
                                    for h in view.hits))
        if state == "battle_arrived":
            return bool(s.reward_button(view))
        return state == "home" and not any(h.text == "领取奖励" for h in view.hits)
    # A washed-out compass can leave the entire image unclassified. Only
    # veto other pages; never require an Android menu icon or a quest label.
    if identify(view).key not in ("unknown", "home", "battle_arrived"):
        return False
    return bool(s.world_reward_label(view)) or not (
        s.overlay(view) or any(re.search("放弃|支付|购买|消耗|补充精力", h.text) for h in view.hits)
    )


def field_reward_button(view):
    if view.pc:
        return s.reward_button(view)
    if reward_field(view):
        return s.world_reward_label(view)


def waypoint(vision, img, view):
    if not reward_field(view):
        from . import pc_hud

        # When the outdoor strip is washed out, require a real marker
        # plus the return of Alt and disappearance of all combat indicators.
        if (not view.pc or identify(view).key != "unknown" or s.unexpected_charge(view)
                or any(h.text in ("开启历练", "领取奖励", "对话", "咖啡工坊", "F")
                       for h in view.hits)
                or not pc_hud.arena_ended(vision, img, view)):
            return None
    button = s.reward_button(view) if view.pc else s.world_reward_label(view)
    if button:
        return ("arrived", *button.point)
    center = marker(vision, img)
    if not center:
        return None
    x, y = center
    # Only the calibrated pin steers the character. Its text can disappear in
    # the glow or lose a digit. The bottom edge arrow means the pin is behind us.
    if 505 <= y <= 574 and abs(x - 640) <= 330:
        return ("behind", x, y)
    if y < 505:
        return ("pin", x, y)
    return None


def _turn_background(image):
    """Sample scenery outside the character, corner controls and side pins."""
    if getattr(image, "size", None) != s.BASE or not hasattr(image, "crop"):
        return None
    import numpy as np
    from PIL import Image

    patch = image.crop((528, 108, 1008, 396)).convert("L")
    return np.asarray(patch.resize((60, 36), Image.Resampling.BOX), dtype=np.int16)


def _background_changed(before, after):
    if before is None or after is None:
        return False
    import numpy as np

    # Ignore overall brightness changes and small moving objects.
    delta = (after - before).reshape(3, 12, 3, 20)
    delta = delta - np.median(delta, axis=(1, 3), keepdims=True)
    return (np.mean(np.abs(delta) > 14, axis=(1, 3)) > 0.30).sum() >= 5


def _reward_minimap(image):
    """Keep only terrain inside the Android compass on the normalized HUD."""
    if getattr(image, "size", None) != s.BASE or not hasattr(image, "crop"):
        return None
    import numpy as np

    return np.asarray(image.crop((139, 65, 243, 169)).convert("L"), dtype=np.float32)


def _minimap_shift(before, after):
    """Require three terrain patches to agree, excluding the player arrow and rim."""
    if before is None or after is None:
        return None
    import numpy as np

    shifts = []
    for y in (10, 66):
        for x in (10, 66):
            tile = before[y:y + 28, x:x + 28]
            template = tile - tile.mean()
            contrast = template.std()
            if contrast < 6:
                continue
            # A short approach step normally shifts the terrain by 1–3 pixels.
            region = after[y - 5:y + 33, x - 5:x + 33]
            windows = np.lib.stride_tricks.sliding_window_view(region, tile.shape)
            centered = windows - windows.mean(axis=(2, 3), keepdims=True)
            norm = np.sqrt((centered ** 2).mean(axis=(2, 3))) * contrast
            scores = (centered * template).mean(axis=(2, 3)) / np.maximum(norm, 1)
            row, col = np.unravel_index(scores.argmax(), scores.shape)
            best = scores[row, col]
            if best >= .86 and best - scores[5, 5] >= .05:
                shifts.append((int(col) - 5, int(row) - 5))
    for dx, dy in shifts:
        if sum(max(abs(x - dx), abs(y - dy)) <= 1 and x * dx + y * dy > 0
               for x, y in shifts) >= 3:
            return dx, dy
    return None


def _on_reward_arc(x, y):
    """The HUD projects off-screen pins onto an ellipse in the 1280×720 viewport."""
    radius_squared = ((x - 640) / 468) ** 2 + ((y - 320) / 202) ** 2
    return .94 <= radius_squared <= 1.06


class RewardTurn:
    """Estimate camera response from successive confirmed positions, per approach."""

    def __init__(self):
        self.previous = None
        self.gain = 0.23
        self.reversals = 0
        self.turns = 0
        self.background = None
        self.rechecking = False
        self.recovered = False

    def adjust(self, x, y, *, aim=640, tolerance=9, image=None, max_turns=8):
        """None requests another stable pair without moving. Zero stops steering."""
        error = x - aim
        background = _turn_background(image)
        recovery = False
        if self.previous:
            old, old_y, shift = self.previous
            if near((old, old_y), (error, y), tolerance):
                if not self.rechecking:
                    self.rechecking = True
                    return None
                # A pin can linger at any point on the arc as the camera
                # passes the far side. Compare scenery across the swipe,
                # not between the two stationary verification frames.
                on_arc = _on_reward_arc(old + aim, old_y) and _on_reward_arc(x, y)
                drift = abs(old) - abs(error) >= 2 and old_y - y >= 2
                moved = _background_changed(self.background, background)
                side_drift = abs(error) >= 330 and self.turns >= 2 and drift
                if self.recovered or error * old <= 0 or not on_arc or not (moved or side_drift):
                    return 0
                recovery = self.recovered = True
            elif error * old < 0:
                self.reversals += 1
                self.gain = min(self.gain * 0.55, abs(shift / (old - error)) * 0.7)
            elif abs(error) < abs(old) - 9:
                # The pin has moved towards centre. Aim part-way there to
                # account for perspective and changes in camera sensitivity.
                self.gain = min(0.34, abs(shift / (old - error)) * 0.7)
            elif abs(error) > abs(old) + 9:
                self.gain *= 0.65
            else:
                # The direction arrow is still pinned to a side, but its
                # vertical movement confirms that the last turn registered.
                self.gain = min(0.34, self.gain * 1.15)
        if self.turns >= max_turns or self.reversals >= 3:
            return 0
        amount = max(18, min(124, round(abs(error) * self.gain)))
        if recovery:
            amount = min(90, max(36, round(abs(shift) * 1.3)))
        shift = amount if error > 0 else -amount
        self.background = background
        self.rechecking = False
        self.previous = error, y, shift
        self.turns += 1
        return shift

    def pc_amount(self, x, y, shift):
        # Off-screen pins move along the HUD ellipse. On the far side their
        # horizontal error first grows even when turning in the right direction.
        # Use the side-pin step until the marker leaves that arc. Keep small
        # corrections after a reversal or a nearly stationary pair.
        side = abs(x - 640) > 330 or (y > 160 and abs(x - 640) >= 150 and _on_reward_arc(x, y))
        if not self.recovered and not self.reversals and side:
            # A marker below the horizontal midpoint is still behind us.
            # Across the first two 4200-unit turns it moved only 39 px.
            if y >= 290 and abs(x - 640) >= 360:
                return 7600
            return 4200
        return min(3200, abs(shift) * 36)


def _same_waypoint(first, second, tolerance=9):
    return (
        first is not None
        and first[0] == second[0]
        and near(first[1:], second[1:], tolerance)
    )


def _stop_follow(reason):
    raise Manual(f"{reason}，已停止移动，不会重开")


class RewardSearch:
    """One camera sweep per round, shared by combat exit and approach."""

    def __init__(self):
        self.turns = 0
        self.reset_pair()

    def reset_pair(self):
        self.last = None
        self.misses = 0

    def observe(self, runner, image, view, deadline, *, allow_turn=True):
        goal = waypoint(runner.vision, image, view)
        if goal:
            self.misses = 0
            if _same_waypoint(self.last, goal):
                self.last = None
                return goal
            self.last = goal
            return None

        self.last = None
        if not allow_turn or view.pc or not reward_field(view):
            self.misses = 0
            return None

        # The controls return before the icon spawns. Allow three clear
        # reads initially and two after each turn. Never steer on a miss.
        self.misses += 1
        if self.misses < (2 if self.turns else 3):
            return None
        if self.turns >= 8:
            _stop_follow("原地转动视角搜索一轮，仍未找到历练奖励")
        runner.wait(0)
        if runner.clock() >= deadline:
            return None
        # Recorded Android camera response is about 0.44–0.49 degrees/px
        # at 1280x720. Keep each swipe in the clear camera-control area.
        self.turns += 1
        self.misses = 0
        runner.log(f"未见奖励标记 · 原地转动视角搜索 {self.turns}/8")
        world_motion(runner.device, 735, 309, 837, 309, 402)
        runner.wait(0.65)
        return None


def confirm_field_reward(runner, image, view, deadline, *, gap):
    """Observe one frame. True confirms a pair, False keeps searching, None defers."""
    search = runner.reward_search
    # An unclassified skill cut-in can hide the HUD for over five seconds.
    # A real pin or prompt can still be paired, but never turn on that frame.
    obscured = view.scene == "unknown" and (gap < 6 or not view.hits)
    # The PC mouse is only steered towards a verified pin during approach.
    goal = search.observe(runner, image, view, deadline, allow_turn=not (obscured or view.pc))
    if goal:
        label = "现场领取提示" if goal[0] == "arrived" else "历练奖励标记"
        runner.log(f"未读到最终击败数 · 已连续两帧确认{label} {goal[1:]}")
        return True
    # A bare PC world screen never starts a sweep. Only a real pin or F
    # prompt can arm the next check. Return to combat recovery on a miss.
    if (obscured or view.pc) and not search.last:
        return None
    return False


def _open_reward(runner, goal):
    """Only the world interaction may be retried, never the energy confirmation."""
    pc = getattr(runner.device, "is_pc", False) is True
    origin = goal
    for attempt in range(2):
        runner.wait(0)
        if pc:
            runner.device.interact()
        else:
            runner.device.tap(*goal[1:])
        start = runner.clock()
        runner.wait(1.45)
        previous = None
        retry = not attempt
        while runner.clock() - start < 8:
            runner.wait(0.35)
            page = read(runner)
            state = runner.last_state
            weekly = s.GROUP_BY_NAME.get(runner.battle_name) == "cases"
            if state.key == ("weekly_claim" if weekly else "battle_claim"):
                return
            charge = s.unexpected_charge(page)
            button = None if charge else field_reward_button(page)
            if not button or page.pc != pc:
                # The field prompt itself has manual mode. It may briefly
                # remain under a fading offer, but a different offer is final.
                covered_prompt = charge and state.key == "battle_arrived" and page.pc == pc
                if (state.mode == "manual" and not covered_prompt) or page.guard:
                    raise Manual(state.summary + "，未提交领奖")
                # A partial offer can precede the full prompt. Once it starts
                # appearing, only wait for the complete offer.
                if charge or s.overlay(page) or s.energy(page):
                    retry = False
                previous = None
                continue
            # The free prompt can flicker back during the approach animation.
            # Require two fresh, matching field prompts after the first input.
            goal = ("arrived", *button.point)
            if (
                retry and 3 <= runner.clock() - start < 8
                and _same_waypoint(origin, goal)
                and _same_waypoint(previous, goal)
            ):
                runner.log("仍在奖励点，已复核两帧，仅重试一次打开领奖页")
                break
            previous = goal
        else:
            raise Manual("等待历练领奖确认页超时，未提交领取，不会重开")


def follow(runner):
    goal = follow_to_reward(runner)
    return _open_reward(runner, goal)


def follow_to_reward(runner):
    """Walk to a verified reward prompt without opening the offer."""
    pc = getattr(runner.device, "is_pc", False) is True
    deadline = runner.clock() + 100
    recheck = 0
    search = getattr(runner, "reward_search", None) or RewardSearch()
    search.reset_pair()
    turn = RewardTurn()
    previous_step = None
    walk_map = None
    stalls = backwards = 0
    tilted = False
    steps = aim_turns = 0
    while runner.clock() < deadline:
        runner.wait(0.06 if pc else REWARD_POLL)
        img = runner.device.screenshot()
        # During the victory animation no overworld controls are available.
        # A partial check can only prolong waiting, never count as either of
        # the two full reads required for a movement or reward interaction.
        if (runner.clock() < recheck and world_controls_absent(runner.vision, img)
                and (pc or all(high - low < 12 for low, high in img.getextrema()))):
            search.reset_pair()
            continue
        recheck = 0
        view = runner.vision.read(img)
        turns = search.turns
        goal = search.observe(runner, img, view, deadline)
        if search.turns != turns:
            turn = RewardTurn()
            walk_map = previous_step = None
            stalls = 0
        if not goal:
            if search.last:
                continue
            state = identify(view)
            if state.mode == "manual" and state.key not in (
                "battle_goal",
                "battle_hud",
            ):
                raise Manual(state.summary + "，未继续寻路")
            if state.key in {
                "unknown",
                "battle_hud",
                "battle_goal",
            } and not view.single("menu"):
                recheck = runner.clock() + 0.8
            runner.report(State("battle_search", "正在寻找历练奖励标记", "wait"))
            continue
        kind, x, y = goal
        runner.wait(0)
        if runner.clock() >= deadline:
            break
        if kind == "arrived":
            runner.report(State("battle_arrived", "已到达历练奖励点", "manual", hint="尚未领取"))
            return goal
        # The last allowed step can itself bring up the interaction.
        if steps >= 18:
            _stop_follow("奖励寻路达到步数上限")
        # PC exploration uses a shoulder camera. Android steers the virtual
        # joystick relative to the centre of the screen.
        aim = 535 if pc else 640
        if kind == "pin" and abs(x - aim) > (88 if pc else 180):
            if not pc and aim_turns >= 8:
                _stop_follow("奖励寻路达到转向上限")
            previous_step = None
            walk_map = None
            stalls = 0
            recovered = turn.recovered
            shift = turn.adjust(
                x, y, aim=aim, tolerance=3 if pc else 9, image=img,
                max_turns=12 if pc else 8,
            )
            if shift is None:
                runner.log(f"奖励标记 ({x}, {y}) · 位置变化较小，停步复核两帧")
                continue
            if not shift:
                _stop_follow(f"无法对准奖励标记 ({x}, {y})")
            if turn.recovered and not recovered:
                runner.log(f"奖励标记 ({x}, {y}) 贴边 · 已复核转向变化，同向修正一次")
            runner.report(State("battle_turn", "转向奖励标记", "wait"))
            if pc:
                amount = turn.pc_amount(x, y, shift)
                runner.log(f"奖励标记 ({x}, {y}) · 鼠标转向 {amount if shift > 0 else -amount:+d}")
                runner.device.turn(amount if shift > 0 else -amount, 0, 400)
                steps += 1
            else:
                # Turning in place after passing the beam must not spend
                # the remaining walking steps. Bound both independently.
                aim_turns += 1
                runner.log(f"奖励标记 ({x}, {y}) · 视角横移 {shift:+d} 像素")
                world_motion(runner.device, 735, 309, 735 + shift, 309, 300 + abs(shift))
            runner.wait(.18 if pc else .65)
            continue
        # A pin clamped to the HUD can stay fixed for several real steps.
        # Compare only across a forward input, never across a camera gesture.
        turn = RewardTurn()
        current_map = _reward_minimap(img) if not pc and kind == "pin" else None
        stalled = _same_waypoint(previous_step, goal, tolerance=3)
        if stalled and (shift := _minimap_shift(walk_map, current_map)):
            runner.log(f"奖励标记 ({x}, {y}) 位置未变 · 小地图位移 {shift} · 继续靠近")
            stalled = False
        walk_map = None
        stalls = stalls + 1 if stalled else 0
        if stalls >= 2:
            _stop_follow(f"奖励标记 ({x}, {y}) 连续未移动")
        previous_step = goal
        if kind == "behind":
            backwards += 1
            if backwards > 3:
                _stop_follow("奖励标记仍在身后")
            runner.report(State("battle_turn", "奖励标记在身后，小步调整", "wait"))
            dx = max(-116, min(116, round((x - 640) * 0.42)))
            world_motion(runner.device, 225, 570, 225 + dx, 678, 280 if pc else 360)
            steps += 1
        elif stalls and y <= 138 and not tilted and not pc:
            # The top-edge pin can be clamped. Change the view once instead
            # of walking blindly. Reconfirm the pin before the next step.
            runner.report(State("battle_turn", "俯视确认奖励点方向", "wait"))
            world_motion(runner.device, 714, 219, 713, 478, 480)
            tilted = True
        else:
            runner.report(State("battle_walk", "跟随奖励标记", "wait"))
            runner.wait(0)
            walk_map = current_map
            dx = round((x - aim) * 0.17)
            # A pin against the top of the HUD needs a finer correction.
            if pc:
                duration = 230 if y <= 138 else 430
                runner.log(f"奖励标记 ({x}, {y}) · W 前进 {duration} 毫秒")
            else:
                duration = 480 if y <= 138 else 780
                if y <= 138 and (backwards or (steps >= 5 and abs(x - aim) < 40)):
                    duration = 320
                runner.log(f"奖励标记 ({x}, {y}) · 摇杆偏移 {dx:+d} · 前进 {duration} 毫秒")
            world_motion(runner.device, 225, 570, 225 + dx, 460, duration)
            steps += 1
        runner.wait(.22 if pc else .75)
    _stop_follow("奖励寻路达到步数上限" if steps >= 18 else "等待奖励标记超时")
