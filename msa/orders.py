"""Match the small order icons against the shop's own live ingredient panel."""

import numpy as np

from .flow import Manual
from .states import State

COLUMNS = (937, 1057, 1179)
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
    for x in centers:
        area = source[lo - 24 : hi + 24, x - 18 : x + 18 : 2]
        windows = np.lib.stride_tricks.sliding_window_view(area, 48, axis=0).transpose(
            (0, 3, 1, 2)
        )[:, ::2]
        distance = np.abs(windows[:, None] - templates).mean(axis=(2, 3, 4))
        best = distance if best is None else np.minimum(best, distance)
    return best


def ticket(im):
    source = np.asarray(im.crop((0, 0, 224, 488)), np.int16)
    distances = find_icons(source, (199, 201), choices(im, 222), 178, 464)
    scores = np.sort(distances, axis=1)
    hits = np.flatnonzero((scores[:, 0] < 34) & (scores[:, 1] - scores[:, 0] > 12))
    if not hits.size:
        return None
    first = hits[0]
    row = first + distances[first : first + 10].min(axis=1).argmin()
    y = int(row + 178)
    return y, int(distances[row].argmin())


def syrup(source, x, y):
    def color(cx, cy):
        pixels = source[cy - 12 : cy + 10, cx - 6 : cx + 6]
        colored = pixels[pixels.max(2) - pixels.min(2) > 70]
        return np.median(colored, axis=0) if len(colored) > 56 else None

    sample = color(x, y)
    if sample is None:
        return None
    refs = [color(cx, 411) for cx in COLUMNS]
    if any(r is None for r in refs):
        return None
    distances = np.linalg.norm(np.stack(refs) - sample, axis=1)
    index = int(np.argmin(distances))
    if distances[index] < 58 and np.sort(distances)[1] - distances[index] > 24:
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
        for cx in range(x - 3, x + 5)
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
        if is_mix and d[3:].min() < 32:
            flavor = syrup(source, x, y)
            if flavor is not None and d[flavor] < 32:
                result.append(flavor)
                continue
        if d[first] < 32 and d[second] - d[first] > 6:
            result.append(int(first))
    return result


def checked(im, index):
    x = 971 + index % 3 * 121
    y = 187 + index // 3 * 189
    return np.asarray(im.crop((x - 5, y - 5, x + 5, y + 5))).mean() > 72


def ready(im):
    return (np.asarray(im.crop((1025, 634, 1082, 655)))[:, :, 0] > 180).sum() > 55


def revenue(image, vision, previous=0, *, missed=0):
    """Read digits to the right of the money icon. Reject implausible jumps."""
    from maa.pipeline import JOCR, JRecognitionType

    from .vision import as_bgr

    data = as_bgr(image)
    def read(roi):
        matches = vision.recognize(
            JRecognitionType.OCR, JOCR(roi=roi, only_rec=True, threshold=0.92), data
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
    # Prefer the original ticket; never switch to a lower order with the same bean.
    offset = y - 178
    lo = max(0, offset - 26)
    hi = offset + 24
    local = distances[lo:hi]
    if local.size and local.min() <= 34:
        return lo + int(local.argmin()) + 178
    up = distances[max(0, offset - 162) : lo]
    if up.size and up.min() < 31:
        return max(0, offset - 162) + int(up.argmin()) + 178
    return None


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
    a = np.asarray(im)
    # The milk pitcher and the powder button occupy the same circle.
    # Check the dark handle, body, bright rim and black gauge together.
    samples = [(1026, 575, 227), (1093, 608, 61), (1123, 581, 193),
               (1070, 555, 139), (1072, 537, 223)]
    if any(abs(a[y:y+10, x:x+10, 0].mean() - red) > 32 for x, y, red in samples):
        return None
    gauge = a[150:571, 910].astype(int)
    gold = np.flatnonzero((gauge[:, 0] > 145) & (gauge[:, 0] - gauge[:, 2] > 44))
    if (not 58 <= gold.size <= 105 or gold[-1] - gold[0] > gold.size + 2
            or (gauge[:, 0] < 44).mean() < .70):
        return None
    # Isolate the arrowhead over the black track, away from the animated backdrop.
    bright = a[135:586, 889:899]
    arrow = np.flatnonzero(((bright[:, :, 0] > 236) & (bright[:, :, 1] > 215)).sum(1) >= 5)
    if not 2 <= arrow.size <= 16 or arrow[-1] - arrow[0] > 16:
        return None
    return float(135 + arrow.mean() - (150 + gold.mean()))


def froth(runner):
    deadline = runner.clock() + 16
    taps = 0
    missing = 0
    previous = None
    while runner.clock() < deadline and taps < 9:
        runner.wait(0)
        im = runner.device.screenshot()
        delta = foam_offset(im)
        if delta is None:
            missing += 1
            if panel(im) == "coffee_beans" and not ready(im):
                return runner.observe(image=im), im
            if missing >= 7:
                break
            runner.wait(.065)
            continue
        missing = 0
        # The gauge freezes on success while the finish animation plays.
        # Require movement before treating the same target as a new pass.
        if previous is not None and abs(delta - previous) < 5:
            runner.wait(.04)
            continue
        previous = None
        if abs(delta) <= 32:
            runner.wait(0)
            runner.device.tap(1083, 585)
            previous = delta
            taps += 1
            runner.log(f"牛奶打发 · 第 {taps} 次 · 指针偏移 {delta:.0f}")
            runner.wait(.22)
        else:
            runner.wait(.01)
    if taps:
        runner.wait(.32)
    return runner.observe(), None


def select_and_wait(runner, point, expected, selected=None):
    """Send one input, poll for its effect and never toggle a choice twice."""
    runner.wait(0)
    runner.device.tap(*point)
    runner.wait(.025 if selected is not None else .08)
    for _ in range(8):
        frame = runner.device.screenshot()
        if panel(frame) == expected and (
            selected is None or (checked(frame, selected) and (selected < 3 or ready(frame)))
        ):
            return frame
        runner.wait(.025)
    raise Manual("未确认订单选项或下一步页面，未重复点击")


def after_step(runner, *, heated=False):
    """Wait only for the current animation. Reuse the accepted frame for sales."""
    runner.wait(.32 if heated else .16)
    for attempt in range(12):
        image = runner.device.screenshot()
        if attempt < 2 and panel(image) in ("", "coffee_mix"):
            # Let the outgoing mix panel fade without running full OCR on it.
            runner.wait(.035)
            continue
        view = runner.observe(image=image)
        if view.scene == "coffee_beans":
            if panel(image) == "coffee_beans" and not ready(image):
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


def serve(runner, submitted, goal=250, current=0, heat=False, *, seconds=None):
    """One timed run, no mouse input outside verified order controls."""
    from .coffee import round_seconds
    from .screens import overlay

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
            frame = runner.device.screenshot()
            if panel(frame) == expected:
                return frame
            runner.wait(0.15)
        raise Manual("订单界面已变化，停止配单，请在营业结束后复核")

    def confirm(im, expected):
        if not ready(im):
            raise Manual("未确认下一步按钮，停止配单")
        return select_and_wait(runner, (1055, 644), expected)

    runner.log("按订单图标匹配豆种、杯型和配料，" + ("达标后等待自动结算" if goal else "峰值营业持续接单至结算"))
    next_frame = None
    while runner.clock() < end and (not goal or count < 16):
        reused = next_frame is not None
        im = next_frame if reused else runner.device.screenshot()
        next_frame = None
        if panel(im) != "coffee_beans":
            # The success stamp may briefly hide a caption rail.
            for _ in range(5):
                runner.wait(.08)
                im = runner.device.screenshot()
                if panel(im) == "coffee_beans":
                    break
            else:
                break
        if any(checked(im, i) for i in range(6)) or ready(im):
            raise Manual("已有选项，请手动处理当前订单")
        choice = ticket(im)
        if not choice:
            if not reused:
                runner.wait(.10)
            continue
        y, bean = choice
        choices_for_bean = choices(im, 222)
        cups = ingredients(im, y, False)
        cup = cups[0] if cups else 0
        if len(cups) > 1:
            raise Manual("杯型不明确，停止配单")
        if runner.clock() > end - (6 if goal else 2.3):
            break
        select_and_wait(runner, (COLUMNS[bean], 221), "coffee_beans", bean)
        im = select_and_wait(runner, (COLUMNS[cup], 411), "coffee_beans", cup + 3)
        if not checked(im, bean) or not checked(im, cup + 3):
            raise Manual("未确认杯型")
        im = confirm(im, "coffee_mix")
        runner.report(
            State(
                "coffee_mix",
                "咖啡工坊 · 选择配料",
                amount=f"第 {count + 1} 单 · {BEANS[bean]} · {CUPS[cup]}",
            )
        )
        # The order slides as it enters. Read its position again on the mix panel.
        now = find_icons(
            np.asarray(im.crop((0, 0, 224, 488)), np.int16), (199, 201), choices_for_bean, 178, 464
        )[:, bean]
        # A completed card disappears and following rows slide upward by one row.
        match = match_row(now, y)
        if match is None:
            runner.wait(0.35)
            im = picture("coffee_mix")
            now = find_icons(
                np.asarray(im, np.int16), (199, 201), choices_for_bean, 178, 464
            )[:, bean]
            match = match_row(now, y)
            if match is None:
                if not goal:
                    view = runner.observe(image=im)
                    remaining = round_seconds(view, minimum=0)
                    if (view.scene == "coffee_mix" and not overlay(view)
                            and remaining is not None and remaining <= 8):
                        # Drop only the unfinished recipe. The countdown does
                        # not prove settlement; wait for the score without input.
                        runner.report(State("coffee_wait", "咖啡工坊 · 放弃当前配单，等待结算", "wait"))
                        runner.until({"coffee_score"}, remaining + 12, "订单已变化，未确认峰值营业成绩页")
                        break
                raise Manual("订单已变化，停止配单")
        extras = ingredients(im, match, True)
        if len(set(extras)) != len(extras) or sum(3 <= i < 6 for i in extras) > 1:
            raise Manual("配料选择不明确，请复核")
        for i in extras:
            if checked(im, i):
                raise Manual("已有配料，停止配单")
            pt = (937, 580) if i == 6 else (COLUMNS[i % 3], 221 + 190 * (i // 3))
            im = select_and_wait(runner, pt, "coffee_mix", i)
            if not checked(im, i):
                raise Manual("未确认配料")
        if not ready(im):
            raise Manual("未确认提交按钮")
        runner.wait(0)
        runner.device.tap(1055, 644)
        count += 1
        description = "、".join([BEANS[bean], CUPS[cup], *(MIX[i] for i in extras)])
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
        if sales is not None and sales > current:
            current = sales
            stalled = 0
            if not goal:
                # No intervening input: the verified sales frame already
                # contains the next ticket. Still check the panel and choices.
                next_frame = fresh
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
            if sales >= (goal or 25000):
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
