"""Peak service duration, order count, score, cost and payout checks."""

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from msa import coffee, jobs, orders
from msa.flow import Manual
from msa.ledger import Ledger
from msa.viewport import BASE
from msa.vision import View
from tests.coffee_replay import (
    h,
    menu,
    peak_card,
    peak_result,
)


def test_peak_waits_for_scrolling_score_before_stable_check():
    from msa.flow import Runner

    frames = iter(peak_card(offset=offset) for offset in (13, 7, 0, 0, 0))
    runner = Runner(SimpleNamespace(screenshot=lambda: next(frames)),
                    SimpleNamespace(read=lambda f: f), lambda *a, **kw: None, wait=lambda _: None)
    runner.task = "activity"
    result = runner.until({"coffee_score"}, 5, "等待成绩")
    assert coffee.peak_score(result) == (25080, (640, 675))
    assert jobs.stable(runner, coffee.peak_score) == (25080, (640, 675))


@pytest.mark.parametrize("counts, expected", [
    ((46, 46), 46), ((0, 0), 0), ((46, None), None), ((None, 46), None), ((46, 45), None),
])
def test_peak_summary_only_reports_a_confirmed_order_count(counts, expected):
    frames = iter(peak_card(count=count) for count in counts)
    runner = SimpleNamespace(observe=lambda: next(frames), wait=lambda _: None,
                             last_state=SimpleNamespace(mode="ready"))
    assert coffee.stable_peak_summary(runner) == ((25080, expected), (640, 675))


def test_peak_summary_requires_stable_score_and_button():
    frames = iter([peak_card(count=45, offset=3), peak_card(count=46, offset=-2), peak_card(count=46)])
    runner = SimpleNamespace(observe=lambda: next(frames), wait=lambda _: None,
                             last_state=SimpleNamespace(mode="ready"))
    assert coffee.stable_peak_summary(runner) == ((25080, 46), (640, 675))
    frames = iter([peak_card(score=25080, count=46), peak_card(score=24980)])
    with pytest.raises(Manual, match="目标或库存正在变化"):
        coffee.stable_peak_summary(runner)


@pytest.mark.parametrize("change", [None, "score", "cost", "stage", "claim"])
def test_peak_check_resumes_only_the_recorded_skip_round(tmp_path, change):
    book = Ledger("test", lambda *a, **kw: None, tmp_path)
    before = {"item": "峰值营业", "have": 7, "cost": 4 if change == "cost" else 2}
    options = {"stage": "intro" if change == "stage" else "peak", "claimReward": change == "claim"}
    plan = book.preview("coffee", coffee.REPLAY, before, "preview", options, replay=True)
    fields = {"score": 12100} if change == "score" else {}
    row = book.save(plan, "pending", "配单中", orders=44, **fields)
    taps = []
    score = peak_card(score=12594, count=43)
    receipt = peak_result("3/25", 6, have=7)
    after = menu(coffee.STAGES["intro"], have=7)
    pages = [score, receipt, after]
    runner = SimpleNamespace(
        wait=lambda _: None, last_state=SimpleNamespace(mode="ready"),
        device=SimpleNamespace(tap=lambda *point: taps.append(point)),
        observe=lambda: pages[len(taps)], until=lambda *_: pages[len(taps)],
    )
    if change:
        with pytest.raises(Manual):
            jobs.check_coffee(runner, book, row)
        assert not taps and book.latest("coffee") == row
        return
    jobs.check_coffee(runner, book, row)
    assert taps == [(640, 675), (357, 663)]
    saved = book.latest("coffee")
    assert saved["state"] == "complete" and saved["rewardClaimed"] is False
    assert saved["score"] == 12594 and saved["completedOrders"] == 43


def test_peak_score_and_claim_have_distinct_layouts():
    summary = peak_card(score=960)
    assert coffee.peak_score(summary) == (960, (640, 675))
    assert coffee.peak_summary(summary) == ((960, None), (640, 675))
    summary.hits.append(h("4", 443, 494))
    assert coffee.peak_summary(summary) == ((960, 4), (640, 675))
    with pytest.raises(Manual):
        coffee.settlement(summary, 2, claim=True)
    result = View(BASE, [
        h("营业完成", 639, 156), h("获得道具", 639, 252), h("1/1", 640, 415),
        h("跳过并退出", 357, 663), h("重新挑战", 640, 663), h("领取奖励", 922, 663),
        h("有营业奖励需要耗费空闲行程领取，可能获得", 640, 451),
    ])
    coffee.add_fields(result, lambda rect: "2" if rect[0] == 948 else "265/300")
    assert coffee.settlement(result, 2, claim=True) == ({"have": 265, "rewardCost": 2}, (922, 663))
    with pytest.raises(Manual):
        coffee.settlement(result, 4, claim=True)
    paid = View(BASE, [h("营业完成", 639, 156), h("获得道具", 640, 267),
                       h("2000", 639, 414), h("退出", 427, 664), h("重新挑战", 851, 663)])
    assert paid.scene == "coffee_clear"
    with pytest.raises(Manual):
        coffee.settlement(paid, 2, claim=True)


@pytest.mark.parametrize("pc", [False, True], ids=["android", "pc"])
@pytest.mark.parametrize("missing,change", [
    ("coffee_cost", ""), ("schedule", ""), ("需要耗费", ""), ("领取奖励", ""), ("4/4", ""),
    ("需要耗费", "tick"), ("coffee_cost", "persistent"), ("领取奖励", "modal"),
    ("schedule", "cost"), ("coffee_cost", "portions"), ("需要耗费", "balance"),
    ("需要耗费", "crop"),
])
def test_peak_claim_distinguishes_missing_fields_from_changed_terms(tmp_path, pc, missing, change):
    from tests import test_pc_cafe as desktop
    from tests.pipeline_daily_replay import _make_runner

    def result(have):
        if pc:
            return desktop.pc_result(8, "4/4", have=have)
        view = peak_result("4/4", 8, have)
        view.hits.append(h("消耗：8", 922, 621))
        return view

    first = result(28)
    fresh = result(29 if change == "tick" else 28)
    gap = result({"balance": 27, "tick": 29}.get(change, 28))
    gap.hits = [hit for hit in gap.hits if hit.icon != missing and missing not in hit.text]
    if change == "modal":
        gap.hits.append(h("消耗：8", 640, 390))
    elif change == "cost":
        gap.hits = [replace(hit, text=hit.text.replace("8", "10"))
                    if hit.icon == "coffee_cost" or hit.text == "消耗：8" else hit for hit in gap.hits]
    elif change == "portions":
        gap.hits = [replace(hit, text="3/4") if hit.text == "4/4" else hit for hit in gap.hits]
    elif change == "crop":
        gap.hits = [hit for hit in gap.hits if not hit.icon]
        coffee.add_fields(gap, lambda rect: "28/300" if rect[0] == 1097 else "10")
    button = next(hit for hit in fresh.hits if hit.text == "领取奖励")
    moved = replace(button, box=(button.box[0] + 3, *button.box[1:]))
    latest = replace(fresh, hits=[moved if hit is button else hit for hit in fresh.hits])
    frames = [first, gap, fresh, latest] if change != "persistent" else [first, gap]
    after = 21 if change == "tick" else 20
    back = desktop.menu(True) if pc else menu(coffee.STAGES["intro"], have=after)
    if pc:
        back.hits = [replace(hit, text=f"{after}/300") if hit.icon == "schedule" else hit
                     for hit in back.hits]

    def on_input(_action, device):
        device.frames = [back]

    runner, device, _, _ = _make_runner(frames, is_pc=pc, on_input=on_input)
    runner.task = "activity"
    book = Ledger(runner.serial, runner.emit, tmp_path)
    plan = book.preview("coffee", coffee.REPLAY, {"item": "峰值营业", "cost": 2, "have": 28},
                        "preview", {"stage": "peak", "claimReward": True, "autoPeak": True, "reserve": 20},
                        replay=True)
    row = book.save(plan, "pending", "score", score=2000)
    if change not in ("", "tick"):
        with pytest.raises(Manual):
            coffee.claim_reward(runner, book, row)
        assert not device.inputs and book.latest("coffee") == row
        return
    coffee.claim_reward(runner, book, row)
    assert device.inputs == [moved.point]
    assert book.latest("coffee")["after"] == {"have": after, "rewardCost": 8}


@pytest.mark.parametrize("score,counter,cost", [
    (25000, "50/50", 100), (25999, "50/50", 100), (24999, "49/49", 98),
    (1000, "2/2", 4), (500, "1/1", 2),
])
def test_peak_tiers_verify_total_and_confirm_debit_once(tmp_path, score, counter, cost):
    book = Ledger("test", lambda *a, **kw: None, tmp_path)
    plan = book.preview("coffee", coffee.REPLAY,
                        {"item": "峰值营业", "have": 247, "cost": 2}, "preview",
                        {"stage": "peak", "claimReward": True, "peakLimit": cost, "reserve": 147},
                        replay=True)
    row = book.save(plan, "pending", "score", score=score)
    receipt = View(BASE, [h("营业完成", 639, 156), h("获得道具", 640, 267),
                          h(str(cost * 1000), 639, 414), h("退出", 427, 664),
                          h("重新挑战", 851, 663)])
    frames = [peak_result(counter, cost), receipt, menu(coffee.STAGES["intro"], have=247-cost)]
    taps = []

    def tap(*point):
        assert book.latest("coffee")["claimCost"] == cost
        taps.append(point)

    runner = SimpleNamespace(
        wait=lambda _: None, last_state=SimpleNamespace(mode="ready"),
        device=SimpleNamespace(tap=tap), observe=lambda: frames[len(taps)],
        until=lambda *_: frames[len(taps)],
    )
    coffee.claim_reward(runner, book, row)
    assert book.latest("coffee")["after"] == {"have": 247-cost, "rewardCost": cost}
    with pytest.raises(Manual):
        coffee.claim_reward(runner, book, row)
    assert taps == [(922, 663), (427, 664)]


@pytest.mark.parametrize("score,counter,cost", [
    (25000, "50/50", 10), (24999, "50/50", 100), (25000, "51/51", 102),
    (25000, "1/50", 2), (25000, "50/50", 0), (None, "50/50", 100),
])
def test_peak_rejects_mismatched_amounts(score, counter, cost):
    with pytest.raises(Manual):
        coffee.settlement(peak_result(counter, cost), 2, claim=True, score=score)


def test_peak_skip_when_score_earns_more_than_balance_can_cover():
    result = peak_result("3/25", 6, have=7)
    assert coffee.settlement(result, 2, score=12594) == ({"have": 7, "rewardCost": 6}, (357, 663))
    with pytest.raises(Manual):
        coffee.settlement(result, 2, score=12594, claim=True)
    with pytest.raises(Manual):
        coffee.settlement(peak_result("3/25", 8, have=7), 2, score=12594)
    with pytest.raises(Manual):
        coffee.settlement(result, 2, score=11000)


@pytest.mark.parametrize("counts,summary", [
    ({"completedOrders": 46}, "完成 46 单 · 12,594 PT"),
    ({}, "经营评分 12,594 PT"),
])
def test_peak_skip_reports_score_even_when_last_sale_is_missing(tmp_path, counts, summary):
    book = Ledger("test", lambda *a, **kw: None, tmp_path)
    plan = book.preview("coffee", coffee.REPLAY, {"item": "峰值营业", "have": 7, "cost": 2},
                        "preview", {"stage": "peak", "claimReward": False}, replay=True)
    row = book.save(plan, "pending", "score", score=12594, receipts=[{"sales": 12234}, {"sales": None}], **counts)
    taps = []
    result = peak_result("3/25", 6, have=7)
    after = menu(coffee.STAGES["intro"], have=7)
    runner = SimpleNamespace(
        wait=lambda _: None, last_state=SimpleNamespace(mode="ready"),
        device=SimpleNamespace(tap=lambda *point: taps.append(point)),
        observe=lambda: after if taps else result, until=lambda *_: after,
    )
    coffee.leave(runner, book, row)
    coffee.finish_replay(runner, book, book.latest("coffee"))
    saved = book.latest("coffee")
    assert taps == [(357, 663)]
    assert saved["state"] == "complete" and saved["rewardClaimed"] is False
    assert saved["message"] == f"峰值营业 · {summary} · 行程 7 → 7"


@pytest.mark.parametrize("reserve,portions", [(0, 3), (2, 2), (5, 1), (6, 0)])
def test_peak_low_balance_starts_at_game_selection_and_honors_reserve(tmp_path, reserve, portions):
    book = Ledger("test", lambda *a, **kw: None, tmp_path)
    plan = book.preview("coffee", coffee.REPLAY, {"item": "峰值营业", "have": 7, "cost": 2},
                        "preview", {"stage": "peak", "autoPeak": True, "claimReward": True,
                                    "reserve": reserve}, replay=True)
    row = book.save(plan, "pending", "score", score=12594)
    taps = []
    cost = 2 * portions
    after = menu(coffee.STAGES["intro"], have=7 - cost)

    def observe():
        if (922, 663) in taps:
            return after
        selected = 3 - len(taps)
        result = peak_result(f"{selected}/25", 2 * selected, have=7)
        result.hits.append(h("减少份数", 503, 352, "peak_minus"))
        return result

    runner = SimpleNamespace(
        wait=lambda _: None, last_state=SimpleNamespace(mode="ready"),
        device=SimpleNamespace(tap=lambda *point: taps.append(point)), observe=observe, until=lambda *_: after,
    )
    if not portions:
        with pytest.raises(Manual, match="不足一份"):
            coffee.claim_reward(runner, book, row)
        assert not taps and not book.latest("coffee").get("claimSent")
        return
    coffee.claim_reward(runner, book, row)
    assert taps == [(503, 352)] * (3 - portions) + [(922, 663)]
    assert book.latest("coffee")["after"] == {"have": 7 - cost, "rewardCost": cost}


def test_peak_full_only_skips_49_portions_without_paid_tap(tmp_path):
    book = Ledger("test", lambda *a, **kw: None, tmp_path)
    plan = book.preview("coffee", coffee.REPLAY,
                        {"item": "峰值营业", "have": 247, "cost": 2}, "preview",
                        {"stage": "peak", "claimReward": True, "peakLimit": 100},
                        replay=True)
    row = book.save(plan, "pending", "score", score=24999)
    taps = []
    runner = SimpleNamespace(
        wait=lambda _: None, last_state=SimpleNamespace(mode="ready"),
        device=SimpleNamespace(tap=lambda *point: taps.append(point)),
        observe=lambda: peak_result("49/49", 98),
        until=lambda *_: menu(coffee.STAGES["intro"], have=247),
    )
    with pytest.raises(Manual, match="目标档位"):
        coffee.claim_reward(runner, book, row)
    coffee.leave(runner, book, row)
    assert taps == [(357, 663)]
    saved = book.latest("coffee")
    assert saved["rewardClaimed"] is False and not saved.get("claimSent")
    assert "已跳过领奖" in saved["message"]


def test_peak_timer_rejects_frozen_and_impossible_clocks():
    assert orders.peak_deadline(3, 45, 45, 45, progressed=True) == (48, 45)
    assert orders.peak_deadline(3, 45, 45, 46, progressed=True) == (49, 46)
    assert orders.peak_deadline(3, 45, 45, 45, progressed=False) == (45, 45)
    assert orders.peak_deadline(3, 45, 45, 99, progressed=True) == (45, 45)


def test_peak_keeps_serving_beyond_40_orders_and_235_seconds(monkeypatch):
    now = [0.]
    submissions = []
    im = Image.new("RGB", BASE)
    monkeypatch.setattr(orders, "panel", lambda _: "coffee_beans")
    monkeypatch.setattr(orders, "ticket", lambda _: (221, 0))
    monkeypatch.setattr(orders, "ingredients", lambda *_: [])
    monkeypatch.setattr(orders, "match_row", lambda *_: 221)
    monkeypatch.setattr(orders, "find_icons", lambda *_: np.zeros((1, 3)))
    chosen = set()
    monkeypatch.setattr(orders, "checked", lambda _, i: i in chosen)
    monkeypatch.setattr(orders, "ready", lambda _: bool(chosen) or mixing)
    mixing = False

    def choose(_, point, scene, selected=None, *, peak_end=None):
        nonlocal mixing
        mixing = scene == "coffee_mix"
        if mixing:
            chosen.clear()
        if selected is not None:
            chosen.add(selected)
        return im

    def step(_):
        nonlocal mixing
        mixing = False
        now[0] += 3
        chosen.clear()
        return SimpleNamespace(scene="coffee_beans", hits=[h("0:45", 640, 32)]), im

    monkeypatch.setattr(orders, "select_and_wait", choose)
    monkeypatch.setattr(orders, "after_step", step)
    monkeypatch.setattr(orders, "revenue", lambda *a, **kw: 300 * (len(submissions) + 1))
    runner = SimpleNamespace(
        wait=lambda _: None, clock=lambda: now[0], log=lambda _: None, report=lambda _: None,
        device=SimpleNamespace(screenshot=lambda: im, tap=lambda *_: None), vision=None,
    )
    assert orders.serve(runner, lambda *a: submissions.append(a), 0, seconds=45) == 84
    assert submissions[-1][2] == 25200 and now[0] == 252


@pytest.mark.parametrize("timer,score_at,claim,error", [
    ("0:06", 6, False, None),
    ("0:06", 6, True, None),
    ("0:00", 1, False, None),
    ("0:29", 6, True, None),
    (None, 6, True, None),
    ("0:06", 25, True, "未确认峰值营业成绩页"),
])
def test_peak_missing_order_at_finish(tmp_path, monkeypatch, timer, score_at, claim, error):
    from msa.flow import Runner

    book = Ledger("test", lambda *a, **kw: None, tmp_path)
    options = {"stage": "peak", "claimReward": claim}
    if claim:
        options["peakLimit"] = 46
    plan = book.preview("coffee", coffee.REPLAY,
                        {"item": "峰值营业", "have": 247, "cost": 2, "goal": 0},
                        "preview", options, replay=True)
    row = book.save(plan, "pending", "in progress")
    beans = View(BASE, [h("咖啡豆", 912, 138), h("杯型", 902, 325), h("0:45", 640, 33)])
    mix = View(BASE, [h("基础配料选择", 942, 138), h("糖浆", 905, 325)])
    if timer:
        mix.hits.append(h(timer, 640, 33))
    score = View(BASE, [h("营业完成", 640, 156), h("经营评分", 640, 324), h("11760", 640, 360),
                        h("完成订单数量", 443, 457), h("完成时间", 827, 457), h("点击空白处继续", 640, 675)])
    receipt = View(BASE, [h("营业完成", 639, 156), h("获得道具", 640, 267), h("46000", 639, 414),
                          h("退出", 427, 664), h("重新挑战", 851, 663)])
    frames = [beans, beans, beans, mix, peak_result("23/23", 46),
              receipt if claim else menu(coffee.STAGES["intro"], have=247),
              menu(coffee.STAGES["intro"], have=201)]
    images = [Image.new("RGB", BASE) for _ in [*frames, score]]
    views = dict(zip(map(id, images), [*frames, score]))
    now = 0.
    taps = []

    def wait(seconds):
        nonlocal now
        now += seconds

    def screenshot():
        if len(taps) == 3 and now >= score_at:
            return images[-1]
        return images[len(taps)]

    def tap(*pt):
        if pt == (922, 663):
            assert book.latest("coffee")["claimSent"]
        taps.append(pt)

    monkeypatch.setattr(orders, "panel", lambda im: views[id(im)].scene)
    monkeypatch.setattr(orders, "ticket", lambda _, reference=None: (221, 0) if reference is None else None)
    monkeypatch.setattr(orders, "ticket_cup", lambda *_: 0)
    monkeypatch.setattr(orders, "find_icons", lambda *_: np.full((286, 3), 100))
    monkeypatch.setattr(orders, "checked", lambda _, i: i in [0, 3][:len(taps)] if len(taps) <= 2 else False)
    monkeypatch.setattr(orders, "ready", lambda _: bool(taps))
    runner = Runner(SimpleNamespace(screenshot=screenshot, tap=tap),
                    SimpleNamespace(read=lambda im: views[id(im)]), book.emit,
                    wait=wait, clock=lambda: now)
    runner.task = "activity"
    recipe_setup = [(937, 221), (937, 411), (1055, 644)]
    if error:
        with pytest.raises(Manual, match=error):
            coffee.play(runner, book, row)
        assert taps == recipe_setup and book.latest("coffee") == row
        assert now < score_at
    else:
        coffee.play(runner, book, row)
        expected = [(922, 663), (427, 664)] if claim else [(357, 663)]
        assert taps == [*recipe_setup, (640, 675), *expected]
        saved = book.latest("coffee")
        assert saved["score"] == 11760 and saved["orders"] == 0
        assert saved["rewardClaimed"] is claim and saved.get("claimSent", False) is claim


@pytest.mark.parametrize(
    "reads,expected",
    [
        (["312", "312"], 312),
        (["312", "313"], None),
        (["1312"], None),
        (["59", "59"], None),
        (["890", "890"], None),
    ],
)
def test_revenue_requires_consistent_local_readings(reads, expected):
    answers = iter(reads)
    vision = SimpleNamespace(
        recognize=lambda *args: [SimpleNamespace(text=next(answers))]
    )
    assert orders.revenue(Image.new("RGB", BASE), vision, 60) == expected


@pytest.mark.parametrize("reads,previous,expected", [
    (["10110", "10110"], 9850, 10110),
    (["25002", "25002"], 24752, 25002),
    (["25002", "25003"], 24752, None),
    (["1158", "1158"], 822, 1158),
    (["1428", "1429"], 1158, None),
    (["666", "666", "666"], 550, 666),
    (["1788"], 1158, None),
])
def test_revenue_handles_four_digit_shift(reads, previous, expected):
    answers = iter(reads)
    vision = SimpleNamespace(recognize=lambda *args: [SimpleNamespace(text=next(answers))])
    assert orders.revenue(Image.new("RGB", BASE), vision, previous) == expected


def test_large_valid_last_order_is_not_a_spurious_jump():
    vision = SimpleNamespace(recognize=lambda *a: [SimpleNamespace(text="1010")])
    assert orders.revenue(Image.new("RGB", BASE), vision, 731) == 1010
