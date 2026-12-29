"""Replay PC shop text anchors with no real inputs or account changes."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from msa import (
    coffee,
    coffee_view,
    mission,
    orders,
    pc,
    pc_coffee,
    pc_hud,
    pc_orders,
    pc_ui,
)
from msa.adb import DeviceError
from msa.flow import Manual
from msa.ledger import Ledger
from msa.states import State
from msa.viewport import ScreenDevice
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


@pytest.mark.parametrize("other", [False, True])
def test_pc_shop_uses_the_paired_crop_only_after_a_fresh_pair(other):
    from tests.test_pc_gate_arrival import arrival, world

    def prompt(label):
        view = world(("F", 631, 375))
        crops = {(705, 365): label, (706, 367): label}
        pc_ui.enrich(view, Image.new("RGB", view.size), lambda rect, *_: crops.get(rect[:2], ""))
        return view

    shop = prompt("咖啡工坊")
    assert coffee.counter(shop).score == pc_hud.PROMPT_SCORE
    gap = prompt("对话") if other else world(("咖啡工坊", 731, 375))
    runner, actions = arrival(shop, shop, gap, shop, shop, menu())
    if other:
        with pytest.raises(Manual, match="交互目标已变化"):
            coffee.prepare(runner, coffee.STAGES["intro"])
        assert not actions
    else:
        coffee.prepare(runner, coffee.STAGES["intro"])
        assert actions == [(5, "F")]


@pytest.mark.parametrize("dy", [0, 9, -12, 36])
def test_pc_machine_camera_height_keeps_the_observed_box(monkeypatch, dy):
    from msa import party, pc_anchors
    from tests.test_pc_gate_arrival import world

    x, y, pixels = pc_anchors._anchor("coffee_machine")
    frame = Image.new("RGB", (1280, 720))
    frame.paste(Image.fromarray(pixels), (x, y + dy))
    monkeypatch.setattr(pc_ui, "_compass", lambda _: True)
    monkeypatch.setattr(party, "pc_reserves", lambda _: [1, 2])
    view = world()
    pc_ui._world_icons(view, frame)
    machine = coffee_view.shop_machine(view)
    if dy == 36:
        assert not machine
    else:
        assert machine.box == (x, y + dy, pixels.shape[1], pixels.shape[0])


@pytest.mark.parametrize("arrived", [False, True])
def test_pc_machine_allows_one_walk_but_never_substitutes_for_the_counter(arrived):
    from msa import coffee_view
    from tests.pipeline_daily_replay import _make_runner
    from tests.test_pc_gate_arrival import world

    machine = hit("咖啡机", 665, 136, "coffee_machine")
    far = world()
    far.hits.append(machine)
    other = world(("F", 630, 375), ("对话", 730, 375))
    other.hits.append(machine)
    assert not coffee_view.shop_anchor(other)
    near = world(("F", 630, 375), ("咖啡工坊", 731, 375))
    frames = [far] * 3 + ([near, near, near, menu()] if arrived else [far])
    runner, dev, _, _ = _make_runner(frames, is_pc=True)
    dev.walk = lambda *args: dev.inputs.append(args)
    dev.interact = lambda: dev.inputs.append("F")
    if arrived:
        coffee.prepare(runner, coffee.STAGES["intro"])
        assert dev.inputs == [(0, -100, 430), "F"]
    else:
        with pytest.raises(Manual):
            coffee.prepare(runner, coffee.STAGES["intro"])
        assert dev.inputs == [(0, -100, 430)]


@pytest.mark.parametrize("text", ["咖工坊", "咖工", "啡坊"])
def test_pc_counter_recovers_only_with_the_full_label_after_dropped_glyphs(text):
    from tests.test_pc_gate_arrival import arrival, world

    def prompt(dx):
        return world(("F", 630, 375), (text, 733 + dx, 376))

    full = prompt(0)
    crops = {(705, 365), (706, 367)}
    pc_ui.enrich(full, Image.new("RGB", full.size),
                 lambda rect, *_: "咖啡工坊" if rect[:2] in crops else "")
    partial = prompt(1)
    assert not coffee.counter(partial)
    runner, actions = arrival(full, full, partial, full, full, menu())
    coffee.prepare(runner, coffee.STAGES["intro"])
    assert actions == [(5, "F")]


@pytest.mark.parametrize("text,x", [("工咖", 733), ("咖啡机", 733), ("咖工", 775)])
def test_pc_counter_does_not_ignore_another_caption(text, x):
    from tests.test_pc_gate_arrival import arrival, world

    shop = world(("F", 630, 375), ("咖啡工坊", 735, 375), (text, x, 375))
    runner, actions = arrival(shop, shop, shop, menu())
    with pytest.raises(Manual, match="交互目标已变化"):
        coffee.prepare(runner, coffee.STAGES["intro"])
    assert not actions


@pytest.mark.parametrize("score,x,review,ok", [
    (.87, 706, "咖啡工坊", True), (.97, 706, "咖啡工坊", False),
    (.87, 743, "咖啡工坊", False), (.87, 706, "", False), (.87, 706, "对话", False),
])
def test_pc_counter_checks_a_weak_overlapping_read_on_the_original_row(score, x, review, ok):
    from msa.vision import Hit
    from tests.test_pc_gate_arrival import arrival, world

    shop = world(("F", 630, 375))
    shop.hits.append(Hit("咖工城", (x, 370, 54, 9), score))
    crops = {(705, 365): "咖啡工坊", (706, 367): "咖啡工坊", (704, 366): review}
    pc_ui.enrich(shop, Image.new("RGB", shop.size), lambda box, *_: crops.get(box[:2], ""))
    runner, actions = arrival(shop, shop, shop, menu())
    if ok:
        coffee.prepare(runner, coffee.STAGES["intro"])
        assert actions == [(3, "F")]
    else:
        with pytest.raises(Manual, match="交互目标已变化"):
            coffee.prepare(runner, coffee.STAGES["intro"])
        assert not actions


def test_pc_shop_navigation_accepts_the_same_score_as_the_menu():
    from tests.test_pc_adaptation import cafe_pages
    from tests.test_pc_adaptation import menu as game_menu
    from tests.test_pc_gate_arrival import world

    pages = [game_menu(), *cafe_pages()]
    shop = world(("F", 630, 374), ("咖啡工坊", 731, 375))
    leave = page(("结束经营", 640, 276), ("是否退出咖啡工坊？", 640, 350),
                 ("返回", 525, 426), ("退出", 754, 426))
    pages.extend([shop, menu(), menu(True), leave])
    for view, label in zip(pages, ("城中动向", "万能事务", "咖啡工坊", "快速移动",
                                   "咖啡工坊", "峰值营业", "日常营业", "退出"), strict=True):
        view.hits = [replace(h, score=.90) if h.text == label else h for h in view.hits]
    r, taps = replay(*(view for view in pages for _ in range(3)), world())
    coffee.prepare(r, coffee.STAGES["peak"])
    coffee.exit_menu(r)
    assert taps == [(300, 398), (640, 267), (121, 522), (1079, 657), "F", (294, 87), "Esc", (754, 426)]


def test_pc_switch_tabs_rechecks_after_label_fades():
    v = menu()
    gap = replace(v, hits=[h for h in v.hits if h.text != "峰值营业"])
    settling = replace(v, hits=gap.hits + [hit("峰值营业", 294, 90)])
    settled = replace(v, hits=gap.hits + [hit("峰值营业", 301, 87)])
    r, taps = replay(v, v, gap, settling, settled, menu(True))
    coffee.prepare(r, coffee.STAGES["peak"])
    assert taps == [(301, 87)]


def test_wide_tab_still_rejects_continuous_motion():
    v = menu()
    other = replace(v, hits=[h for h in v.hits if h.text != "峰值营业"] + [hit("峰值营业", 314, 87)])
    r, taps = replay(v, *([v, other] * 3))
    with pytest.raises(Manual):
        coffee.prepare(r, coffee.STAGES["peak"])
    assert not taps


@pytest.mark.parametrize("change", ["missing", "duplicate", "overlay", "other_page"])
def test_pc_switch_tabs_rejects_unconfirmed_label(change):
    v = menu()
    if change == "missing":
        changed = replace(v, hits=[h for h in v.hits if h.text != "峰值营业"])
    elif change == "duplicate":
        changed = replace(v, hits=v.hits + [replace(hit("峰值营业", 295, 87), score=.90)])
    elif change == "overlay":
        changed = replace(v, hits=v.hits + [hit("确认购买", 750, 450)])
    else:
        changed = menu(True)
    frames = [changed] * (5 if change == "missing" else 1)
    r, taps = replay(v, v, *frames, v, v, menu(True))
    with pytest.raises(Manual):
        coffee.prepare(r, coffee.STAGES["peak"])
    assert not taps


@pytest.mark.parametrize("offset", [0, 80])
def test_ticket_icon_joined_to_balance_needs_two_matching_full_width_crops(offset):
    label = replace(hit("-14/300+", 1118 + offset, 39), score=.841)
    if offset:
        view = page(("营业完成", 640, 139), ("经营评分", 570, 192),
                    ("跳过并退出", 402, 655), ("重新挑战", 639, 656),
                    ("领取奖励", 877, 655), ("需要耗费空闲行程领取", 640, 537))
    else:
        view = menu()
        view = replace(view, hits=[h for h in view.hits if not h.icon and "/300" not in h.text])
    view.hits.append(label)
    read = {(1086 + offset, 30, 62, 21): "14/300", (1084 + offset, 29, 64, 23): "14/300"}
    assert pc_coffee._balance(view, read.get).text == "14/300"
    for bad in ("114/300", "4/300", "", "14/300+"):
        read[(1084 + offset, 29, 64, 23)] = bad
        assert pc_coffee._balance(view, read.get) is None
    view.hits.append(hit("114/300", 1118 + offset, 39))
    assert pc_coffee._balance(view, lambda _: "14/300") is None


def test_post_receipt_balance_must_be_consecutive_after_missing_frame():
    first = menu()
    missing = replace(first, hits=[h for h in first.hits if h.icon != "schedule"])
    before = replace(missing, hits=[*missing.hits, hit("13/300", 1118, 39, "schedule")])
    settled = replace(missing, hits=[*missing.hits, hit("14/300", 1118, 39, "schedule")])
    runner, taps = replay(before, missing, settled, settled)
    assert coffee._stable_schedule(runner, coffee._menu_balance) == (14, (0, 0))
    assert not taps
    for frames in ((first, settled), (first, missing, settled, settled), (missing,) * 6):
        runner, taps = replay(*frames)
        with pytest.raises(Manual):
            coffee._stable_schedule(runner, coffee._menu_balance)
        assert not taps


@pytest.mark.parametrize("score", [.85, .99])
def test_peak_ticket_leading_zero_still_requires_two_matching_crops(score):
    label = replace(hit("090/300+", 1119, 39), score=score)
    view = menu(peak=True)
    view.hits[:] = [h for h in view.hits if "/300" not in h.text] + [label]
    read = {(1086, 30, 62, 21): "90/300", (1084, 29, 64, 23): "90/300"}
    assert pc_coffee._balance(view, read.get).text == "90/300"
    for bad in ("190/300", "9/300", "", "90/300+"):
        read[(1084, 29, 64, 23)] = bad
        assert pc_coffee._balance(view, read.get) is None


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


@pytest.mark.parametrize("field", ["coffee_best", "coffee_start", "coffee_cost", "schedule"])
def test_peak_history_fade_drops_stale_start_but_keeps_the_price_guard(field):
    ready = compact_peak()
    missing = replace(ready, hits=[h for h in ready.hits if h.icon != field])
    moved = replace(ready, hits=[hit(h.text, 1110, 635, h.icon) if h.icon == "coffee_start"
                                else h for h in ready.hits])

    def read(view):
        return coffee.info(view, "peak")

    runner, taps = replay(ready, missing, ready, moved)
    assert coffee._stable_schedule(runner, read)[1] == (1110, 635)
    assert not taps
    price = replace(missing, hits=[*missing.hits, hit("4", 1198, 209, "coffee_cost")])
    conflict = replace(ready, hits=[*ready.hits, hit("987PT", 1145, 251, "coffee_best")])
    for frames in ((missing,) * 6, (ready, price, ready, ready), (ready, conflict, ready, ready)):
        runner, taps = replay(*frames)
        with pytest.raises(Manual):
            coffee._stable_schedule(runner, read)
        assert not taps


def test_pc_compact_peak_rejects_conflicting_prices_or_partial_story():
    partial = compact_peak()
    partial.hits = [h for h in partial.hits if h.point != (1044, 292)]
    for v in (partial, compact_peak(digits=("2", "3")), compact_peak(("5", 1198, 209))):
        with pytest.raises(Manual):
            coffee.info(v, "peak")


@pytest.mark.parametrize("extra", [("4", 1159, 233), ("98/300", 1098, 40)])
def test_pc_peak_does_not_retry_a_conflicting_price_or_balance(extra):
    ready = menu(True)
    conflict = replace(ready, hits=[h for h in ready.hits if not h.icon] + [hit(*extra)])
    coffee.add_fields(conflict, lambda _: "2")
    runner, taps = replay(ready, conflict, ready, ready)
    with pytest.raises(Manual, match="行程|标价"):
        coffee._stable_schedule(runner, lambda f: coffee.info(f, "peak"))
    assert not taps


def test_pc_peak_waits_for_shop_and_tolerates_title_score_on_the_active_tab():
    ready = compact_peak()
    weak = replace(ready, hits=[replace(h, score=.91) if h.point == (905, 163) else h
                                for h in ready.hits])
    assert weak.scene == "coffee_peak"
    runner, taps = replay(page(), weak, ready, ready)
    coffee.prepare(runner, coffee.STAGES["peak"])
    assert not taps and runner.clock() < 4


def test_cpu_cafe_story_missing_one_glyph_never_exempts_an_actual_purchase():
    scene = compact_peak()
    scene.hits = [
        replace(h, text=h.text.replace("咖啡厅", "咖厅").replace("用于", "于").replace("特色", "特"))
        for h in scene.hits
    ]
    assert coffee.info(scene, "peak")[0]["cost"] == 2
    for prompt in ("购买", "兑换", "领取", "支付"):
        with pytest.raises(Manual):
            coffee.info(replace(scene, hits=scene.hits + [hit(prompt, 1044, 292)]), "peak")


def compact_daily(*extra, lit=True, unlocked=True, record="1788PT", balance="202/300+"):
    frame = Image.new("RGB", (1280, 720))
    if unlocked:
        frame.paste((225, 203, 174), (225, 580, 290, 606))
    if lit:
        frame.paste("white", (1080, 612, 1140, 627))
    v = page(
        ("咖啡工坊", 105, 42), ("日常营业", 118, 81), ("峰值营业", 280, 81),
        ("理论与实践", 95, 580), ("理论与实践", 442, 169),
        ("历史最高营收额", 431, 211), (record, 679, 212),
        ("需要通关前置关卡", 440, 241), ("营业目标", 407, 275),
        ("达到1,000营收", 428, 309), ("营业奖励", 407, 390),
        ("20", 556, 170), ("开始制作", 1111, 620), (balance, 1126, 39),
        *extra,
    )
    coffee.add_fields(v, lambda _: "20", frame)
    return v


def test_pc_cleared_daily_has_a_static_grey_prerequisite_caption():
    before, point = coffee.info(compact_daily(), "theory")
    assert before == {"item": "理论与实践", "have": 202, "score": 1788, "goal": 1000, "cost": 20}
    assert point == (1111, 620)
    first = compact_daily(record="暂无记录")
    with pytest.raises(Manual, match="首通"):
        coffee.info(first, "theory")
    assert coffee.info(first, "theory", True)[0]["score"] is None
    for view in (
        compact_daily(lit=False), compact_daily(unlocked=False),
        compact_daily(("需要通关前置关卡", 640, 360)),
        compact_daily(("未解锁", 1110, 614)),
        compact_daily(("购买", 640, 360)),
        compact_daily(("确认", 640, 360)),
    ):
        with pytest.raises(Manual):
            coffee.info(view, "theory", True)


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


@pytest.mark.parametrize("occupied", [True, False])
def test_wide_ticket_uses_the_fourth_slot_instead_of_background(occupied):
    from msa.viewport import Viewport

    raw = Image.new("RGB", (1720, 720), "#161616")
    raw.paste("white", (30, 138, 100, 220))
    # The same normalized position samples the moving machine 220px to the right.
    x = 337 if occupied else 557
    for i in range(-15, 16, 4):
        raw.paste("white", (x + i, 154, x + i + 2, 201))
    frame = Viewport.detect(raw, pc=True).image(raw)
    icons = pc_orders.board(frame)
    assert bool(orders.slot_occupied(icons, 452, 221)) is occupied


def test_pc_cup_does_not_match_the_blank_after_a_syrup(monkeypatch):
    # Distances on a live ticket for 酒香型、大杯、经典香草. Its last,
    # empty slot scored as a small cup while the cursor lit the large cup.
    distances = {
        284: [53.9, 55.3, 27.9],
        368: [41.0, 44.3, 54.8],
        452: [29.3, 38.9, 58.4],
    }
    frame = Image.new("RGB", (1280, 720))

    def scores(_, centers, templates, lo, hi):
        if centers == (199, 201):
            result = np.full((hi - lo + 1, 3), 100)
            result[372 - lo, 1] = 12
            return result
        x = centers[0] + 1
        if len(templates) == 3:
            return np.array([distances[x]])
        return np.array([[100, 100, 100, 12 if x == 368 else 100, 100, 100]])

    monkeypatch.setattr(orders, "find_icons", scores)
    monkeypatch.setattr(orders, "snow_top", lambda *_: False)
    monkeypatch.setattr(pc_orders, "select", Mock(return_value=(frame, frame)))
    monkeypatch.setattr(pc_orders, "confirm", Mock())
    assert orders.ingredients(frame, 372, False) == [2, 0]
    runner, _ = replay()
    assert pc_orders.prepare_ticket(runner, frame, (372, 1)) == ("酒香型、大杯、经典香草", False)
    assert [call.args[1] for call in pc_orders.select.call_args_list] == [1, 5, None, 3]


def test_pc_medium_cup_obscured_by_hover_uses_original_ticket(monkeypatch):
    # On ticket 83 the cursor was still highlighting the middle cup.
    # The ticket then slid from y=371 to y=231 while selecting wood beans.
    first = Image.new("RGB", (1280, 720))
    bean = first.copy()
    bean.paste("white", (860, 360, 1240, 450))
    mix = first.copy()
    calls = []

    def scores(_, centers, templates, lo, hi):
        if centers == (199, 201):
            distances = np.full((hi - lo + 1, 3), 100)
            distances[231 - lo, 2] = 12
            return distances
        if len(templates) == 3:
            calls.append((centers, lo, hi))
            return np.array([[30.56, 11.75, 54.15] if templates.mean() > 200 else [29.78, 27.48, 48.4]])
        return np.full((1, 6), 100)

    monkeypatch.setattr(orders, "find_icons", scores)
    monkeypatch.setattr(orders, "snow_top", lambda *_: False)
    monkeypatch.setattr(pc_orders, "select", Mock(side_effect=[(bean, bean), (bean, bean), (mix, mix)]))
    monkeypatch.setattr(pc_orders, "confirm", Mock())
    runner, taps = replay()
    assert pc_orders.prepare_ticket(runner, first, (371, 2)) == ("木香型、中杯", False)
    assert calls == [((283, 285), 366, 376)] * 2
    assert [call.args[1] for call in pc_orders.select.call_args_list] == [2, 4, None]
    assert not taps


def test_pc_confirm_requires_both_lit_edges_and_caption_without_space_hint():
    img = Image.new("RGB", (1280, 720))
    img.paste("white", (1060, 644, 1094, 672))
    assert not pc_orders.ready(img)
    img.paste("#dfa251", (1018, 640, 1182, 641))
    img.paste("#dfa251", (1018, 677, 1182, 678))
    assert not pc_orders.ready(img)
    img.paste("#f6aa58", (1102, 654, 1129, 657))
    assert pc_orders.ready(img)
    img.paste("black", (1018, 640, 1182, 641))
    assert not pc_orders.ready(img)


def test_pc_hover_does_not_change_the_template_or_mask_the_check():
    img = Image.new("RGB", (1280, 720), "#1e1e1e")
    img.paste("#464646", (891, 373, 975, 452))
    img.paste("#649bfa", (935, 400, 940, 421))
    img.paste("white", (965, 371, 977, 382))
    pc_orders.normalize_hover(img)
    assert img.getpixel((937, 411)) == (60, 115, 210)
    assert img.getpixel((1057, 411)) == (30, 30, 30)
    assert orders.checked(img, 3)


def test_pc_heat_uses_space_only_on_unique_controls():
    runner, taps = replay()
    runner.device.coffee_space = taps.append
    view = page(("精确火候", 924, 298), ("火候控制", 1151, 675))
    assert view.scene == "coffee_heat"
    assert pc_orders.heat_control(runner, view)
    assert taps == [859]
    for extra in (("精确火候", 924, 261), ("确认", 640, 360), ("火候控制", 1151, 675)):
        assert not pc_orders.heat_control(runner, replace(view, hits=[*view.hits, hit(*extra)]))
    assert not pc_orders.heat_control(runner, replace(view, pc=False))
    assert taps == [859]


def test_pc_space_requires_current_viewport_and_bounded_duration():
    device = pc.PCDevice.__new__(pc.PCDevice)
    device.channel = Mock()
    device.screenshot = lambda: Image.new("RGB", (1920, 1080))
    screen = ScreenDevice(device)
    with pytest.raises(DeviceError):
        screen.coffee_space()
    screen.screenshot()
    for invalid in (0, True, 1231, 75.5):
        with pytest.raises(DeviceError):
            screen.coffee_space(invalid)
    device.channel.hold.assert_not_called()
    screen.coffee_space(859)
    device.channel.hold.assert_called_once_with([32], 859)


@pytest.mark.parametrize("readings,expected", [
    (["0:45", "0:45"], 45), (["0:45", "0:46"], None), (["0:4543s"], None),
    (["0:61"], None), (["0:00", "0:00"], None),
])
def test_pc_peak_separates_clock_and_order_bonus(readings, expected):
    im = Image.new("RGB", (1280, 720))
    view = page(("咖啡豆", 984, 109), ("杯型", 976, 259), ("果香型", 1004, 228),
                ("木香型", 1197, 229), ("大杯", 1198, 379), ("0:4543s", 640, 33))
    values = iter(readings)
    vision = SimpleNamespace(recognize=lambda *_: [SimpleNamespace(text=next(values))])
    assert pc_orders.peak_seconds(view, im, vision) == expected


def test_pc_waiting_for_settlement_shows_the_live_game_countdown():
    view = page(("咖啡豆", 984, 109), ("杯型", 976, 259), ("果香型", 1004, 228),
                ("木香型", 1197, 229), ("大杯", 1198, 379), ("1:02", 640, 33))
    runner, taps = replay(view, view)
    runner.report(State("coffee_wait", "等待结算", "wait", amount="营收 258 PT"))
    runner.observe()
    assert runner.last_state.summary == "等待结算 · 倒计时 1:02 · 营收 258 PT"
    view.hits[-1] = hit("0:59", 640, 33)
    runner.observe()
    assert runner.last_state.summary == "等待结算 · 倒计时 0:59 · 营收 258 PT"
    assert not taps


@pytest.mark.parametrize("previous,readings,expected", [
    (0, ["120", "120"], 120), (800, ["1030", "1030"], 1030),
    (9660, ["10020", "10020"], 10020), (24870, ["25230", "25230"], 25230),
    (24870, ["25230", "25280"], None), (24870, ["5230"], None),
])
def test_pc_revenue_is_read_at_the_right_edge(previous, readings, expected):
    im = Image.new("RGB", (1280, 720))
    answers = iter(readings)

    def read(_, params, data):
        x, y, w, _ = params.roi
        assert 1246 <= x + w <= 1248 and 24 <= y <= 27
        return [SimpleNamespace(text=next(answers))]
    vision = SimpleNamespace(pc=True, recognize=read)
    assert orders.revenue(im, vision, previous) == expected


def test_pc_peak_continues_with_sales_and_stops_at_reward_cap(monkeypatch):
    im = Image.new("RGB", (1280, 720))
    runner, _ = replay()
    runner.device.coffee_space = Mock()
    runner.observe = lambda **_: SimpleNamespace(scene="coffee_beans", hits=[hit("0:45", 640, 33)])
    sales = []
    monkeypatch.setattr(pc_orders, "read", lambda _: (im, im, "coffee_beans"))
    monkeypatch.setattr(pc_orders, "select", lambda *_: (im, im))
    monkeypatch.setattr(pc_orders, "confirm", lambda *_: None)
    monkeypatch.setattr(orders, "ticket", lambda _: (220, 0))
    monkeypatch.setattr(orders, "ingredients", lambda *_: [])
    monkeypatch.setattr(orders, "find_icons", lambda *_: np.zeros((300, 3)))
    monkeypatch.setattr(orders, "revenue", lambda *a, **kw: 300 * (len(sales) + 1))

    def after(runner, **kwargs):
        runner.wait(3)
        return im, im, "coffee_beans"

    monkeypatch.setattr(pc_orders, "after_submit", after)
    assert orders.serve(runner, lambda *args: sales.append(args), 0, seconds=45) == 84
    assert sales[-1][2] == 25200
    assert runner.device.coffee_space.call_count == 84


@pytest.mark.parametrize("extras,expected", [([], "木香型"), ([2, 5], "木香型、热水、琥珀焦糖")])
def test_pc_ticket_without_cup_goes_straight_to_mix(monkeypatch, extras, expected):
    im = Image.new("RGB", (1280, 720))
    runner, _ = replay()
    monkeypatch.setattr(pc_orders, "select", Mock(return_value=(im, im)))
    monkeypatch.setattr(pc_orders, "confirm", Mock())
    monkeypatch.setattr(orders, "locate_ticket", lambda *_, **kw: 220)
    monkeypatch.setattr(orders, "ingredients", lambda _, y, mix, *_args: extras if mix else [])
    assert pc_orders.prepare_ticket(runner, im, (220, 2)) == (expected, False)
    assert [call.args[1] for call in pc_orders.select.call_args_list] == [2, None, *extras]
    assert [call.args[-1] for call in pc_orders.confirm.call_args_list] == [[2], extras]


@pytest.mark.parametrize("retry", ["settled", "moved", "different_panel", "ambiguous"])
def test_pc_ticket_retry_reads_without_resubmitting(monkeypatch, retry):
    im = Image.new("RGB", (1280, 720))
    runner, _ = replay()
    runner.device.coffee_space = Mock()
    taps = []

    def choose(_, index, panel):
        taps.append((index, panel))
        return im, im

    monkeypatch.setattr(pc_orders, "select", choose)
    monkeypatch.setattr(pc_orders, "confirm", Mock())
    # Both distance maps below are for the mix panel, after choosing a small cup.
    monkeypatch.setattr(orders, "ticket_cup", lambda *_: 0)
    monkeypatch.setattr(orders, "ingredients", lambda *_: [])
    distances = np.full((300, 3), 100)
    if retry == "settled":
        distances[42, 0] = 10
    elif retry == "moved":
        distances[130, 0] = 10  # Same bean on the next ticket, never follow it down.
    monkeypatch.setattr(orders, "find_icons", Mock(side_effect=[np.full((300, 3), 100), distances]))
    panel = "coffee_beans" if retry == "different_panel" else "coffee_mix"
    reread = Mock(return_value=(im, im, panel))
    monkeypatch.setattr(pc_orders, "read", reread)
    if retry == "settled":
        assert pc_orders.prepare_ticket(runner, im, (220, 0)) == (orders.BEANS[0] + "、" + orders.CUPS[0], False)
    else:
        with pytest.raises(Manual):
            pc_orders.prepare_ticket(runner, im, (220, 0))
    assert taps == [(0, "coffee_beans"), (3, "coffee_beans"), (None, "coffee_mix")]
    reread.assert_called_once_with(runner)
    runner.device.coffee_space.assert_not_called()


@pytest.mark.parametrize("extra", [0, 400, 440])
@pytest.mark.parametrize("hover", [0, 38])
def test_pc_foam_needs_pitcher_arrow_and_gold_band(hover, extra):
    from msa.pc_ultrawide import WideViewport

    image = Image.new("RGB", (1280 + extra, 720))
    mid = extra // 2

    def offset():
        if not extra:
            return pc_orders.foam_offset(image)
        viewport = WideViewport(image.size, 0, 0, *image.size, sides=True)
        return pc_orders.foam_offset(viewport.image(image))

    for x, y, r in ((1100, 585, 226), (1141, 619, 69), (1183, 592, 217),
                    (1163, 614, 67), (1140, 548, 212), (922, 512, 11), (915, 539, 227)):
        ink = min(255, r + (hover if x > 1000 else 0))
        x += extra if x > 1000 else mid
        image.paste((ink, 0, 0), (x, y, x+7, y+7))
    image.paste("#efc76d", (848 + mid, 230, 864 + mid, 300))
    assert offset() is None
    image.paste("white", (840 + mid, 278, 846 + mid, 282))
    assert offset() == 15
    image.paste("white", (840 + mid, 344, 846 + mid, 349))
    assert offset() is None


def test_wide_heat_ocr_reads_the_central_gauge_and_keeps_the_right_button():
    from msa.pc_ultrawide import WideViewport, coffee_gauge
    from msa.vision_helpers import as_bgr

    raw = Image.new("RGB", (1720, 720))
    raw.putpixel((924 + 220, 298), (255, 128, 1))
    raw.putpixel((1151 + 440, 675), (5, 60, 243))
    hud = WideViewport(raw.size, 0, 0, *raw.size, sides=True).image(raw)
    data = as_bgr(coffee_gauge(hud))
    assert tuple(data[298, 924]) == (1, 128, 255)
    assert tuple(data[675, 1151]) == (243, 60, 5)
    assert not as_bgr(hud)[298, 924].any()


def pc_result(amount=26, portions="13/13", *, have=206, rating=False, extra=(), read=None, confidence=1):
    view = page(
        ("营业完成", 639, 132), ("获得道具", 640, 270),
        ("跳过并退出", 412, 658), ("重新挑战", 639, 658), ("领取奖励", 865, 657),
        (portions, 639, 400), ("有营业奖励需要耗费空闲行程领取，可能获得", 639, 429),
        (f"消耗：{amount}", 865, 623), (f"{have}/300+", 1200, 40), *extra,
    )
    if rating:
        view.hits.append(hit("经营评分", 573, 166))
    view.hits = [replace(h, score=confidence) if h.text.startswith("消耗") else h for h in view.hits]
    image = Image.new("RGB", (1280, 720))
    image.paste("white", (524, 349, 537, 352))
    coffee.add_fields(view, read or (lambda _: str(amount)), image)
    return view


@pytest.mark.parametrize("result", [True, False])
def test_peak_keeps_one_regeneration_limit_during_a_short_read(result):
    def frame(have):
        if result:
            return pc_result(have=have)
        view = menu(True)
        view.hits = [replace(h, text=f"{have}/300") if "/300" in h.text else h for h in view.hits]
        return view

    def read(view):
        if result:
            return coffee.settlement(view, 2, claim=True, score=6905)
        return coffee.info(view, "peak")

    runner, taps = replay(frame(168), frame(169), frame(169))
    assert coffee._stable_schedule(runner, read, result=result)[0]["have"] == 169
    assert not taps
    runner, taps = replay(frame(168), frame(169), frame(170), frame(170))
    with pytest.raises(Manual, match="行程"):
        coffee._stable_schedule(runner, read, result=result)
    assert not taps
    if not result:
        partial = frame(168)
        partial.hits = [h for h in partial.hits if h.icon != "coffee_start"]
        runner, taps = replay(partial, frame(169), frame(169))
        assert coffee._stable_schedule(runner, read)[0]["have"] == 169
        assert not taps
        runner, taps = replay(partial, frame(169), frame(170), frame(170))
        with pytest.raises(Manual, match="行程"):
            coffee._stable_schedule(runner, read)
        assert not taps


@pytest.mark.parametrize("claim", [False, True])
@pytest.mark.parametrize("amount,portions,price,score", [
    (4, "1/1", 4, None), (72, "36/36", 2, 18150), (86, "43/43", 2, 21924),
])
def test_pc_price_needs_two_readings_and_no_conflict(claim, amount, portions, price, score):
    digits = {(886, 613, 32, 21): str(amount), (885, 613, 26, 22): str(amount)}

    def settle():
        view = pc_result(amount, portions, have=93, rating=score is None, read=digits.get)
        return coffee.settlement(view, price, score=score, claim=claim)

    end, point = settle()
    assert end == {"have": 93, "rewardCost": amount}
    assert point == ((865, 657) if claim else (412, 658))
    digits[885, 613, 26, 22] = ""
    assert settle() == (end, point)
    for other in ("6", "74", "88", "786"):
        digits[885, 613, 26, 22] = other
        with pytest.raises(Manual):
            settle()
    digits.clear()
    with pytest.raises(Manual):
        settle()


def test_pc_missing_price_crop_requires_a_clear_matching_caption():
    claim = hit("领取奖励", 865, 657)
    view = page(("消耗：72", 865, 623))
    caption = view.hits[0]
    read = {(885, 613, 26, 22): "72"}.get
    assert pc_coffee._result_cost(view, read, claim).text == "72"
    for weak in (replace(caption, score=.88), replace(caption, text="消耗：12"), None):
        view.hits[:] = [weak] if weak else []
        assert pc_coffee._result_cost(view, read, claim) is None


@pytest.mark.parametrize("second,verified", [("'56", True), ("", True), ("58", False), ("756", False)])
def test_pc_peak_ticket_edge_is_not_a_second_price(second, verified):
    digits = {(886, 613, 32, 21): "56", (885, 613, 26, 22): second}
    view = pc_result(56, "28/50", have=113, extra=(("56000", 641, 490),), read=digits.get, confidence=.984)
    assert coffee_view.settlement_pending(view) is not verified
    if verified:
        end, _ = coffee.settlement(view, 2, score=25164, portions=28, claim=True)
        assert end == {"have": 113, "rewardCost": 56}


def test_pc_peak_faint_price_needs_independent_evidence():
    def result(coins="96000", crop="96", confidence=.83):
        return pc_result(96, "48/50", have=112, extra=((coins, 640, 490),),
                         read={(885, 613, 26, 22): crop}.get, confidence=confidence)

    for view in (result(), result(crop="", confidence=.98)):
        assert coffee.settlement(view, 2, claim=True, score=25158, portions=48)[0]["rewardCost"] == 96
    for view in (result(""), result(crop=""), result(crop="98")):
        assert coffee_view.settlement_terms(view)["cost"] == "96"
        assert coffee_view.settlement_pending(view)
    view = result()
    view.hits.append(replace(hit("消耗：8", 488, 404), score=.83))
    assert coffee_view.settlement_terms(view) is None
    with pytest.raises(Manual, match="奖励金额"):
        coffee_view.settlement_terms(result("98000"))


@pytest.mark.parametrize("center", [490, 406])
def test_peak_rechecks_only_a_truncated_zero_suffix(center):
    def recover(label, crops):
        view = pc_result(100, "50/50", have=142, extra=((label, 644, center),))
        read = Mock(side_effect=crops)
        pc_coffee.recover_coin_amount(view, read)
        return next(h.text for h in view.hits if h.point == (644, center)), read.call_count

    assert recover("00000", ["100000", "100000"]) == ("100000", 2)
    assert recover("0000", ["40000", "40000"]) == ("40000", 2)
    assert recover("00000", ["100000", "98000"]) == ("00000", 2)
    assert recover("00000", ["100000", ""]) == ("00000", 2)
    assert recover("98000", []) == ("98000", 0)


@pytest.mark.parametrize("score", [.90, .99])
def test_partial_peak_reread_drops_the_old_pair_and_waits_for_two_frames(score):
    clean = pc_result(100, "50/50", have=142, extra=(("100000", 640, 490),))
    partial = pc_result(100, "50/50", have=142)
    partial.hits.append(replace(hit("00000", 644, 490), score=score))
    pc_coffee.recover_coin_amount(partial, Mock(side_effect=["100000", ""]))
    row = {"score": 25350, "before": {"have": 142}, "options": {"reserve": 0}}
    runner, taps = replay(clean, partial, clean, clean)
    assert coffee._peak_selection(runner, row)[0]["rewardCost"] == 100
    assert not taps
    runner, taps = replay(clean, partial, clean, partial, partial, partial)
    with pytest.raises(Manual):
        coffee._peak_selection(runner, row)
    assert not taps


@pytest.mark.parametrize("values", [("100000", "98000"), ("98000", "100000")])
@pytest.mark.parametrize("other_hit", [True, False])
def test_conflicting_peak_crops_survive_weak_original_ocr(values, other_hit):
    clean = pc_result(100, "50/50", have=142, extra=(("100000", 640, 490),))
    bad = pc_result(100, "50/50", have=142, extra=(("100000", 640, 490),) if other_hit else ())
    receipt = page(("营业完成", 639, 132), ("获得道具", 640, 275), ("100000", 640, 403),
                   ("重新挑战", 809, 658), ("退出", 469, 658))
    for view, y in ((bad, 490), (receipt, 406)):
        view.hits.append(replace(hit("00000", 644, y), score=.90))
        pc_coffee.recover_coin_amount(view, Mock(side_effect=values))
    assert pc_coffee.clear_exit(receipt, peak_amount=100000) is None
    runner, taps = replay(clean, bad, clean, clean)
    with pytest.raises(Manual, match="奖励金额读数冲突"):
        coffee._peak_selection(runner, {"score": 25350, "before": {"have": 142}, "options": {"reserve": 0}})
    assert not taps


@pytest.mark.parametrize("problem", ["duplicate", "cost_missing", "balance_missing"])
def test_pc_peak_coin_conflict_vetoes_even_a_partial_frame(problem):
    clean = pc_result(100, "50/50", have=112, extra=(("100000", 640, 490),))
    conflict = pc_result(100, "50/50", have=112, extra=(("98000", 640, 490),))
    if problem == "duplicate":
        conflict.hits.append(hit("100000", 641, 490))
    elif problem == "balance_missing":
        conflict.hits = [h for h in conflict.hits if "/300" not in h.text]
    else:
        conflict.hits = [h for h in conflict.hits if h.icon != "coffee_cost"]
    runner, taps = replay(clean, conflict, clean, clean)
    with pytest.raises(Manual, match="奖励金额"):
        coffee._peak_selection(runner, {"score": 25158, "before": {"have": 112}, "options": {"reserve": 12}})
    assert not taps


def test_pc_faint_caption_tolerance_does_not_apply_to_android():
    view = pc_result(8, "4/4", confidence=.83)
    assert coffee_view.settlement_terms(view)["cost"] == "8"
    assert coffee_view.settlement_terms(replace(view, pc=False)) is None


def test_pc_peak_reads_separate_score_and_completed_count():
    view = page(
        ("营业完成", 639, 132), ("经营评分", 638, 326), ("6905", 639, 355),
        ("完成订单数量", 482, 433), ("31", 481, 463), ("完成时间", 789, 433),
        ("1:58", 791, 464), ("点击空白处继续", 639, 668),
    )
    assert coffee.peak_summary(view) == ((6905, 31), (639, 668))


def test_pc_peak_control_and_cost_must_agree_with_the_displayed_count():
    view = pc_result()
    assert mission.peak_portions(view) == (13, 13)
    assert view.single("peak_minus").point == (530, 350)
    assert coffee.settlement(view, 2, score=6905) == ({"have": 206, "rewardCost": 26}, (412, 658))
    assert coffee.settlement(view, 2, claim=True, score=6905)[1] == (865, 657)
    for bad in (
        pc_result(24), pc_result(26, "12/13"), pc_result(26, "13/14"),
        pc_result(extra=(("26", 889, 623),)), pc_result(read=lambda _: "6"),
        pc_result(extra=(("确认", 640, 411),)), pc_result(rating=True),
        pc_result(extra=(("领取奖励", 864, 658),)),
    ):
        with pytest.raises(Manual):
            coffee.settlement(bad, 2, claim=True, score=6905)


def test_pc_failed_receipt_closes_once_without_retry():
    from msa import jobs

    view = page(
        ("营业失败", 639, 132), ("获得道具", 640, 281), ("营业失败，确认后退出", 639, 441),
        ("重新挑战", 809, 658), ("退出", 469, 658),
    )
    assert view.scene == "coffee_failed"
    r, taps = replay(view, view, menu())
    pc_coffee.dismiss_failure(r, view)
    assert taps == [(469, 658)]
    row = {
        "state": "pending", "replay": True, "task": coffee.REPLAY,
        "options": {"stage": "intro"}, "before": coffee.info(menu(), "intro")[0],
    }
    book = Mock()
    returned = compact_daily(("入门指南", 88, 153), balance="117/300+")
    shifted = compact_daily(("入门指南", 91, 154), balance="117/300+")
    r, taps = replay(view, view, view, returned, returned, shifted, menu(), menu())
    jobs.check_coffee(r, book, row)
    assert taps == [(469, 658), (91, 154)]
    assert book.save.call_args.args[:2] == (row, "failed")
    assert book.save.call_args.kwargs["settlementSeen"]
    book.reset_mock()
    row["before"]["have"] += 1
    r, taps = replay(menu(), menu(), menu(), menu())
    with pytest.raises(Manual, match="未提交领奖但行程减少"):
        jobs.check_coffee(r, book, row)
    book.save.assert_not_called()
    assert not taps
    view.hits.append(hit("领取奖励", 865, 657))
    assert not pc_coffee.failure_exit(view)


def test_pc_peak_partial_claim_changes_one_portion_and_checks_balance(tmp_path):
    view = pc_result()
    reduced = pc_result(24, "12/13")
    receipt = page(
        ("营业完成", 639, 132), ("获得道具", 640, 275), ("24000", 640, 403),
        ("重新挑战", 809, 658), ("退出", 469, 658),
    )
    assert receipt.scene == "coffee_clear"
    assert not pc_coffee.clear_exit(receipt, peak_amount=26000)
    back = menu(True)
    back.hits = [h for h in back.hits if h.icon != "schedule"] + [hit("182/300", 1200, 40, "schedule")]
    # The game still shows 13/13 for two captures after the single minus tap.
    r, taps = replay(view, view, view, view, reduced, reduced, receipt, receipt, receipt, back, back, back)
    book = Ledger(r.serial, r.emit, tmp_path)
    row = book.preview("coffee", coffee.REPLAY, {"item": "峰值营业", "cost": 2, "have": 206},
                       "preview", {"stage": "peak", "autoPeak": True, "reserve": 182, "claimReward": True},
                       replay=True)
    row = book.save(row, "pending", "run", score=6905)
    coffee.claim_reward(r, book, row)
    assert taps == [(530, 350), (865, 657), (469, 658)]
    assert book.latest("coffee")["after"]["have"] == 182
    with pytest.raises(Manual):
        coffee.claim_reward(r, book, row)


@pytest.mark.parametrize("gap", ["stalled", "price", "count", "balance", "returned"])
def test_pc_peak_stale_selection_does_not_cover_real_changes(gap):
    first = pc_result()
    next_page = pc_result(24, "12/13")
    frames = {
        "stalled": [first] * 6,
        "price": [pc_result(24, "13/13")],
        "count": [pc_result(22, "11/13")],
        "balance": [pc_result(26, "13/13", have=205)],
        "returned": [next_page, first],
    }
    runner, taps = replay(first, first, *frames[gap], next_page, next_page)
    with pytest.raises(Manual):
        coffee._peak_selection(runner, {"before": {"have": 206}, "options": {"reserve": 182}, "score": 6905})
    assert taps == [(530, 350)]


@pytest.mark.parametrize("regen,after_tick", [(0, 0), (1, 0), (0, 1), (0, 2)])
def test_pc_peak_queue_rechecks_receipts_before_starting_another_round(
    tmp_path, monkeypatch, regen, after_tick
):
    from msa.pipeline import handlers_activity
    from msa.pipeline.context import PipelineSession

    def peak(have):
        view = menu(True)
        view.hits = [h for h in view.hits if h.icon != "schedule"]
        view.hits.append(hit(f"{have}/300", 1118, 39, "schedule"))
        return view

    def receipt(cost):
        return page(
            ("营业完成", 639, 132), ("获得道具", 640, 275), (str(cost * 1000), 640, 403),
            ("重新挑战", 809, 658), ("退出", 469, 658),
        )

    # Replace the timed orders only. Let both rounds read the menu, commit once,
    # check the receipt and balance, and close the ledger before the next start.
    scores = iter([6156, 4908])

    def play(runner, book, pending, **_):
        row = book.save(pending, "pending", "score", score=next(scores))
        coffee.claim_reward(runner, book, row)

    monkeypatch.setattr(coffee, "prepare", Mock())
    monkeypatch.setattr(coffee, "play", play)
    balance = 11 + regen + after_tick
    frames = [peak(35)] * 2 + [pc_result(24, "12/12", have=35 + regen)] * 2
    frames += [receipt(24)] * 3 + [peak(balance)] * 3
    frames += [peak(balance)] * 2
    for portions in range(balance // 2, balance // 2 - 3, -1):
        frames += [pc_result(portions * 2, f"{portions}/9", have=balance)] * 2
    cost = 6 + 2 * (regen + after_tick)
    frames += [receipt(cost)] * 3 + [peak(balance - cost)] * 3
    runner, taps = replay(*frames)
    session = PipelineSession(runner, {"op": "run"}, root=tmp_path)
    options = {"stage": "peak", "autoPeak": True, "reserve": 4, "claimReward": True}
    first = [(1107, 636), (865, 657), (469, 658)]
    if after_tick > 1:
        with pytest.raises(Manual, match="行程变化"):
            handlers_activity._run_selection(session, "coffee", coffee.REPLAY, options)
        assert taps == first
        return
    message = handlers_activity._run_selection(session, "coffee", coffee.REPLAY, options)
    assert "2 局" in message and f"+{24 + cost},000" in message and f"剩余 {balance - cost}" in message
    assert taps == first + [(1107, 636), (530, 350), (530, 350), (865, 657), (469, 658)]
    assert Ledger(runner.serial, runner.emit, tmp_path).latest("coffee")["state"] == "complete"


@pytest.mark.parametrize("have,reserve,portions", [(41, 37, 2), (41, 0, 20), (112, 106, 3)])
def test_pc_next_peak_round_starts_at_affordable_quantity(tmp_path, have, reserve, portions):
    # After the first full 100-point redemption the client shows 20/50,
    # even though 25,050 PT earns 50 portions.
    frames = []
    initial = min(50, have // 2)
    for selected in range(initial, portions - 1, -1):
        if selected == 11:
            # The full-page OCR dropped the leading 2 of 22000. A verified
            # 22-point price can authorize only a decrement above the target.
            frame = pc_result(22, "11/50", have=have, extra=(("2000", 644, 490),))
            assert coffee.settlement(frame, 2, score=25050, portions=11, claim=True,
                                     auto_peak=True, reserve=reserve)[1] is None
            gap = replace(frame, hits=[h for h in frame.hits if "/300" not in h.text])
            frames.extend([frame, gap, frame, frame])
        elif selected == 48:
            # Recorded 21:9 price caption score 0.830. One crop drops out.
            frame = pc_result(96, "48/50", have=have, extra=(("96000", 640, 490),),
                              read={(885, 613, 26, 22): "96"}.get, confidence=.83)
            gap = pc_result(96, "48/50", have=have, read=lambda _: "", confidence=.83)
            frames.extend([frame, gap, frame, frame])
        else:
            frames.extend([pc_result(selected * 2, f"{selected}/50", have=have)] * 2)
    assert coffee.settlement(frames[0], 2, score=25050)[1] == (412, 658)
    receipt = page(
        ("营业完成", 639, 132), ("获得道具", 640, 275), (str(portions * 2000), 640, 403),
        ("重新挑战", 809, 658), ("退出", 469, 658),
    )
    back = menu(True)
    left = have - 2 * portions
    back.hits = [h for h in back.hits if h.icon != "schedule"] + [hit(f"{left}/300", 1200, 40, "schedule")]
    r, taps = replay(*frames, receipt, receipt, receipt, back, back, back)
    book = Ledger(r.serial, r.emit, tmp_path)
    row = book.preview("coffee", coffee.REPLAY, {"item": "峰值营业", "cost": 2, "have": have},
                       "preview", {"stage": "peak", "autoPeak": True, "reserve": reserve, "claimReward": True},
                       replay=True)
    row = book.save(row, "pending", "run", score=25050)
    coffee.claim_reward(r, book, row)
    assert taps == [(530, 350)] * (initial - portions) + [(865, 657), (469, 658)]
    saved = book.latest("coffee")
    assert saved["rewardClaimed"] and saved["claimCost"] == 2 * portions
    assert saved["after"]["have"] == left
    with pytest.raises(Manual):
        coffee.claim_reward(r, book, row)


@pytest.mark.parametrize("amount,counter,have", [
    (38, "19/50", 41), (42, "21/50", 41), (40, "20/49", 41), (40, "20/50", 42),
    (38, "20/50", 41), (40, "20/50", 40), (4, "2/50", 41),
])
def test_pc_peak_rejects_unexplained_default_or_changed_balance(amount, counter, have):
    view = pc_result(amount, counter, have=have)
    r, taps = replay(view, view)
    row = {"before": {"have": 41}, "options": {"reserve": 37}, "score": 25050}
    with pytest.raises(Manual):
        coffee._peak_selection(r, row)
    assert not taps


@pytest.mark.parametrize("popup", [False, True])
def test_pc_daily_claim_verifies_the_real_menu_debit_once(tmp_path, popup):
    view = pc_result(4, "1/1", rating=True)
    receipt = page(("营业完成", 639, 132), ("经营评分", 573, 165), ("获得道具", 640, 281),
                   ("4000", 639, 398), ("重新挑战", 809, 658), ("退出", 469, 658))
    back = menu()
    back.hits = [h for h in back.hits if h.icon != "schedule"] + [hit("202/300", 1124, 40, "schedule")]
    frames = [receipt, receipt, receipt]
    if popup:
        item = page(("已获得", 639, 156), ("点击空白区域关闭", 640, 664))
        faint = replace(item, hits=[item.hits[0], replace(item.hits[1], score=.90)])
        latest = page(("已获得", 639, 156), ("点击空白区域关闭", 642, 664))
        frames = [item, item, faint, item, latest, *frames]
    r, taps = replay(view, view, *frames, back, back, back)
    book = Ledger(r.serial, r.emit, tmp_path)
    row = book.preview("coffee", coffee.REPLAY, {"item": "入门指南", "cost": 4, "have": 206},
                       "preview", {"stage": "intro", "claimReward": True}, replay=True)
    row = book.save(row, "pending", "run")
    coffee.claim_reward(r, book, row)
    assert taps == ([(865, 657), (642, 664), (469, 658)] if popup else [(865, 657), (469, 658)])
    saved = book.latest("coffee")
    assert saved["claimSent"] and saved["rewardClaimed"] and saved["claimCost"] == 4
    assert saved["after"]["have"] == 202
    with pytest.raises(Manual):
        coffee.finish_claim(r, book, saved)


@pytest.mark.parametrize("have", [202, 206, 207])
def test_pc_skip_only_verifies_after_returning_with_no_debit(have, tmp_path):
    view = pc_result(4, "1/1", rating=True)
    back = menu()
    back.hits = [h for h in back.hits if h.icon != "schedule"] + [hit(f"{have}/300", 1124, 40, "schedule")]
    r, taps = replay(view, view, back, back, back)
    book = Ledger(r.serial, r.emit, tmp_path)
    row = book.preview("coffee", coffee.REPLAY, {"item": "入门指南", "cost": 4, "have": 206},
                       "preview", {"stage": "intro", "claimReward": False}, replay=True)
    row = book.save(row, "pending", "run")
    if have < 206:
        with pytest.raises(Manual, match="行程减少"):
            coffee.leave(r, book, row)
        assert book.latest("coffee")["state"] == "pending"
    else:
        coffee.leave(r, book, row)
        assert book.latest("coffee")["state"] == "verified"
        assert book.latest("coffee")["rewardClaimed"] is False
    assert taps == [(412, 658)]
