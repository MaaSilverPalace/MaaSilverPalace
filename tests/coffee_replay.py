"""Synthetic cafe screens and a clocked runner shared by service and payout tests."""

from types import SimpleNamespace

import pytest
from PIL import Image

from msa import coffee
from msa.ledger import Ledger
from msa.viewport import BASE
from msa.vision import Hit, View


def h(text, x, y, icon=""):
    return Hit(text, (x - 9, y - 8, 18, 16), 1, icon)


def menu(stage, record="暂无记录", lit=True, have=300):
    view = View(
        BASE,
        [
            h("咖啡工坊", 163, 44),
            h("日常营业", 181, 92),
            h("营业目标", 542, 334),
            h("营业奖励", 541, 482),
            h(stage.name, *stage.menu),
            h(stage.name, stage.title_x, 202),
            h("历史最高营收额", 571, 254),
            h(f"达到{stage.goal}营收", 575, 377),
            h("开始制作", 1036, 616),
            h(record, 883, 255),
        ],
    )
    screen = Image.new("RGB", BASE)
    y = stage.menu[1]
    screen.paste((242, 214, 151) if lit else (120, 120, 120), (245, y - 5, 325, y + 26))
    screen.paste("white", (993, 600, 1080, 630))
    coffee.add_fields(
        view,
        lambda rect: {
            1002: f"{have}/300",
            stage.price_x: str(stage.reward),
            848: record,
            994: "开始制作",
        }[rect[0]],
        screen,
    )
    return view


def outcome():
    result = View(
        BASE,
        [
            h("营业完成", 640, 156),
            h("经营评分", 556, 197),
            h("跳过", 427, 663),
            h("领取奖励", 851, 663),
            h("有营业奖励需要耗费空闲行程领取", 640, 448),
        ],
    )
    coffee.add_fields(result, lambda rect: "15" if rect[0] == 877 else "300/300")
    return result


def drops():
    return View(
        BASE,
        [
            h("营业完成", 639, 156),
            h("经营评分", 556, 196),
            h("获得道具", 639, 267),
            h("退出", 427, 664),
            h("重新挑战", 851, 663),
            h("首通", 615, 306),
            h("首通", 735, 306),
            h("20", 580, 415),
            h("10", 700, 415),
        ],
    )


def details():
    return View(
        BASE,
        [
            h("道具详情", 294, 112),
            h("当前拥有数量", 378, 406),
            h("反应釜晶体", 597, 168),
            h("货币", 999, 171),
            h("62", 379, 435),
        ],
    )


def fake_run(tmp_path, **options):
    stage = coffee.STAGES["challenge"]
    book = Ledger("test", lambda *a, **k: None, tmp_path)
    before, _ = coffee.info(menu(stage), stage.id, True)
    plan = book.preview(
        "coffee",
        coffee.REPLAY,
        before,
        "preview",
        {"stage": stage.id, "allowFirst": True, **options},
        replay=True,
    )
    row = book.save(plan, "pending", "in progress")
    device = SimpleNamespace(
        foreground=lambda: True, tap=lambda *a: pytest.fail("unexpected tap")
    )
    runner = SimpleNamespace(
        emit=book.emit,
        device=device,
        wait=lambda _: None,
        last_state=SimpleNamespace(mode="ready"),
    )
    return stage, book, row, runner


def peak_card(*, score=25080, count=None, offset=0):
    hits = [
        h("营业完成", 640, 156 + offset), h("经营评分", 640, 324 + offset),
        h(str(score), 639, 360 + offset), h("完成订单数量", 443, 457 + offset),
        h("完成时间", 827, 457 + offset), h("点击空白处继续", 640, 675 + offset),
    ]
    if count is not None:
        hits.append(h(str(count), 443, 494 + offset))
    return View(BASE, hits)


def peak_result(counter, cost, have=247):
    result = View(BASE, [
        h("营业完成", 639, 156), h("获得道具", 639, 252), h(counter, 640, 415),
        h("跳过并退出", 357, 663), h("重新挑战", 640, 663), h("领取奖励", 922, 663),
        h("有营业奖励需要耗费空闲行程领取，可能获得", 640, 451),
    ])
    coffee.add_fields(result, lambda rect: {
        1002: f"{have}/300", 1097: f"{have}/300", 954: str(cost)[-1:], 948: str(cost)
    }[rect[0]])
    return result
