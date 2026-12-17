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
    a = np.asarray(im)
    # Each product has a light caption rail with dark gaps on both sides.
    for y in (279, 468):
        for x in (886, 1007, 1127):
            if (
                a[y : y + 11, x : x + 10].mean() < 166
                or a[y : y + 11, x - 13 : x - 7].mean() > 102
            ):
                return ""
    rgb = a[186:260, 918:955].mean(axis=(0, 1))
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
    source = np.asarray(im, np.int16)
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


def ingredients(im, y, is_mix):
    source = np.asarray(im, np.int16)
    templates = choices(im, 411)
    if is_mix:
        templates = np.concatenate((choices(im, 222), templates))
        cream = choices(im, 600)[0]
    result = []
    for x in (284, 368, 452):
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
    return np.asarray(im)[y - 5 : y + 5, x - 5 : x + 5].mean() > 72


def ready(im):
    return (np.asarray(im)[634:655, 1025:1082, 0] > 180).sum() > 55


def revenue(image, vision, previous=0):
    """Read digits to the right of the money icon. Reject implausible jumps."""
    from maa.pipeline import JOCR, JRecognitionType

    from .vision import as_bgr

    data = as_bgr(image)
    values = []
    for roi in ((1146, 23, 61, 36), (1141, 22, 67, 35)):
        matches = vision.recognize(
            JRecognitionType.OCR, JOCR(roi=roi, only_rec=True, threshold=0.92), data
        )
        if len(matches) != 1:
            return None
        text = matches[0].text.strip()
        if not text.isdecimal() or len(text) > 4:
            return None
        if not previous <= int(text) <= previous + 500:
            return None
        values.append(int(text))
    return values[0] if values[0] == values[1] else None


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


def serve(runner, submitted, goal=250, current=0, heat=False):
    """One timed run, no mouse input outside verified order controls."""
    end = runner.clock() + (135 if heat else 86)
    count = 0
    stalled = 0

    def picture(expected):
        for _ in range(3):
            frame = runner.device.screenshot()
            if panel(frame) == expected:
                return frame
            runner.wait(0.15)
        raise Manual("订单界面已变化，停止配单，请在营业结束后复核")

    def click(pt, expected):
        runner.device.tap(*pt)
        runner.wait(0.38)
        return picture(expected)

    def confirm(im, expected):
        if not ready(im):
            raise Manual("未确认下一步按钮，停止配单")
        return click((1055, 644), expected)

    runner.log("按订单图标匹配豆种、杯型和配料，达标后等待自动结算")
    while runner.clock() < end and count < 16:
        im = runner.device.screenshot()
        if panel(im) != "coffee_beans":
            break
        if any(checked(im, i) for i in range(6)) or ready(im):
            raise Manual("已有选项，请手动处理当前订单")
        choice = ticket(im)
        if not choice:
            runner.wait(0.35)
            continue
        y, bean = choice
        choices_for_bean = choices(im, 222)
        cups = ingredients(im, y, False)
        cup = cups[0] if cups else 0
        if len(cups) > 1:
            raise Manual("杯型不明确，停止配单")
        if runner.clock() > end - 6:
            break
        im = click((COLUMNS[bean], 221), "coffee_beans")
        if not checked(im, bean):
            raise Manual("未确认豆种")
        im = click((COLUMNS[cup], 411), "coffee_beans")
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
            np.asarray(im, np.int16), (199, 201), choices_for_bean, 178, 464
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
                raise Manual("订单已变化，停止配单")
        extras = ingredients(im, match, True)
        if len(set(extras)) != len(extras) or sum(3 <= i < 6 for i in extras) > 1:
            raise Manual("配料选择不明确，请复核")
        for i in extras:
            if checked(im, i):
                raise Manual("已有配料，停止配单")
            pt = (937, 580) if i == 6 else (COLUMNS[i % 3], 221 + 190 * (i // 3))
            im = click(pt, "coffee_mix")
            if not checked(im, i):
                raise Manual("未确认配料")
        if not ready(im):
            raise Manual("未确认提交按钮")
        runner.device.tap(1055, 644)
        count += 1
        description = "、".join([BEANS[bean], CUPS[cup], *(MIX[i] for i in extras)])
        runner.log(f"已提交第 {count} 单 · " + description)
        runner.wait(1.4)
        view = runner.observe()
        if heat and view.scene in ("coffee_mix", "unknown"):
            runner.wait(0.36)
            view = runner.observe()
        if heat and view.scene == "coffee_heat" and (target := heat_target(view)):
            duration = max(360, min(1230, round((581 - target) * 3.15)))
            runner.log(f"火候控制 · 目标高度 {target} · 长按 {duration} 毫秒")
            runner.device.gesture(1085, 585, 1085, 585, duration)
            runner.wait(1.65)
            view = runner.observe()
            if view.scene in ("coffee_heat", "unknown"):
                runner.wait(0.45)
                view = runner.observe()
        if view.scene != "coffee_beans":
            submitted(count, description, None)
            break
        amount = f"已提交 {count} 单"
        fresh = picture("coffee_beans")
        sales = revenue(fresh, runner.vision, current)
        if sales is not None and sales > current:
            current = sales
            stalled = 0
        else:
            stalled += 1
        if stalled >= 2:
            runner.wait(0.65)
            recheck = picture("coffee_beans")
            confirmed = revenue(recheck, runner.vision, current)
            if confirmed is not None:
                sales = confirmed
            if sales is not None and sales > current:
                current = sales
                stalled = 0
            elif stalled >= 3:
                submitted(count, description, sales)
                runner.log("连续三单未确认营收增长，已暂停配单，等待结算")
                break
            else:
                runner.log("营收未增加，重新识别订单")
                runner.wait(1.2)
        submitted(count, description, sales)
        if sales is not None:
            amount += f" · 营收 {sales} PT"
            if goal <= sales:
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
