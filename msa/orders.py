"""Match the small order icons against the shop's own live ingredient panel."""

from functools import cache

import numpy as np

from .flow import Manual
from .states import State
from .ui_stability import near, stable_pair

COLUMNS = (937, 1057, 1179)
PEAK_TARGET = 25000
# At 1280x720 the order rail slides sideways by up to four pixels on entry.
RAIL_DRIFT = 4
BEANS = ("果香型", "酒香型", "木香型")
CUPS = ("小杯", "中杯", "大杯")
MIX = ("牛奶", "冰块", "热水", "经典香草", "馥郁榛果", "琥珀焦糖", "雪顶")


def panel(im):
    if im.size != (1280, 720):
        return ""
    a = np.asarray(im.crop((860, 0, 1180, 480)))
    # Each product has a light caption rail with dark gaps on both sides.
    for y in (279, 468):
        for x in (26, 147, 267):
            if (
                a[y : y + 11, x : x + 10].mean() < 166
                or a[y : y + 11, x - 13 : x - 7].mean() > 102
            ):
                return ""
    rgb = a[186:260, 58:95].mean(axis=(0, 1))
    if rgb[0] - rgb[2] > 65:
        return "coffee_beans"
    if abs(rgb[0] - rgb[2]) < 23 and rgb[2] > 85:
        return "coffee_mix"
    return ""


def choices(im, y):
    # The icons in the ticket are drawn at 3/4 of their size on the right.
    return np.stack(
        [
            np.asarray(
                im.crop((x - 32, y - 36, x + 32, y + 36)).resize((48, 54)), np.int16
            )[3:-3:2, 6:-6:2]
            for x in COLUMNS
        ]
    )


def find_icons(source, centers, templates, lo, hi):
    best = None
    templates = np.ascontiguousarray(templates)
    for x in centers:
        area = np.ascontiguousarray(source[lo - 24 : hi + 24, x - 18 : x + 18 : 2])
        windows = np.lib.stride_tricks.sliding_window_view(area, 48, axis=0).transpose(
            (0, 3, 1, 2)
        )[:, ::2]
        # Keep the same absolute pixel error. Even a full white/black
        # mismatch fits in int32 (24 * 18 * 3 * 255).
        diff = windows[:, None] - templates
        np.abs(diff, out=diff)
        distance = diff.sum(axis=(2, 3, 4), dtype=np.int32) / templates[0].size
        best = distance if best is None else np.minimum(best, distance)
    return best


def ticket(im, reference=None):
    source = np.asarray(im.crop((0, 0, 224, 488)), np.int16)
    menu = im if reference is None else reference
    distances = find_icons(source, (199, 201), choices(menu, 222), 178, 464)
    scores = np.sort(distances, axis=1)
    hits = np.flatnonzero((scores[:, 0] < 34) & (scores[:, 1] - scores[:, 0] > 12))
    if not hits.size:
        return None
    first = hits[0]
    row = first + distances[first : first + 10].min(axis=1).argmin()
    y = int(row + 178)
    return y, int(distances[row].argmin())


def syrup(source, x, y):
    def color(cx, cy, radius=6):
        pixels = source[cy - 12 : cy + 10, cx - radius : cx + radius]
        colored = pixels[pixels.max(2) - pixels.min(2) > 70]
        return np.median(colored, axis=0) if len(colored) > 56 else None

    sample = color(x, y, 6 + RAIL_DRIFT)
    if sample is None:
        return None
    # A faded vanilla tile can briefly lose its blue pixels. The two other
    # syrups are still distinguishable; keep their original button indices.
    refs = [(i, ref) for i, cx in enumerate(COLUMNS) if (ref := color(cx, 411)) is not None]
    if len(refs) < 2:
        return None
    distances = sorted((np.linalg.norm(ref - sample), i) for i, ref in refs)
    best, index = distances[0]
    if best < 58 and distances[1][0] - best > 24:
        return index + 3
    return None


def snow_top(source, x, y, template):
    # The footer cuts off the third row. Compare only the visible whipped cream.
    if template[:11].mean() < 95 or template[:11].std() < 30:
        return False
    return any(
        np.abs(
            source[cy - 24 : cy + 4 : 2, cx - 18 : cx + 18 : 2] - template[:14]
        ).mean()
        < 26
        for cy in range(y - 5, y + 6)
        for cx in range(x - RAIL_DRIFT, x + RAIL_DRIFT + 1)
    )


def ingredients(im, y, is_mix, slots=(284, 368, 452), reference=None):
    source = np.asarray(im.crop((0, 0, 480, y + 30)), np.int16) if not is_mix else np.asarray(im, np.int16)
    templates = choices(im if reference is None else reference, 411)
    if is_mix:
        templates = np.concatenate((choices(im, 222), templates))
        cream = choices(im, 600)[0]
    result = []
    for x in slots:
        if is_mix and snow_top(source, x, y, cream):
            result.append(6)
            continue
        d = find_icons(source, (x - 1, x + 1), templates, y - 5, y + 5).min(axis=0)
        first, second = np.argsort(d)[:2]
        if (d[first] >= 32 or d[second] - d[first] <= 6) and slot_occupied(im, x, y):
            # Widen only for a visible, unresolved icon. Keep the same
            # separation from the runner-up across all offsets.
            centers = range(x - RAIL_DRIFT, x + RAIL_DRIFT + 1)
            d = find_icons(source, centers, templates, y - 5, y + 5).min(axis=0)
            first, second = np.argsort(d)[:2]
        if is_mix and d[3:].min() < 32 and (flavor := syrup(source, x, y)) is not None:
            # The bottle can sit two pixels off the slot centre before the
            # rail moves. Recheck only the colour-matched bottle. Never
            # substitute a lookalike when its silhouette fails to match.
            if d[flavor] >= 32:
                radius = RAIL_DRIFT + 2
                centers = range(x - radius, x + radius + 1)
                match = templates[flavor:flavor + 1]
                d[flavor] = find_icons(source, centers, match, y - 5, y + 5).min()
            if d[flavor] < 32:
                result.append(flavor)
            continue
        if d[first] < 32 and d[second] - d[first] > 6:
            result.append(int(first))
    return result


def checked(im, index):
    x = 971 + index % 3 * 121
    y = 187 + index // 3 * 189
    return np.asarray(im.crop((x - 5, y - 5, x + 5, y + 5))).mean() > 72


def ticket_cup(original, ticket, selected):
    """An omitted cup is different from an explicit small cup (index 0)."""
    y, _ = ticket
    # Only the slot after the bean can specify a cup. During the transition
    # its reference tile can be tinted, so reuse the already captured next frame.
    cups = ingredients(original, y, False, (284,))
    if not cups:
        cups = ingredients(original, y, False, (284,), selected)
    if not cups:
        # The order itself may also have faded in or moved during selection.
        row = locate_ticket(original, selected, ticket)
        if row is not None:
            cups = ingredients(selected, row, False, (284,))
    return cups[0] if cups else None


def slot_occupied(im, x, y):
    # Measure edges inside the icon, clear of its decorative ring. In recorded
    # frames empty slots stayed below 2 and even fading bottles exceeded 6.
    slot = np.asarray(im.crop((x - 18, y - 24, x + 18, y + 24)), np.int16)
    return np.abs(np.diff(slot, axis=1)).mean() > 4


def ticket_extras(im, y, cup):
    # Icons are packed left to right. Without a cup the first extra follows
    # the bean immediately. Never match a known cup against the mix panel.
    slots = (284, 368, 452) if cup is None else (368, 452)
    extras = ingredients(im, y, True, slots)
    # A missed bottle followed by a recognized topping also leaves a visible
    # icon beyond the number of matches. Only a truly empty tail is optional.
    if any(slot_occupied(im, x, y) for x in slots[len(extras):]):
        return None
    if len(set(extras)) != len(extras) or sum(3 <= i < 6 for i in extras) > 1:
        return None
    return extras


def recipe_name(bean, cup, extras=()):
    items = [BEANS[bean]]
    if cup is not None:
        items.append(CUPS[cup])
    items.extend(MIX[i] for i in extras)
    return "、".join(items)


def ready(im):
    # The thin strokes of 下一步 lose peak brightness during the panel fade.
    # Count bright strokes against the local background, not a solid highlight.
    label = np.asarray(im.crop((1025, 634, 1082, 655)))[:, :, 0]
    return (label > max(150, int(label.mean()) + 95)).sum() > 55


def revenue(image, vision, previous=0, *, missed=0):
    """Read digits to the right of the money icon. Reject implausible jumps."""
    from maa.pipeline import JOCR, JRecognitionType

    from .vision import as_bgr

    data = as_bgr(image)
    def read(roi):
        matches = vision.recognize(
            JRecognitionType.OCR, JOCR(roi=roi, only_rec=True, threshold=0.87), data
        )
        if len(matches) != 1:
            return None
        text = matches[0].text.strip()
        if not text.isdecimal() or len(text) > 5:
            return None
        if not previous <= int(text) <= previous + 500 * (1 + missed):
            return None
        return int(text)

    if getattr(vision, "pc", False) is True:
        # PC right-aligns the amount against the top-right edge. Read a
        # wider pair first at each digit boundary to avoid clipping a 1.
        for minimum, left in ((10000, 1171), (1000, 1184), (0, 1197)):
            if previous + 500 * (1 + missed) < minimum:
                continue
            total = read((left, 25, 1247 - left, 29))
            if total is not None and total >= minimum and total == read((left - 1, 26, 1249 - left, 28)):
                return total
            if previous >= minimum:
                break
        return None

    # The currency icon moves left when the fourth digit appears. A fixed
    # narrow crop reads 1158 as 158, while a wide crop can include the icon
    # on three-digit totals. Verify each layout with its own pair of crops.
    if previous + 500 * (1 + missed) >= 10000:
        total = read((1110, 21, 98, 38))
        if total is not None and total >= 10000 and total == read((1107, 22, 101, 36)):
            return total
        if previous >= 10000:
            return None
    if previous + 500 * (1 + missed) >= 1000:
        wide = read((1129, 21, 78, 38))
        if wide is not None and 1000 <= wide < 10000 and wide == read((1126, 22, 82, 36)):
            return wide
        if previous >= 1000:
            return None
    narrow = read((1146, 23, 61, 36))
    if narrow is not None and narrow < 1000 and narrow == read((1141, 22, 67, 35)):
        return narrow
    return None


def match_row(distances, y):
    # Prefer the original row on close calls. When the queue advances another
    # customer with the same bean can already occupy the old position.
    offset = y - 178
    lo = max(0, offset - 26)
    hi = offset + 24
    local = distances[lo:hi]
    nearby = local.min() if local.size else np.inf
    up = distances[max(0, offset - 162) : lo]
    if up.size and up.min() < 31 and (nearby > 34 or up.min() + 6 < nearby):
        return max(0, offset - 162) + int(up.argmin()) + 178
    if nearby <= 34:
        return lo + int(local.argmin()) + 178
    return None


def _ticket_row(before, current, ticket, *, allow_menu=False):
    y, bean = ticket
    # Only the left order rail and rows at or above the selected ticket matter.
    bottom = min(y + 24, 464)
    rail = np.asarray(current.crop((0, 0, 224, bottom + 24)), np.int16)
    # The same bean can appear on consecutive orders. Match both the portrait
    # and the bean on the original ticket, independent of the menu's tint.
    patches = {}
    for x in (116, 200):
        patch = np.asarray(before.crop((x - 18, y - 24, x + 18, y + 24)), np.int16)[::2, ::2]
        if patch.std() < 15:
            if not allow_menu:
                return None
            # No useful portrait detail on this layout. Use the menu icon.
            distances = find_icons(rail, (199, 201), choices(before, 222), 178, bottom)
            return match_row(distances[:, bean], y)
        patches[x] = patch[None]

    def joint_error(dx):
        portrait, beans = (
            find_icons(rail, (x + dx,), patch, 178, bottom)[:, 0]
            for x, patch in patches.items()
        )
        return np.maximum(portrait, beans)

    match = match_row(joint_error(0), y)
    if match is not None:
        return match
    # Require a single translation for both the portrait and bean. Minimizing
    # each independently could join parts of two different tickets.
    shifted = np.minimum.reduce([
        joint_error(dx) for dx in range(-RAIL_DRIFT, RAIL_DRIFT + 1) if dx
    ])
    return match_row(np.where(shifted <= 28, shifted, np.inf), y)


def locate_ticket(before, current, ticket, *, selected=None):
    """Follow the same ticket when the queue scrolls between preparation steps."""
    match = _ticket_row(before, current, ticket, allow_menu=True)
    if match is not None or selected is None:
        return match
    # A newly arrived ticket can still be fading in. Both matches through the
    # selection frame must include the portrait, never just a shared bean.
    middle = _ticket_row(before, selected, ticket)
    if middle is None:
        return None
    return _ticket_row(selected, current, (middle, ticket[1]))


def reread_recipe(original, choice, mix, cup, *, selected):
    """Recover without a portrait only if the entire visible recipe agrees."""
    row, bean = choice
    current = ticket(mix, reference=original)
    if current is None or current[1] != bean:
        return None
    cups = ingredients(mix, current[0], False, (284,), original)
    if cups != ([] if cup is None else [cup]):
        return None
    extras = ticket_extras(mix, current[0], cup)
    if extras is None:
        return None
    # The original ticket already showed the ingredients. Only the mix
    # panel supplies their reference icons, including the syrup colors.
    saved = mix.copy()
    saved.paste(original.crop((0, 0, 480, 500)))
    prior = ticket_extras(saved, row, cup)
    if prior is None:
        # In a fading order the bottle can become legible only after
        # selection. Reuse that frame only with a matched portrait and bean.
        row = _ticket_row(original, selected, choice)
        if row is not None:
            saved.paste(selected.crop((0, 0, 480, 500)))
            prior = ticket_extras(saved, row, cup)
    return extras if prior == extras else None


def heat_target(view):
    if view.size != (1280, 720) or view.dark:
        return None
    controls = [
        h
        for h in view.hits
        if h.text == "火候控制"
        and h.score > 0.83
        and abs(h.point[0] - 1085) < 32
        and abs(h.point[1] - 682) < 18
    ]
    targets = [
        h.point[1]
        for h in view.hits
        if h.text == "精确火候"
        and h.score > 0.86
        and abs(h.point[0] - 994) < 30
        and 145 <= h.point[1] <= 576
    ]
    return targets[0] if len(controls) == len(targets) == 1 else None


def foam_offset(im):
    """Signed distance from the moving milk arrow to the gold target, in pixels."""
    if im.size != (1280, 720):
        return None
    a = np.asarray(im.crop((889, 135, 1133, 618)))
    # The milk pitcher and the powder button occupy the same circle.
    # Check the dark handle, body, bright rim and black gauge together.
    samples = [(1026, 575, 227), (1093, 608, 61), (1123, 581, 193),
               (1070, 555, 139), (1072, 537, 223)]
    for x, y, red in samples:
        x, y = x - 889, y - 135
        if abs(a[y:y+10, x:x+10, 0].mean() - red) > 32:
            return None
    gauge = a[15:436, 21].astype(int)
    gold = np.flatnonzero((gauge[:, 0] > 145) & (gauge[:, 0] - gauge[:, 2] > 44))
    if (not 58 <= gold.size <= 105 or gold[-1] - gold[0] > gold.size + 2
            or (gauge[:, 0] < 44).mean() < .70):
        return None
    # Isolate the arrowhead over the black track, away from the animated backdrop.
    bright = a[:451, :10]
    arrow = np.flatnonzero(((bright[:, :, 0] > 236) & (bright[:, :, 1] > 215)).sum(1) >= 5)
    if not 2 <= arrow.size <= 16 or arrow[-1] - arrow[0] > 16:
        return None
    return float(135 + arrow.mean() - (150 + gold.mean()))


@cache
def _can_resize():
    try:
        import cv2
    except (ImportError, OSError):
        return False
    return hasattr(cv2, "resize")


def order_frame(runner):
    # MuMu's native BGR buffer also works with regular OCR. Only the
    # 1080p to 720p transform in ScreenDevice uses the optional fast path.
    if getattr(runner, "fast_frames", False) or (
        getattr(runner.device, "enhanced_capture", False) is True and _can_resize()
    ):
        return runner.device.screenshot(fast_android=True)
    return runner.device.screenshot()


def ticket_slots(im, y, *, check_flash=False):
    rail = np.asarray(im.crop((98, y - 24, 470, y + 24)), np.int16)
    if check_flash and (rail < 100).mean() < .45:
        return None
    return np.stack([rail[::2, x:x + 36:2] for x in range(0, 337, 84)])


def same_ticket(a, b):
    # Compare the customer and each slot separately. A small change to
    # one bottle must not be averaged away by the rest of the card.
    return (a[1][1] == b[1][1] and near(a[1][:1], b[1][:1], 4)
            and np.abs(a[2] - b[2]).mean(axis=(1, 2, 3)).max() < 22)


def settled_ticket(runner, first, end):
    """The first sales frame can show both a success flash and a fading new order."""
    def observe(index):
        if runner.clock() >= end:
            return None
        im = order_frame(runner) if index else first
        if panel(im) != "coffee_beans" or ready(im) or any(checked(im, i) for i in range(6)):
            return None
        choice = ticket(im)
        if choice is None:
            return None
        y, bean = choice
        # Only inspect the proposed row. Gold on a completed row above it
        # is harmless. The incoming bag can match while its syrup is still dim.
        icons = ticket_slots(im, y, check_flash=True)
        if icons is None or icons[1].std() < .85 * choices(im, 222)[bean].std():
            return None
        return im, choice, icons

    pair = stable_pair(runner.wait, observe, same_ticket, attempts=5, interval=0)
    return pair[1][:2] if pair else None


def foam_delay(previous, delta, elapsed, *, lead=.14):
    """Return seconds until the tap, or None to sample the next frame."""
    travel = delta - previous
    if abs(travel) < 6 or delta * travel > 0 or abs(delta) > 68:
        return None
    # Recorded Android movement fits ~140 ms between observation and judgement.
    # If the ideal tap falls before the next frame, wait only that fraction
    # of a frame. The centre advances the gauge more than the outer band.
    if elapsed <= 0 or elapsed > .25:
        return 0 if abs(delta) <= 40 else None
    delay = abs(delta / travel) * elapsed - lead
    return max(0, delay) if delay <= min(.09, elapsed) else None


def froth(runner):
    deadline = runner.clock() + 16
    taps = 0
    missing = 0
    previous = None
    while runner.clock() < deadline and taps < 9:
        runner.wait(0)
        im = order_frame(runner)
        delta = foam_offset(im)
        if delta is None:
            previous = None
            missing += 1
            if panel(im) == "coffee_beans" and not ready(im):
                return runner.observe(image=im), im
            if missing >= 7:
                break
            runner.wait(.065)
            continue
        missing = 0
        # After a hit, require fresh motion. A full gauge freezes for ~1 s
        # at an offset different from the last frame before the tap.
        now = runner.clock()
        delay = foam_delay(previous[0], delta, now - previous[1]) if previous else None
        if delay is not None:
            runner.wait(delay)
            runner.device.tap(1083, 585)
            previous = None
            taps += 1
            runner.log(f"牛奶打发 · 第 {taps} 次 · 指针偏移 {delta:.0f}")
            runner.wait(.22)
        else:
            if previous is None or abs(delta - previous[0]) >= 6 or now - previous[1] > .15:
                previous = delta, now
            runner.wait(.01)
    if taps:
        runner.wait(.32)
    return runner.observe(), None


def select_and_wait(runner, point, expected, selected=None, *, peak_end=None):
    """Send one input, poll for its effect and never toggle a choice twice."""
    runner.wait(0)
    runner.device.tap(*point)
    deadline = runner.clock() + 1.6
    runner.wait(.025 if selected is not None else .08)
    # A fast capture backend can return several copies of a transition frame.
    while runner.clock() < (deadline if peak_end is None else peak_end):
        frame = order_frame(runner)
        delayed = peak_end is not None and runner.clock() >= deadline
        if delayed:
            # A recording shows an unchanged mix panel for nearly 20 s
            # before the checkmark appears. Observe only, never tap again.
            from .screens import overlay

            view = runner.observe(image=frame)
            if view.scene == "coffee_score":
                return None
            if overlay(view):
                raise Manual("订单页面有弹窗，未重复点击")
            if view.scene != expected:
                runner.wait(.15)
                continue
        if panel(frame) == expected and (selected is None or checked(frame, selected)) and ready(frame):
            return frame
        runner.wait(.15 if delayed else .025)
    if peak_end is not None:
        runner.log("本局计时已到，未确认的选项不重复点击")
        return None
    raise Manual("未确认订单选项或下一步页面，未重复点击")


def after_step(runner, *, heated=False):
    """Wait only for the current animation. Reuse the accepted frame for sales."""
    runner.wait(.32 if heated else .16)
    for attempt in range(12):
        image = order_frame(runner)
        current = panel(image)
        if current in ("", "coffee_mix") and attempt < 11 and (heated or attempt % 3 != 2):
            # Poll the panel during the transition. Check for a heat prompt
            # periodically, and always inspect the last frame.
            runner.wait(.035)
            continue
        view = runner.observe(image=image)
        if view.scene == "coffee_beans":
            if current == "coffee_beans" and not ready(image):
                return view, image
        elif view.scene == "coffee_heat":
            if not heated:
                return view, image
        elif view.scene not in ("coffee_mix", "unknown", "black") or foam_offset(image) is not None:
            return view, image
        runner.wait(.10)
    return view, image


def peak_deadline(now, end, last_timer, remaining, *, progressed):
    """Only credit a non-decreasing countdown after a confirmed sale."""
    if remaining is None or (last_timer is not None and remaining >= last_timer and not progressed):
        return end, last_timer
    estimate = now + remaining
    if last_timer is not None and abs(estimate - end) > 10:
        return end, last_timer
    return estimate, remaining


def recover_peak_mix(runner, original, choice, beans, cup, end):
    """Keep the current cup locked. Never toggle an option while re-reading."""
    from .coffee import round_seconds
    from .screens import overlay

    runner.log("订单暂未读全，保留已选豆种和杯型，继续核对原单")
    while runner.clock() < end:
        image = order_frame(runner)
        view = runner.observe(image=image)
        if view.scene == "coffee_score":
            return None, None
        if overlay(view):
            raise Manual("配单页面有弹窗，未继续操作")
        remaining = round_seconds(view, minimum=0)
        if remaining is not None:
            end = min(end, runner.clock() + remaining)
        if runner.clock() >= end - 2.3:
            break
        current = panel(image)
        if current == view.scene == "coffee_beans" and not ready(image):
            # The game has already returned to the first step. The main
            # loop will check that all selections are clear before acting.
            return image, None
        if current == view.scene == "coffee_mix" and ready(image):
            if any(checked(image, i) for i in range(7)):
                raise Manual("配料勾选与当前步骤不符，未重复点击")
            row = locate_ticket(original, image, choice, selected=beans)
            if row is not None:
                extras = ticket_extras(image, row, cup)
            else:
                extras = reread_recipe(original, choice, image, cup, selected=beans)
            if extras is not None:
                runner.log("已重新确认原单 · " + recipe_name(choice[1], cup, extras))
                return image, extras
        # Poll only within this round, without resending the previous tap.
        runner.wait(.15)
    runner.report(State("coffee_wait", "咖啡工坊 · 本单未提交，等待结算", "wait"))
    runner.until({"coffee_score"}, max(0, end - runner.clock()) + 12, "未确认峰值营业成绩页")
    return None, None


def serve(runner, submitted, goal=250, current=0, heat=False, *, seconds=None):
    """One timed run, no mouse input outside verified order controls."""
    from .coffee import round_seconds

    if getattr(runner.device, "is_pc", False) is True:
        from .pc_orders import serve as serve_pc

        return serve_pc(runner, submitted, goal, heat=heat, seconds=seconds)

    start = runner.clock()
    end = start + (seconds or (45 if not goal else 235 if heat else 86))
    last_timer = seconds
    count = 0
    stalled = 0

    def picture(expected):
        for _ in range(3):
            frame = order_frame(runner)
            if panel(frame) == expected:
                return frame
            runner.wait(0.15)
        raise Manual("订单界面已变化，停止配单，请在营业结束后复核")

    def confirm(im, slots, selected):
        if {i for i in range(slots) if checked(im, i)} != set(selected) or not ready(im):
            raise Manual("未确认所选材料或提交按钮，停止配单")

    runner.log("按订单图标匹配豆种、杯型和配料，" + ("达标后等待自动结算" if goal else "峰值营业持续接单至结算"))
    next_frame = None
    while runner.clock() < end and (not goal or count < 16):
        reused = next_frame is not None
        im = next_frame if reused else order_frame(runner)
        next_frame = None
        if panel(im) != "coffee_beans":
            # The success stamp may briefly hide a caption rail.
            for _ in range(5):
                runner.wait(.08)
                im = order_frame(runner)
                if panel(im) == "coffee_beans":
                    break
            else:
                break
        if any(checked(im, i) for i in range(6)) or ready(im):
            raise Manual("已有选项，请手动处理当前订单")
        if not goal and count:
            confirmed = settled_ticket(runner, im, end)
            if confirmed is None:
                continue
            im, choice = confirmed
        else:
            choice = ticket(im)
        if not choice:
            if not reused:
                runner.wait(.10)
            continue
        _, bean = choice
        original = im
        if runner.clock() > end - (6 if goal else 2.3):
            break
        peak_end = None if goal else end
        im = select_and_wait(runner, (COLUMNS[bean], 221), "coffee_beans", bean, peak_end=peak_end)
        if im is None:
            break
        cup = ticket_cup(original, choice, im)
        selected = [bean]
        if cup is not None:
            im = select_and_wait(runner, (COLUMNS[cup], 411), "coffee_beans", cup + 3, peak_end=peak_end)
            if im is None:
                break
            selected.append(cup + 3)
        confirm(im, 6, selected)
        beans = im
        im = select_and_wait(runner, (1055, 644), "coffee_mix", peak_end=peak_end)
        if im is None:
            break
        runner.report(
            State(
                "coffee_mix",
                "咖啡工坊 · 选择配料",
                amount=f"第 {count + 1} 单 · {recipe_name(bean, cup)}",
            )
        )
        # The order slides as it enters. Read its position again on the mix panel.
        match = locate_ticket(original, im, choice, selected=beans)
        extras = ticket_extras(im, match, cup) if match is not None else None
        if extras is None:
            runner.wait(0.35)
            if not goal:
                im, extras = recover_peak_mix(runner, original, choice, beans, cup, end)
                if im is None:
                    break
                if extras is None:
                    next_frame = im
                    continue
            else:
                im = picture("coffee_mix")
                match = locate_ticket(original, im, choice, selected=beans)
                if match is None:
                    raise Manual("未能确认原订单，停止配单")
                extras = ticket_extras(im, match, cup)
                if extras is None:
                    raise Manual("未能完整识别订单配料，停止配单")
        for i in extras:
            if checked(im, i):
                raise Manual("已有配料，停止配单")
            pt = (937, 580) if i == 6 else (COLUMNS[i % 3], 221 + 190 * (i // 3))
            im = select_and_wait(runner, pt, "coffee_mix", i, peak_end=peak_end)
            if im is None:
                return count
        confirm(im, 7, extras)
        runner.wait(0)
        runner.device.tap(1055, 644)
        count += 1
        description = recipe_name(bean, cup, extras)
        runner.log(f"已提交第 {count} 单 · " + description)
        # Peak snow orders go straight to the milk gauge. Look for it on
        # every frame instead of running full-screen OCR during its entrance.
        milk = not goal and 6 in extras
        if milk:
            runner.wait(.13)
            view, fresh = froth(runner)
        else:
            view, fresh = after_step(runner)
        if heat and view.scene == "coffee_heat" and (target := heat_target(view)):
            duration = max(360, min(1230, round((581 - target) * 3.15)))
            runner.log(f"火候控制 · 目标高度 {target} · 长按 {duration} 毫秒")
            runner.device.gesture(1085, 585, 1085, 585, duration)
            view, fresh = after_step(runner, heated=True)
        if 6 in extras and not milk and view.scene in ("unknown", "coffee_foam"):
            view, fresh = froth(runner)
        if view.scene != "coffee_beans":
            submitted(count, description, None)
            break
        observed_at = runner.clock()
        amount = f"已提交 {count} 单"
        if fresh is None:
            fresh = picture("coffee_beans")
        sales = revenue(fresh, runner.vision, current, missed=stalled)
        if sales is None or sales == current:
            runner.wait(.14 if not goal else .28)
            fresh = picture("coffee_beans")
            sales = revenue(fresh, runner.vision, current, missed=stalled)
        if not goal:
            end, last_timer = peak_deadline(
                observed_at, end, last_timer, round_seconds(view, minimum=1),
                progressed=sales is not None and sales > current,
            )
            # Even a missed digit leaves a usable first observation. The
            # second frame must independently confirm the same unselected card.
            if not stalled or (sales is not None and sales > current):
                next_frame = fresh
        if sales is not None and sales > current:
            current = sales
            stalled = 0
        else:
            stalled += 1
        if stalled >= 2:
            runner.wait(0.65)
            recheck = picture("coffee_beans")
            confirmed = revenue(recheck, runner.vision, current, missed=stalled)
            if confirmed is not None:
                sales = confirmed
            if sales is not None and sales > current:
                current = sales
                stalled = 0
            elif stalled >= 3 and (goal or sales == current):
                submitted(count, description, sales)
                runner.log("连续三单未确认营收增长，已暂停配单，等待结算")
                break
            elif goal:
                runner.log("营收未增加，重新识别订单")
                runner.wait(1.2)
        submitted(count, description, sales)
        if sales is not None:
            amount += f" · 营收 {sales} PT"
            if sales >= (goal or PEAK_TARGET):
                runner.report(
                    State(
                        "coffee_wait",
                        "咖啡工坊 · 达标，等待结算",
                        "wait",
                        amount=amount,
                    )
                )
                break
        runner.report(State("coffee_beans", "咖啡工坊 · 等待订单", amount=amount))
    return count
