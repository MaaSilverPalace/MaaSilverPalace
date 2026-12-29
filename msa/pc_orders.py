"""PC café. Read the two panels at their own scale and use native button positions."""

import re

import numpy as np
from PIL import Image

from . import orders, pc_coffee, screens
from .flow import Manual
from .pc_ultrawide import coffee_gauge, field_crop, wide_field
from .states import State
from .ui_stability import observation_epoch, stable_pair

COLUMNS = (1004, 1100, 1197)
ROWS = (178, 329, 480)


def board(image):
    """Return only the icon regions, aligned with the shared ticket matcher."""
    if image.size != screens.BASE:
        return None
    result = Image.new("RGB", screens.BASE)
    # PC ticket centres are 133, 201, 269 and 337. Align all four,
    # including narrow milk and syrup bottles, with the shared matcher.
    # The fourth slot straddles the ultrawide HUD seam. Read all four
    # together from the uninterrupted left edge, even when the tail is empty.
    ticket = field_crop(image, (0, 0, 384, 416))
    result.paste(ticket.resize((474, 520)), (36, 0))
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
    from .viewport import ScreenDevice

    runner.wait(0)
    # The 1080p area resize is independent of the OCR engine. ScreenDevice
    # keeps its BGR buffer for the clock and revenue crops on this same frame.
    if isinstance(runner.device, ScreenDevice) and orders._can_resize():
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
    expected = set(selected)
    slots = 6 if panel == "coffee_beans" else 7

    def observe(index):
        if index:
            frame, board, current = read(runner)
        else:
            frame, board = image, icons
            current = orders.panel(icons) if icons is not None else ""
        if not current:
            return None
        if current != panel:
            raise Manual("PC 工坊配单页面变化，未提交")
        checked = {i for i in range(slots) if orders.checked(board, i)}
        if checked - expected:
            raise Manual("PC 工坊出现其他选项，未提交")
        if checked == expected and ready(frame):
            return checked

    if not stable_pair(runner.wait, observe, lambda a, b: a == b, attempts=7, interval=.02):
        raise Manual("PC 工坊未连续确认所选材料和提交按钮")


def _next_ticket(runner, first, end):
    """Check the active customer and each ingredient while the queue is moving."""
    def observe(index):
        if runner.clock() >= end:
            return None
        image, icons, current = read(runner) if index else first
        if not current:
            return None
        if current != "coffee_beans":
            raise Manual("PC 工坊已离开咖啡豆页面，未选择订单")
        if ready(image) or any(orders.checked(icons, i) for i in range(6)):
            raise Manual("PC 工坊已有选项，停止配单")
        normalize_hover(icons)
        ticket = orders.ticket(icons)
        if ticket:
            return icons, ticket, orders.ticket_slots(icons, ticket[0])

    pair = stable_pair(runner.wait, observe, orders.same_ticket, attempts=5, interval=.025)
    return pair[1][:2] if pair else None


def foam_offset(image):
    """Signed distance between the PC milk arrow and the gold band."""
    if image.size != screens.BASE:
        return None
    # Verify the milk pitcher, handle and small gauge badge, not the
    # similarly coloured heat control which occupies the same button.
    roi = np.asarray(coffee_gauge(image).crop((832, 176, 1200, 637)))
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
    view = runner.observe(image=coffee_gauge(image))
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
    last_hit = None
    missing = 0
    heated = False
    while True:
        started = runner.clock()
        image, icons, current = read(runner)
        if current == "coffee_beans" and not ready(image):
            return image, icons, current
        if runner.clock() >= deadline:
            break
        delta = foam_offset(image) if milk and not current else None
        if delta is None:
            previous = None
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
        # A stationary success flash and the receding arrow can both be in
        # the band. Require fresh motion *toward* its centre on the same pass.
        now = runner.clock()
        delay = None
        # Keep the 100 ms lead of the 40 ms PC replay. Compensate only
        # for this wide frame's read time.
        wide = wide_field(image) is not None
        lead = min(.15, max(.10, now - started + .06)) if wide else .10
        # An early wide hit can still coast on the same side of the band.
        # Across the centre the return swing can peak below 45 px.
        same_side = last_hit is not None and delta * last_hit > 0
        if abs(delta) > (45 if wide and same_side else 30):
            last_hit = None
        if last_hit is None and previous is not None:
            offset, stamp = previous
            elapsed = now - stamp
            if 0 < elapsed <= .16 and abs(delta) <= 300 * lead and abs(delta - offset) <= 400 * elapsed + 5:
                delay = orders.foam_delay(offset, delta, elapsed, lead=lead)
        if delay is not None and delay <= .04 and taps < 9:
            runner.wait(delay)
            runner.device.coffee_space()
            taps += 1
            previous = None
            last_hit = delta
            runner.log(f"PC 牛奶打发 · 第 {taps} 次 · 指针偏移 {delta:.0f}")
            runner.wait(.22)
        else:
            if previous is None or abs(delta - previous[0]) >= 6 or now - previous[1] >= .15:
                previous = delta, now
            runner.wait(.01)
    return image, icons, current


def peak_seconds(view, image, vision):
    """Keep the bonus outside the timer crop. OCR can join 0:45+3s as 0:4543s."""
    from .coffee import round_seconds

    remaining = round_seconds(view, minimum=1)
    if remaining is not None:
        return remaining
    if not view.pc or view.scene != "coffee_beans" or image.size != screens.BASE:
        return None
    return _read_clock(image, vision)


def _read_clock(image, vision):
    from maa.pipeline import JOCR, JRecognitionType

    from .vision import as_bgr

    data = as_bgr(image)
    readings = []
    for roi in ((609, 18, 62, 33), (606, 17, 68, 35)):
        hits = vision.recognize(JRecognitionType.OCR, JOCR(roi=roi, only_rec=True, threshold=.93), data)
        if len(hits) != 1 or not (m := re.fullmatch(r"([0-5])[:：]([0-5]\d)", hits[0].text.strip())):
            return None
        readings.append(60 * int(m[1]) + int(m[2]))
    if 0 < readings[0] == readings[1] <= 300:
        return readings[0]


def _bean_labels(image):
    """Sample the five static labels used by pc_coffee.scene, never an order."""
    return np.stack([
        np.asarray(image.crop((x - 30, y - 9, x + 30, y + 9)).convert("L"), np.float32)
        for x, y in ((984, 109), (976, 259), (1004, 228), (1197, 229), (1198, 379))
    ])


def _same_counter(reference, labels):
    # The whole menu can coast 3 px as it opens. Require a single translation
    # for all five captions. Hover can brighten one product, never a heading.
    base = reference[:, :, 4:-4]
    mean = base.mean(axis=(1, 2), keepdims=True)
    centered = base - mean
    contrast = centered.std(axis=(1, 2))
    samples = np.lib.stride_tricks.sliding_window_view(labels, base.shape[2], axis=2)
    samples = samples.transpose(2, 0, 1, 3)
    levels = samples.mean(axis=(2, 3), keepdims=True)
    detail = samples - levels
    sd = detail.std(axis=(2, 3))
    corr = (centered * detail).mean(axis=(2, 3)) / np.maximum(1, contrast * sd)
    offsets = corr.argmax(axis=0)
    # Fractional display scaling can round two neighbours a pixel apart.
    if np.ptp(offsets) > 1:
        return False
    best = offsets, np.arange(len(base))
    delta = np.abs(levels[best] - mean).ravel()
    return bool(delta[:2].max() <= 12 and delta.max() <= 45 and (delta > 12).sum() <= 1
                and np.all(sd[best] > .75 * contrast) and np.all(sd[best] < 1.25 * contrast)
                and corr[best].min() > .85)


def _sale(runner, frame, reference, revenue, stalled, peak):
    """Read this sale, returning None for a gap or False after leaving the counter."""
    image, _, current = frame
    labels = None
    if peak and current == "coffee_beans" and not ready(image):
        labels = _bean_labels(image)
        if reference is not None and not stalled and _same_counter(reference, labels):
            # Matching captions alone do not confirm a sale. Both independent
            # pairs of crops must read the *current* clock and increased total.
            sales = orders.revenue(image, runner.vision, revenue)
            if sales is not None and sales > revenue:
                remaining = _read_clock(image, runner.vision)
                if remaining is not None:
                    return sales, remaining, reference
    view = runner.observe(image=image)
    if current not in ("", "coffee_beans") or view.scene not in ("unknown", "coffee_beans"):
        return False
    if not current or view.scene == "unknown":
        return None
    if labels is not None and labels[:, :, 4:-4].std(axis=(1, 2)).min() < 15:
        labels = None
    sales = orders.revenue(image, runner.vision, revenue, missed=stalled)
    remaining = peak_seconds(view, image, runner.vision) if peak else None
    # A passing frame never becomes a new template by small, cumulative drifts.
    return sales, remaining, reference if reference is not None else labels


def prepare_ticket(runner, icons, ticket):
    """Select and verify one recipe, leaving the final Space press to serve."""
    _, bean = ticket
    original = icons
    image, icons = select(runner, bean, "coffee_beans")
    cup = orders.ticket_cup(original, ticket, icons)
    selected = [bean]
    if cup is not None:
        image, icons = select(runner, cup + 3, "coffee_beans")
        selected.append(cup + 3)
    confirm(runner, image, icons, "coffee_beans", selected)
    beans = icons
    image, icons = select(runner, None, "coffee_mix")
    for attempt in range(2):
        if attempt:
            # The previous ticket may still be sliding away. Re-read once
            # without selecting anything, following only the same bean up.
            runner.wait(.15)
            image, icons, current = read(runner)
            if current != "coffee_mix":
                raise Manual("PC 配料页面已变化，停止配单")
        match = orders.locate_ticket(original, icons, ticket, selected=beans)
        if match is None:
            continue
        normalize_hover(icons)
        extras = orders.ticket_extras(icons, match, cup)
        if extras is not None:
            break
    else:
        raise Manual("PC 工坊未能确认完整订单，停止配单")
    for i in extras:
        if orders.checked(icons, i):
            raise Manual("PC 工坊已有配料，未重复点击")
        image, icons = select(runner, i, "coffee_mix")
    confirm(runner, image, icons, "coffee_mix", extras)
    return orders.recipe_name(bean, cup, extras), 6 in extras


def serve(runner, submitted, goal, *, heat=False, seconds):
    """Issue no input until the PC bean page and the six choice rails agree."""

    end = runner.clock() + (seconds or (45 if not goal else 235 if heat else 86))
    count = revenue = stalled = 0
    last_timer = seconds
    reference = None
    fresh = None
    empty_since = None
    runner.log("PC 工坊 · 按订单图标配单")
    margin = 6 if goal and heat else 2.3
    while runner.clock() < end - margin and count < (16 if goal else 200):
        image, icons, current = fresh or read(runner)
        fresh = None
        found = _next_ticket(runner, (image, icons, current), end - margin)
        if not found:
            # A new customer's ticket can still be sliding in after a sale.
            if empty_since is None:
                empty_since = runner.clock()
            if goal and revenue >= goal and runner.clock() - empty_since > 3:
                break
            runner.wait(.10)
            continue
        icons, ticket = found
        empty_since = None
        epoch = observation_epoch()
        try:
            recipe, milk = prepare_ticket(runner, icons, ticket)
        except Manual:
            if epoch == observation_epoch():
                raise
            # The timer runs in the background. Re-read the whole screen
            # before treating a missing recipe as the end of the round.
            scene = runner.observe().scene
            fading = scene in {"black", "unknown"} and runner.clock() >= end - margin
            if not fading and scene not in {"coffee_score", "coffee_failed", "coffee_result"}:
                raise
            runner.log("窗口恢复后配单已结束或即将到时，停止配单，核对结果")
            break
        if epoch != observation_epoch() and runner.clock() >= end:
            break
        runner.wait(0)
        runner.device.coffee_space()
        count += 1
        runner.log(f"已提交第 {count} 单 · {recipe}")
        frame = after_submit(runner, milk=milk, heat=heat)
        # A success stamp can briefly cover both the menu and the digits.
        # Do not press Space again. Re-read the same frame's clock and sale.
        for attempt in range(3):
            if attempt:
                runner.wait(.12)
                frame = read(runner)
            observed_at = runner.clock()
            sale = _sale(runner, frame, reference, revenue, stalled, not goal)
            if sale is False or (sale and (attempt or sale[0] not in (None, revenue))):
                break
        if not sale:
            submitted(count, recipe, None)
            break
        sales, remaining, reference = sale
        progressed = sales is not None and sales > revenue
        if not goal:
            end, last_timer = orders.peak_deadline(
                observed_at, end, last_timer, remaining, progressed=progressed
            )
        if progressed:
            revenue, stalled = sales, 0
            fresh = frame
        else:
            stalled += 1
        submitted(count, recipe, sales)
        amount = f"已提交 {count} 单" + (f" · 营收 {sales} PT" if sales is not None else "")
        # Normal stages have a finite customer list and finish early if it
        # is served. Continue only while a fresh ticket and the panel agree.
        if not goal and revenue >= orders.PEAK_TARGET:
            break
        if stalled >= 3:
            runner.log("PC 工坊连续三单未确认营收增长，暂停配单，等待结算")
            break
        label = "已达标，继续完成剩余订单" if goal and revenue >= goal else "等待订单"
        runner.report(State("coffee_beans", "咖啡工坊 · " + label, amount=amount))
    label = "达标，等待结算" if revenue >= (goal or orders.PEAK_TARGET) else "等待游戏结算"
    amount = f"已提交 {count} 单" + (f" · 营收 {revenue} PT" if revenue else "")
    runner.report(State("coffee_wait", "咖啡工坊 · " + label, "wait", amount=amount))
    return count
