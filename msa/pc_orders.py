"""PC café. Read the two panels at their own scale and use native button positions."""

import re

import numpy as np
from PIL import Image

from . import orders, pc_coffee, screens
from .flow import Manual
from .states import State

COLUMNS = (1004, 1100, 1197)
ROWS = (178, 329, 480)


def board(image):
    """Return only the icon regions, aligned with the shared ticket matcher."""
    if image.size != screens.BASE:
        return None
    result = Image.new("RGB", screens.BASE)
    # PC ticket centres are 133, 201, 269 and 337. Align all four,
    # including narrow milk and syrup bottles, with the shared matcher.
    result.paste(image.crop((0, 0, 384, 416)).resize((474, 520)), (36, 0))
    result.paste(image.crop((944, 0, 1264, 536)).resize((400, 670)), (860, 0))
    return result


def normalize_hover(icons):
    """Space leaves the cursor over the next panel. Remove its tint only
    from the live templates, preserving the checkmarks and button rails."""
    for y in (222, 411, 600):
        for x in orders.COLUMNS if y != 600 else orders.COLUMNS[:1]:
            edge = icons.crop((x - 45, y - 20, x - 39, y + 20))
            level = round(np.asarray(edge).mean())
            if 43 <= level <= 84:
                box = x - 32, y - 36, x + 32, y + 36
                icons.paste(icons.crop(box).point(lambda v, n=level: v - n + 30), box)


def ready(image):
    # The Space key remains bright even while disabled. Check the two long
    # gold edges and the caption to its right, separately from that key.
    if image.size != screens.BASE:
        return False
    red = np.asarray(image.crop((1018, 638, 1182, 680)))[:, :, 0]
    return bool(
        red[:5].mean(axis=1).max() > 125
        and red[-5:].mean(axis=1).max() > 125
        and (red[11:31, 78:134] > 170).sum() >= 24
    )


def read(runner):
    runner.wait(0)
    if getattr(runner.vision, "backend", None) == "fast":
        image = runner.device.screenshot(fast_pc=True)
    else:
        image = runner.device.screenshot()
    icons = board(image)
    return image, icons, orders.panel(icons) if icons else ""


def select(runner, index, expected):
    runner.wait(0)
    if index is None:
        runner.device.coffee_space()
    else:
        runner.device.tap(COLUMNS[index % 3], ROWS[index // 3])
    runner.wait(.025 if index is not None else .08)
    for _ in range(10):
        image, icons, current = read(runner)
        if current == expected and (
            index is None or orders.checked(icons, index)
        ):
            return image, icons
        runner.wait(.03)
    raise Manual("PC 工坊未确认选项变化，未重复点击")


def confirm(runner, image, icons, panel, selected):
    for attempt in range(7):
        if attempt:
            runner.wait(.04)
            image, icons, _ = read(runner)
        if icons is None or orders.panel(icons) != panel:
            break
        slots = 6 if panel == "coffee_beans" else 7
        if {i for i in range(slots) if orders.checked(icons, i)} != set(selected):
            break
        if ready(image):
            return
    raise Manual("PC 工坊未确认所选材料或提交按钮")


def foam_offset(image):
    """Signed distance between the PC milk arrow and the gold band."""
    if image.size != screens.BASE:
        return None
    # Verify the milk pitcher, handle and small gauge badge, not the
    # similarly coloured heat control which occupies the same button.
    roi = np.asarray(image.crop((832, 176, 1200, 637)))
    # Mouse hover brightens the entire button. The two dark samples on
    # the jug distinguish it from the otherwise identical heat button.
    for x, y, red in (
        (1100, 585, 240), (1141, 619, 89), (1183, 592, 236),
        (1163, 614, 87), (1140, 548, 230), (922, 512, 11), (915, 539, 227),
    ):
        x, y = x - 832, y - 176
        if abs(roi[y:y + 7, x:x + 7, 0].mean() - red) > 35:
            return None
    gauge = roi[9:351, 23].astype(int)
    gold = np.flatnonzero((gauge[:, 0] > 140) & (gauge[:, 0] - gauge[:, 2] > 40))
    if (not 46 <= gold.size <= 88 or gold[-1] - gold[0] > gold.size + 2
            or (gauge[:, 0] < 44).mean() < .70):
        return None
    strip = roi[9:351, 8:14]
    arrow = np.flatnonzero(((strip[:, :, 0] > 236) & (strip[:, :, 1] > 215)).sum(1) >= 3)
    if not 2 <= arrow.size <= 12 or arrow[-1] - arrow[0] > 12:
        return None
    return float(arrow.mean() - gold.mean())


def heat_control(runner, image):
    """Hold Space only on the PC heat gauge, never on the milk screen."""
    view = runner.observe(image=image)
    target = pc_coffee.heat_target(view)
    if view.scene != "coffee_heat" or not target:
        return False
    # The PC track starts at y=534 and rises about 275 px/s.
    duration = max(360, min(1230, round((534 - target) * 3.64)))
    runner.log(f"PC 火候控制 · 目标高度 {target} · 长按空格 {duration} 毫秒")
    runner.wait(0)
    runner.device.coffee_space(duration)
    return True


def after_submit(runner, *, milk, heat=False):
    """Wait for the next ticket or a verified gauge before any further input."""
    runner.wait(.14)
    deadline = runner.clock() + (18 if milk else 5 if heat else 2.4)
    previous = None
    taps = 0
    missing = 0
    heated = False
    while True:
        image, icons, current = read(runner)
        if current == "coffee_beans" and not ready(image):
            return image, icons, current
        if runner.clock() >= deadline:
            break
        delta = foam_offset(image) if milk and not current else None
        if delta is None:
            missing += 1
            if (heat and not heated and not current and not taps and missing in (3, 6, 9)
                    and heat_control(runner, image)):
                heated = True
                missing = 0
                runner.wait(.32)
                continue
            if missing >= (20 if heated else 12):
                break
            runner.wait(.035)
            continue
        missing = 0
        if previous is not None and abs(previous - delta) < 5:
            runner.wait(.02)
            continue
        previous = None
        if abs(delta) <= 25 and taps < 9:
            runner.wait(0)
            runner.device.coffee_space()
            taps += 1
            previous = delta
            runner.log(f"PC 牛奶打发 · 第 {taps} 次 · 指针偏移 {delta:.0f}")
            runner.wait(.22)
        else:
            runner.wait(.01)
    return image, icons, current


def peak_seconds(view, image, vision):
    """Keep the bonus outside the timer crop. OCR can join 0:45+3s as 0:4543s."""
    from maa.pipeline import JOCR, JRecognitionType

    from .coffee import round_seconds
    from .vision import as_bgr

    remaining = round_seconds(view, minimum=1)
    if remaining is not None:
        return remaining
    if not view.pc or view.scene != "coffee_beans" or image.size != screens.BASE:
        return None
    data = as_bgr(image)
    readings = []
    for roi in ((609, 18, 62, 33), (606, 17, 68, 35)):
        hits = vision.recognize(JRecognitionType.OCR, JOCR(roi=roi, only_rec=True, threshold=.93), data)
        if len(hits) != 1 or not (m := re.fullmatch(r"([0-5])[:：]([0-5]\d)", hits[0].text.strip())):
            return None
        readings.append(60 * int(m[1]) + int(m[2]))
    if 0 < readings[0] == readings[1] <= 300:
        return readings[0]


def prepare_ticket(runner, icons, ticket):
    """Select and verify one recipe, leaving the final Space press to serve."""
    y, bean = ticket
    beans = orders.choices(icons, 222)
    # The optional cup immediately follows the bean. The last two slots are
    # toppings or empty. A tinted large-cup template can make the empty end
    # of the ticket resemble a second, small cup.
    cups = orders.ingredients(icons, y, False, (284,))
    _, selected = select(runner, bean, "coffee_beans")
    if not cups:
        # Selecting a bean moves the cursor off the cups. Retry an ambiguous
        # match with those untinted references, keeping the original ticket
        # pixels because the queue may already have moved up a row.
        cups = orders.ingredients(icons, y, False, (284,), selected)
    cup = cups[0] if cups else 0
    image, icons = select(runner, cup + 3, "coffee_beans")
    confirm(runner, image, icons, "coffee_beans", [bean, cup + 3])
    image, icons = select(runner, None, "coffee_mix")
    for attempt in range(2):
        if attempt:
            # The previous ticket may still be sliding away. Re-read once
            # without selecting anything, following only the same bean up.
            runner.wait(.15)
            image, icons, current = read(runner)
            if current != "coffee_mix":
                raise Manual("PC 配料页面已变化，停止配单")
        source = np.asarray(icons.crop((0, 0, 224, 488)), np.int16)
        distances = orders.find_icons(source, (199, 201), beans, 178, 464)[:, bean]
        match = orders.match_row(distances, y)
        if match is not None:
            break
    else:
        raise Manual("PC 工坊订单已变化，停止配单")
    normalize_hover(icons)
    extras = orders.ingredients(icons, match, True)
    if len(set(extras)) != len(extras) or sum(3 <= i < 6 for i in extras) > 1:
        raise Manual("PC 工坊配料不明确，停止配单")
    for i in extras:
        if orders.checked(icons, i):
            raise Manual("PC 工坊已有配料，未重复点击")
        image, icons = select(runner, i, "coffee_mix")
    confirm(runner, image, icons, "coffee_mix", extras)
    recipe = "、".join([orders.BEANS[bean], orders.CUPS[cup], *(orders.MIX[i] for i in extras)])
    return recipe, 6 in extras


def serve(runner, submitted, goal, *, heat=False, seconds):
    """Issue no input until the PC bean page and the six choice rails agree."""

    end = runner.clock() + (seconds or (45 if not goal else 235 if heat else 86))
    count = revenue = stalled = 0
    last_timer = seconds
    fresh = None
    empty_since = None
    runner.log("PC 工坊 · 按订单图标配单")
    margin = 6 if goal and heat else 2.3
    while runner.clock() < end - margin and count < (16 if goal else 200):
        image, icons, current = fresh or read(runner)
        fresh = None
        if current != "coffee_beans":
            break
        if ready(image) or any(orders.checked(icons, i) for i in range(6)):
            raise Manual("PC 工坊已有选项，停止配单")
        normalize_hover(icons)
        ticket = orders.ticket(icons)
        if not ticket:
            # A new customer's ticket can still be sliding in after a sale.
            if empty_since is None:
                empty_since = runner.clock()
            if goal and revenue >= goal and runner.clock() - empty_since > 3:
                break
            runner.wait(.10)
            continue
        empty_since = None
        recipe, milk = prepare_ticket(runner, icons, ticket)
        runner.wait(0)
        runner.device.coffee_space()
        count += 1
        runner.log(f"已提交第 {count} 单 · {recipe}")
        image, icons, current = after_submit(runner, milk=milk, heat=heat)
        observed_at = runner.clock()
        view = runner.observe(image=image)
        if current == "coffee_beans" and view.scene == "unknown":
            # The success stamp can hide a caption for the first frame.
            runner.wait(.10)
            image, icons, current = read(runner)
            observed_at = runner.clock()
            view = runner.observe(image=image)
        if current != "coffee_beans" or view.scene != "coffee_beans":
            submitted(count, recipe, None)
            break
        sales = orders.revenue(image, runner.vision, revenue, missed=stalled)
        if sales is None or sales == revenue:
            runner.wait(.12)
            image, icons, current = read(runner)
            if current != "coffee_beans":
                submitted(count, recipe, None)
                break
            sales = orders.revenue(image, runner.vision, revenue, missed=stalled)
        progressed = sales is not None and sales > revenue
        if not goal:
            end, last_timer = orders.peak_deadline(
                observed_at, end, last_timer, peak_seconds(view, image, runner.vision), progressed=progressed
            )
        if progressed:
            revenue, stalled = sales, 0
            fresh = image, icons, current
        else:
            stalled += 1
        submitted(count, recipe, sales)
        amount = f"已提交 {count} 单" + (f" · 营收 {sales} PT" if sales is not None else "")
        # Normal stages have a finite customer list and finish early if it
        # is served. Continue only while a fresh ticket and the panel agree.
        if not goal and revenue >= 25000:
            break
        if stalled >= 3:
            runner.log("PC 工坊连续三单未确认营收增长，暂停配单，等待结算")
            break
        label = "已达标，继续完成剩余订单" if goal and revenue >= goal else "等待订单"
        runner.report(State("coffee_beans", "咖啡工坊 · " + label, amount=amount))
    label = "达标，等待结算" if revenue >= (goal or 25000) else "等待游戏结算"
    amount = f"已提交 {count} 单" + (f" · 营收 {revenue} PT" if revenue else "")
    runner.report(State("coffee_wait", "咖啡工坊 · " + label, "wait", amount=amount))
    return count
