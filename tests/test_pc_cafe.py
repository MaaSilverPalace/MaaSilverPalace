"""Replay PC shop text anchors with no real inputs or account changes."""

from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from msa import coffee, orders, pc_coffee, pc_orders
from msa.flow import Manual
from tests.test_pc_adaptation import replay
from tests.test_pc_layout import hit, page


def menu(peak=False):
    labels = [
        ("咖啡工坊", 97, 35),
        ("日常营业", 123, 87),
        ("峰值营业", 294, 87),
        ("历史最高营收额", 669, 271),
        ("营业奖励", 649, 462),
        ("117/300", 1096, 40),
        ("940PT", 973, 269),
        ("开始制作", 1107, 636),
    ]
    if peak:
        labels.extend([("峰值营业", 850, 179), ("2", 1157, 231)])
    else:
        labels.extend(
            [
                ("营业目标", 622, 348),
                ("入门指南", 107, 166),
                ("入门指南", 641, 189),
                ("达到250营收", 658, 390),
                ("4", 773, 191),
            ]
        )
    v = page(*labels)
    coffee.add_fields(v, lambda rect: "2" if peak else "4")
    return v


@pytest.mark.parametrize("peak", [True, False])
def test_pc_menu_prices_and_no_touch_fallback(peak):
    v = menu(peak)
    before, point = coffee.info(v, "peak" if peak else "intro")
    assert before["have"] == 117 and before["cost"] == (2 if peak else 4)
    assert before["score"] == 940 and point == (1107, 636)
    assert not coffee.selected(replace(v, pc=False))
    changed = replace(v, hits=[h for h in v.hits if not h.icon])
    coffee.add_fields(changed, lambda _: "99")
    with pytest.raises(Manual):
        coffee.info(changed, "peak" if peak else "intro")


def test_pc_switch_tabs_uses_detected_label():
    v = menu()
    r, taps = replay(v, v, v, menu(True))
    coffee.prepare(r, coffee.STAGES["peak"])
    assert taps == [(294, 87)]


def test_pc_result_uses_independent_price_and_buttons():
    result = page(
        ("营业完成", 640, 139),
        ("经营评分", 570, 192),
        ("跳过并退出", 402, 655),
        ("重新挑战", 639, 656),
        ("领取奖励", 877, 655),
        ("117/300", 1138, 40),
        ("需要耗费空闲行程领取", 640, 537),
        ("4", 911, 614),
    )
    assert pc_coffee.result_layout(result) == "exit"
    coffee.add_fields(result, lambda _: "4")
    assert coffee.settlement(result) == ({"have": 117, "rewardCost": 4}, (402, 655))
    assert coffee.settlement(result, claim=True)[1] == (877, 655)
    with pytest.raises(Manual):
        coffee.settlement(result, price=6, claim=True)
    result.hits.append(hit("领取奖励", 875, 655))
    with pytest.raises(Manual):
        coffee.settlement(result, claim=True)


def compact_peak(*extra, digits=("2", "2")):
    v = page(
        ("咖啡工坊", 105, 42),
        ("日常营业", 118, 81),
        ("峰值营业", 280, 81),
        ("峰值营业", 905, 163),
        ("历史最高营收额", 902, 251),
        ("营业奖励", 878, 369),
        ("202/300+", 1096, 40),
        ("1240.PT", 1145, 251),
        ("开始营业", 1107, 636),
        ("在传声管咖啡厅，购买部分饮品（基本为当季新品）可获得积", 1044, 273),
        ("分，用于兑换传声管咖啡厅的特色茶具。但在某些时间段，会", 1044, 292),
        ("特许购买所有饮品都能获得积分，因此许多顾客会特意挑这个", 1044, 312),
        *extra,
    )
    price = {(1189, 199, 20, 20): digits[0], (1191, 198, 17, 22): digits[1]}
    coffee.add_fields(v, price.get)
    return v


def test_pc_compact_peak_reads_balance_and_distinguishes_story_from_prompt():
    before, button = coffee.info(compact_peak(), "peak")
    assert (before["have"], before["cost"], before["score"]) == (202, 2, 1240)
    assert button == (1107, 636)
    for message in ("购买饮品", "兑换茶具", "支付", "消耗晶体"):
        with pytest.raises(Manual):
            coffee.info(compact_peak((message, 640, 360)), "peak")


def test_pc_compact_peak_rejects_conflicting_prices_or_partial_story():
    partial = compact_peak()
    partial.hits = [h for h in partial.hits if h.point != (1044, 292)]
    for v in (partial, compact_peak(digits=("2", "3")), compact_peak(("5", 1198, 209))):
        with pytest.raises(Manual):
            coffee.info(v, "peak")


def test_pc_order_panels_match_synthetic_ticket_at_native_scale():
    frame = Image.new("RGB", (1280, 720))
    assert pc_orders.board(frame.resize((1024, 576))) is None
    assert not pc_orders.ready(frame)
    assert not orders.panel(pc_orders.board(frame))
    rng = np.random.default_rng(12)
    for y in pc_orders.ROWS[:2]:
        for x in pc_orders.COLUMNS:
            icon = Image.fromarray(rng.integers(0, 255, (9, 8, 3), dtype=np.uint8))
            frame.paste(icon.resize((52, 58)), (x - 26, y - 29))
            if x == pc_orders.COLUMNS[1]:
                frame.paste(icon.resize((38, 44)), (114 if y == 178 else 182, 155))
    icons = pc_orders.board(frame)
    y, bean = orders.ticket(icons)
    assert abs(y - 221) <= 2 and bean == 1
    assert orders.ingredients(icons, y, False) == [1]
