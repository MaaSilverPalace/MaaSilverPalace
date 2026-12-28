"""Validate training cards and track horizontal or vertical catalogue movement."""

from __future__ import annotations

import re
from itertools import pairwise

from . import screens as s
from . import training_grid
from .combat_nav_controls import stable_tap
from .combat_read import read
from .dungeons import GROUP_BY_NAME, GROUPS, card_controls, catalogue, energy_cost
from .flow import Manual
from .states import identify
from .ui_stability import near, stable_pair
from .vision import as_bgr


def card(view, name):
    """Join a single title, cost and button within the same catalogue card."""
    return _read_card(view, name)[0]


def _read_card(view, name):
    group = GROUP_BY_NAME[name]
    if view.scene != "training" or view.transition or view.guard or s.overlay(view):
        return None, ""
    listing = catalogue(view)
    if listing.group != group:
        return None, "未确认历练分组"
    stage = next((stage for stage in listing.stages if stage.name == name), None)
    titles = [
        h
        for h in view.hits
        if not h.icon
        and h.score >= 0.87
        and h.text == name
        and h.point[0] > 294
        and 155 < h.point[1] < 575
    ]
    if not stage or len(titles) != 1:
        return None, "未确认唯一关卡标题"
    x, y = titles[0].point
    cx, cy, bx, by = card_controls(view, GROUPS[group]["layout"], x, y)
    if by > 630:
        return None, "卡片未完全显示"
    cost = energy_cost(name)
    if GROUPS[group]["layout"] == "grid" and (view.pc or group == "technique"):
        if len(training_grid.titles_near(view, (x, y))) != 1:
            return None, "未确认唯一关卡标题"
        if training_grid.merged_controls(view, cx, cy, bx):
            return None, "标价和前往按钮未能分开确认"
    if stage.cost != cost or not s.at(view, str(cost), cx, cy, 36, 18, 0.83):
        return None, f"未确认同一卡片的 {cost} 精力标价"
    button = s.at(view, "前往", bx, by, 45, 22, 0.92)
    if stage.entry != "前往" or not button:
        return None, "未确认同一卡片的唯一前往按钮"
    return button, ""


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
        if page.pc and axis == "x":
            return int(titles[-1][1][0] > training_grid.PC_STRIP_LAST_X)
        cx, _, _, by = card_controls(page, group["layout"], *titles[-1][1])
        # PC cards use the smaller centred panel (90 vs 114 px to grid controls).
        bottom = 576 if page.pc else 630
        if (axis == "x" and cx > 1210) or (axis == "y" and by > bottom):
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


def _scroll_pair(runner, page, name, order, *, interval, direction=None):
    """Pair complete title windows before a swipe, never compare stale coordinates."""
    group = GROUP_BY_NAME[name]
    initial = dict(_scroll_titles(page, order))

    def observe(index):
        view = page if index == 0 else read(runner)
        if (view.size != s.BASE or view.pc != page.pc or s.overlay(view)
                or s.unexpected_charge(view)):
            raise Manual("历练目录发生变化，未滑动")
        if view.transition or view.dark or identify(view).key == "unknown":
            return None
        if identify(view).key not in (group, "training") or any(
            not h.icon and h.score >= .78 and h.text in GROUP_BY_NAME
            and GROUP_BY_NAME[h.text] != group and h.point[0] > 294 and 155 < h.point[1] < 575
            for h in view.hits
        ):
            raise Manual("已离开目标历练目录，未滑动")
        current = dict(_scroll_titles(view, order))
        if card(view, name):
            return 0, current, view
        if direction is not None:
            if current.keys() - initial.keys():
                raise Manual("历练目录仍在变化，未滑动")
            if current.keys() != initial.keys():
                return None
        heading = _scroll_direction(view, name)
        if heading and (direction is None or direction == heading):
            return heading, current, view

    def settled(a, b):
        return (a[0] == b[0] and a[1].keys() == b[1].keys()
                and all(near(point, b[1][key], 8) for key, point in a[1].items()))

    pair = stable_pair(runner.wait, observe, settled, interval=interval)
    if not pair:
        raise Manual(f"未能稳定核对「{name}」所在目录，未滑动，未点击")
    return pair[1]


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
        direction, current, page = _scroll_pair(runner, page, name, order, interval=.06)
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
        boundary = training_grid.PC_STRIP_LAST_X if direction > 0 else 398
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


def find_card(runner, page, name, *, wait_for):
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
        heading, _, fresh = _scroll_pair(
            runner, page, name, order, interval=.25, direction=direction,
        )
        if not heading:
            return fresh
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


def select_stage(runner, page, name, *, wait_for):
    group = GROUP_BY_NAME[name]
    if identify(page).key != group:
        runner.press(page, group, GROUPS[group]["label"])
        page = wait_for(runner, {group})
    spec = GROUPS[group]
    if not card(page, name):
        if not page.pc and not _scroll_titles(page, (name,)):
            runner.wait(0.52)
            page = read(runner)
            # A loading frame has no title window from which to infer a swipe.
            if page.transition:
                page = wait_for(runner, {group})
            if page.pc:
                raise Manual("历练目录平台变化，未点击")
        page = find_card(runner, page, name, wait_for=wait_for)

    anchors = _scroll_titles(page, (name,))
    anchor = anchors[0][1] if len(anchors) == 1 else None
    reported = set()

    def target(view):
        # Check for replaced or competing labels before accepting either
        # frame. catalogue() treats duplicate or merged prices as missing.
        nonlocal anchor
        titles = _scroll_titles(view, (name,))
        if len(titles) == 1:
            anchor = titles[0][1]
        if anchor and view.scene == "training":
            cx, cy, bx, by = card_controls(view, spec["layout"], *anchor)
            grid = spec["layout"] == "grid" and (view.pc or group == "technique")
            title_radius = training_grid.TITLE_TOLERANCE if grid else 16
            if grid and any(
                h.score >= .78 and h.text != f"{energy_cost(name)}前往"
                for h in training_grid.merged_controls(view, cx, cy, bx)
            ):
                raise Manual(f"「{name}」标价变化，未点击")
            for h in view.hits:
                if h.icon or h.score < .78:
                    continue
                if h.text in GROUP_BY_NAME and h.text != name and near(h.point, anchor, title_radius):
                    raise Manual("历练卡片标题变化，未点击")
                if h.text in training_grid.LOCKED and (
                        abs(h.point[0] - bx) < 45 and abs(h.point[1] - by) < 22):
                    raise Manual(f"「{name}」入口不可用，未点击")
                price = re.fullmatch(r"(\d{1,3})(前往)?", h.text)
                if not price or (grid and price[2]) or int(price[1]) == energy_cost(name):
                    continue
                x, tolerance = ((cx + bx) // 2, 17) if price[2] else (cx, 36)
                if abs(h.point[0] - x) < tolerance and abs(h.point[1] - cy) < 18:
                    raise Manual(f"「{name}」标价变化，未点击")
        button, issue = _read_card(view, name)
        if issue and (view.pc or group == "technique") and issue not in reported:
            runner.log(f"{name} · {issue}")
            reported.add(issue)
        return button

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
