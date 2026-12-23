"""PC café. Read the two panels at their own scale and use native button positions."""

import numpy as np
from PIL import Image

from . import orders, screens
from .flow import Manual
from .states import State

COLUMNS = (1004, 1100, 1197)
ROWS = (178, 329, 480)
CONFIRM = (1119, 658)


def board(image):
    """Return only the icon regions, aligned with the shared ticket matcher."""
    if image.size != screens.BASE:
        return None
    result = Image.new("RGB", screens.BASE)
    result.paste(image.crop((0, 0, 384, 416)).resize((480, 520)), (32, 0))
    result.paste(image.crop((944, 0, 1264, 536)).resize((400, 670)), (860, 0))
    return result


def ready(image):
    # Disabled captions and the decorative outline are still visible.
    area = np.asarray(image.crop((1096, 649, 1146, 668)))
    return (area.min(axis=2) > 165).sum() > 55


def read(runner):
    runner.wait(0)
    image = runner.device.screenshot()
    icons = board(image)
    return image, icons, orders.panel(icons) if icons else ""


def select(runner, index, expected):
    if index is None:
        point = CONFIRM
    else:
        point = COLUMNS[index % 3], ROWS[index // 3]
    runner.wait(0)
    runner.device.tap(*point)
    runner.wait(.065)
    for _ in range(10):
        image, icons, current = read(runner)
        if current == expected and (
            index is None or orders.checked(icons, index)
        ):
            return image, icons
        runner.wait(.03)
    raise Manual("PC 工坊未确认选项变化，未重复点击")


def confirm(runner, image, icons, panel, selected):
    for _ in range(6):
        if orders.panel(icons) != panel or not all(orders.checked(icons, i) for i in selected):
            break
        if ready(image):
            return
        runner.wait(.04)
        image, icons, _ = read(runner)
    raise Manual("PC 工坊未确认所选材料或提交按钮")


def serve(runner, submitted, goal, *, seconds):
    """Issue no input until the PC bean page and the six choice rails agree."""
    from .coffee import round_seconds

    end = runner.clock() + (seconds or (86 if goal else 45))
    count = 0
    runner.log("PC 工坊 · 按订单图标配单")
    while runner.clock() < end - 2.3 and (not goal or count < 16):
        image, icons, current = read(runner)
        if current != "coffee_beans":
            break
        if ready(image) or any(orders.checked(icons, i) for i in range(6)):
            raise Manual("PC 工坊已有选项，停止配单")
        ticket = orders.ticket(icons)
        if not ticket:
            runner.wait(.10)
            continue
        y, bean = ticket
        beans = orders.choices(icons, 222)
        cups = orders.ingredients(icons, y, False)
        if len(cups) > 1:
            raise Manual("PC 工坊杯型不明确，停止配单")
        cup = cups[0] if cups else 0
        select(runner, bean, current)
        image, icons = select(runner, cup + 3, current)
        confirm(runner, image, icons, current, [bean, cup + 3])
        image, icons = select(runner, None, "coffee_mix")
        source = np.asarray(icons.crop((0, 0, 224, 488)), np.int16)
        distances = orders.find_icons(source, (199, 201), beans, 178, 464)[:, bean]
        match = orders.match_row(distances, y)
        if match is None:
            raise Manual("PC 工坊订单已变化，停止配单")
        extras = orders.ingredients(icons, match, True)
        if len(set(extras)) != len(extras) or sum(3 <= i < 6 for i in extras) > 1:
            raise Manual("PC 工坊配料不明确，停止配单")
        for i in extras:
            if orders.checked(icons, i):
                raise Manual("PC 工坊已有配料，未重复点击")
            image, icons = select(runner, i, "coffee_mix")
        confirm(runner, image, icons, "coffee_mix", extras)
        runner.wait(0)
        runner.device.tap(*CONFIRM)
        count += 1
        recipe = "、".join([orders.BEANS[bean], orders.CUPS[cup], *(orders.MIX[i] for i in extras)])
        runner.log(f"已提交第 {count} 单 · {recipe}")
        runner.wait(.25)
        for _ in range(12):
            image, icons, current = read(runner)
            if current == "coffee_beans" and not ready(image):
                break
            runner.wait(.07)
        view = runner.observe(image=image)
        submitted(count, recipe, None)
        if current != "coffee_beans" or view.scene != "coffee_beans":
            break
        remaining = round_seconds(view, minimum=1)
        if remaining is not None and abs(runner.clock() + remaining - end) < 10:
            end = runner.clock() + remaining
        runner.report(State("coffee_beans", "咖啡工坊 · 等待订单", amount=f"已提交 {count} 单"))
    return count
