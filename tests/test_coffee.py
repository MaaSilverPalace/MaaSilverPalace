"""Synthetic café HUDs. No account data, live device or saved game assets."""

from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from msa import coffee, jobs, orders
from msa.flow import Manual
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


def test_peak_has_no_target_and_requires_unlocked_start():
    view = View(BASE, [
        h("咖啡工坊", 163, 44), h("日常营业", 181, 92), h("峰值营业", 383, 91),
        h("峰值营业", 788, 193), h("历史最高营收额", 774, 302), h("营业奖励", 746, 447),
        h("开始营业", 1015, 623),
    ])
    coffee.add_fields(view, lambda rect: {
        1002: "12/300", 1135: "2", 1072: "暂无记录", 965: "开始营业"
    }[rect[0]])
    assert coffee.info(view, "peak") == (
        {"item": "峰值营业", "have": 12, "cost": 2, "score": None, "goal": 0}, (1015, 623)
    )
    view.hits = [hit for hit in view.hits if not hit.icon]
    coffee.add_fields(view, lambda rect: {
        1002: "10/300", 1135: "2", 1072: "960 pt", 965: "开始营业"
    }[rect[0]])
    assert coffee.info(view, "peak")[0]["score"] == 960
    view.hits.append(h("需要通关经典模式", 1014, 623))
    with pytest.raises(Manual, match="尚未解锁"):
        coffee.info(view, "peak")


@pytest.mark.parametrize("stage", [s for s in coffee.STAGES.values() if s.id != "peak"], ids=lambda s: s.id)
def test_stage_identity_unlock_and_explicit_first(stage):
    assert coffee.config({"stage": stage.id, "reserve": 300}) == (stage, 300)
    new = menu(stage)
    with pytest.raises(Manual, match="允许首通"):
        coffee.info(new, stage.id)
    with pytest.raises(Manual, match="解锁"):
        coffee.info(menu(stage, lit=False), stage.id, True)
    results, point = coffee.info(new, stage.id, True)
    assert results == {
        "score": None,
        "have": 300,
        "cost": stage.reward,
        "goal": stage.goal,
        "item": stage.name,
    }
    assert point == (1036, 616)
    assert (
        coffee.info(menu(stage, f"{stage.goal}PT"), stage.id)[0]["score"] == stage.goal
    )
    with pytest.raises(Manual):
        coffee.info(new, "wrong", True)
    new.hits.append(h("购买", 320, 461))
    with pytest.raises(Manual):
        coffee.info(new, stage.id, True)


@pytest.mark.parametrize(
    "opts",
    [
        {"allowFirst": 1},
        {"allowFirst": "true"},
        {"reserve": True},
        {"reserve": 301},
        {"stage": "locked"},
        {"stage": []},
        {"claim": True},
        {"rounds": 2},
        None,
    ],
)
def test_reject_unknown_or_unsafe_options(opts):
    with pytest.raises(ValueError):
        coffee.config(opts)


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


def test_only_accept_matching_skip_and_exact_drop_fields():
    f = outcome()
    assert coffee.settlement(f, 15) == ({"have": 300, "rewardCost": 15}, (427, 663))
    assert coffee.settlement(f, 15, claim=True) == ({"have": 300, "rewardCost": 15}, (851, 663))
    with pytest.raises(Manual):
        coffee.settlement(f, 4)
    f.hits.append(h("跳过", 427, 663))
    with pytest.raises(Manual):
        coffee.settlement(f, 15)
    f = drops()
    assert coffee.clear_cards(f) == (((580, 20), (700, 10)), (427, 664))
    f.hits.pop()
    with pytest.raises(Manual):
        coffee.clear_cards(f)
    f = details()
    assert coffee.crystal_info(f) == (62, (1046, 115))
    f.hits.append(h("兑换", 345, 421))
    with pytest.raises(Manual):
        coffee.crystal_info(f)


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


def test_first_clear_claim_closes_both_receipts_without_resubmitting(tmp_path):
    stage, book, row, runner = fake_run(tmp_path, claimReward=True, reserve=285)
    frames = [
        outcome(),
        View(BASE, [h("已获得", 640, 194), h("点击空白区域关闭", 640, 664)]),
        drops(), menu(stage, "800PT", have=285),
    ]
    taps = []
    runner.observe = lambda: frames[len(taps)]
    runner.until = lambda scenes, *_: runner.observe()

    def tap(*point):
        assert book.latest("coffee")["claimSent"]
        taps.append(point)

    runner.device.tap = tap
    coffee.claim_reward(runner, book, row)
    assert book.latest("coffee")["rewardClaimed"]
    with pytest.raises(Manual, match="不会重复领取"):
        coffee.claim_reward(runner, book, row)
    assert taps == [(851, 663), (640, 664), (427, 664)]


def test_first_clear_inspection_never_retries_or_claims(tmp_path):
    stage, book, row, runner = fake_run(tmp_path)
    stages = [
        outcome(),
        drops(),
        details(),
        drops(),
        details(),
        drops(),
        menu(stage, "800PT"),
    ]
    taps = []
    runner.observe = lambda: stages[len(taps)]

    def until(scenes, *_):
        assert runner.observe().scene in scenes
        return runner.observe()

    runner.until = until
    runner.device.tap = lambda *pt: taps.append(pt)
    coffee.leave(runner, book, row)
    assert taps == [
        (427, 663),
        (580, 356),
        (1046, 115),
        (700, 356),
        (1046, 115),
        (427, 664),
    ]
    assert book.latest("coffee")["state"] == "verified"
    coffee.finish_replay(runner, book, book.latest("coffee"))
    saved = book.latest("coffee")
    assert saved["state"] == "complete" and saved["drops"] == [20, 10]
    assert saved["after"] == {"rewardCost": 15, "have": 300, "crystals": 62}


def test_read_only_recovery_cannot_reuse_approval_or_fabricate_outcome(tmp_path):
    stage, book, row, runner = fake_run(tmp_path)
    request = {"serial": "test", "mode": "check", "mission": coffee.REPLAY}
    book.reconcile([{"tab": "coffee", "name": "咖啡工坊", "progress": "1/1"}])
    assert book.latest("coffee") == row
    runner.observe = lambda: menu(coffee.STAGES["bold"])
    with pytest.raises(Manual):
        jobs.run(runner, request, tmp_path)
    runner.observe = lambda: menu(stage, "240PT")
    with pytest.raises(Manual, match="允许首通"):
        coffee.info(runner.observe(), stage.id)
    assert jobs.run(runner, request, tmp_path) == "done"
    observed = book.latest("coffee")
    assert observed["state"] == "complete" and observed["settlementSeen"] is False
    assert observed["after"] == {"have": 300, "score": 240} and "drops" not in observed
    with pytest.raises(Manual):
        book.authorize("coffee", coffee.REPLAY, row["id"])
    with pytest.raises(Manual):
        jobs.run(runner, request, tmp_path)


def test_timed_heat_requires_both_markers_and_correct_scene_geometry():
    f = View(BASE, [h("火候控制", 1085, 682), h("精确火候", 994, 289)])
    assert f.scene == "coffee_heat" and orders.heat_target(f) == 289
    f.hits.append(h("精确火候", 994, 503))
    assert orders.heat_target(f) is None
    f.hits = f.hits[1:]
    assert orders.heat_target(f) is None
    f = View((700, 500), [h("火候控制", 1085, 682), h("精确火候", 994, 289)])
    assert orders.heat_target(f) is None


def test_clock_is_scoped_to_header_and_rejects_ambiguous_or_unbounded_time():
    first = View(BASE, [h("4:59", 638, 32), h("0:20", 166, 294)])
    assert coffee.round_seconds(first) == 299
    first.hits.append(h("4:39", 638, 32))
    assert coffee.round_seconds(first) is None
    assert coffee.round_seconds(View(BASE, [h("5:58", 636, 32)])) is None
    assert coffee.round_seconds(View(BASE, [h("0:14", 639, 32)]), minimum=1) == 14
    assert coffee.round_seconds(View(BASE, [h("0:36+4s", 689, 32)])) == 36
    assert coffee.round_seconds(View(BASE, [h("0:36+9s", 689, 32)])) is None


def test_peak_waits_for_scrolling_score_before_stable_check():
    from msa.flow import Runner

    def card(offset):
        return View(BASE, [
            h("营业完成", 640, 156 + offset), h("经营评分", 640, 324 + offset),
            h("25080", 639, 360 + offset), h("完成订单数量", 443, 457 + offset),
            h("完成时间", 827, 457 + offset), h("点击空白处继续", 640, 675 + offset),
        ])

    frames = iter(card(offset) for offset in (13, 7, 0, 0, 0))
    runner = Runner(SimpleNamespace(screenshot=lambda: next(frames)),
                    SimpleNamespace(read=lambda f: f), lambda *a, **kw: None, wait=lambda _: None)
    runner.task = "activity"
    result = runner.until({"coffee_score"}, 5, "等待成绩")
    assert coffee.peak_score(result) == (25080, (640, 675))
    assert jobs.stable(runner, coffee.peak_score) == (25080, (640, 675))


def test_peak_score_and_claim_have_distinct_layouts():
    summary = View(BASE, [h("经营评分", 640, 324), h("960", 639, 360),
                          h("完成订单数量", 443, 457), h("完成时间", 827, 457),
                          h("营业完成", 639, 156), h("点击空白处继续", 640, 675)])
    assert coffee.peak_score(summary) == (960, (640, 675))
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
    monkeypatch.setattr(orders, "ready", lambda _: bool(chosen))

    def choose(_, point, scene, selected=None):
        if selected is not None:
            chosen.add(selected)
        return im

    def step(_):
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
    ("0:29", 6, True, "订单已变化，停止配单"),
    (None, 6, True, "订单已变化，停止配单"),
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
    monkeypatch.setattr(orders, "ticket", lambda _: (221, 0))
    monkeypatch.setattr(orders, "ingredients", lambda *_: [])
    monkeypatch.setattr(orders, "find_icons", lambda *_: np.full((286, 3), 100))
    monkeypatch.setattr(orders, "checked", lambda _, i: len(taps) > (0 if i == 0 else 1))
    monkeypatch.setattr(orders, "ready", lambda _: len(taps) >= 2)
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


@pytest.mark.parametrize("lag", [0, 2, 8])
def test_timed_selection_waits_for_checkmark_and_never_repeats_input(monkeypatch, lag):
    taps, waits = [], []
    pending, confirmed = object(), object()
    frames = iter([pending] * lag + [confirmed])
    monkeypatch.setattr(orders, "panel", lambda frame: "coffee_beans")
    monkeypatch.setattr(orders, "checked", lambda frame, index: frame is confirmed and index == 3)
    monkeypatch.setattr(orders, "ready", lambda frame: True)
    runner = SimpleNamespace(
        device=SimpleNamespace(tap=lambda *p: taps.append(p), screenshot=lambda: next(frames)),
        wait=waits.append,
    )
    if lag < 8:
        assert orders.select_and_wait(runner, (937, 411), "coffee_beans", 3) is confirmed
        assert sum(waits) == pytest.approx(.025 + .025 * lag)
    else:
        with pytest.raises(Manual, match="未重复点击"):
            orders.select_and_wait(runner, (937, 411), "coffee_beans", 3)
    assert taps == [(937, 411)]


def test_heat_transition_does_not_reuse_old_controls(monkeypatch):
    waits = []
    frames = iter(["coffee_heat", "coffee_heat", "coffee_beans"])
    monkeypatch.setattr(orders, "panel", lambda image: image)
    monkeypatch.setattr(orders, "ready", lambda image: False)
    runner = SimpleNamespace(
        wait=waits.append, device=SimpleNamespace(screenshot=lambda: next(frames)),
        observe=lambda image: SimpleNamespace(scene=image),
    )
    assert orders.after_step(runner)[0].scene == "coffee_heat"
    view, image = orders.after_step(runner, heated=True)
    assert view.scene == image == "coffee_beans"
    assert sum(waits) < 1


def test_milk_requires_pitcher_gauge_and_arrow_before_each_tap():
    a = np.zeros((720, 1280, 3), dtype=np.uint8)
    a[230:317, 910] = (170, 130, 80)
    a[270:277, 889:899] = (255, 252, 230)
    assert orders.foam_offset(Image.fromarray(a)) is None
    for x, y, red in [(1026,575,227), (1093,608,61), (1123,581,193),
                      (1070,555,139), (1072,537,223)]:
        a[y:y+10, x:x+10, 0] = red
    aligned = Image.fromarray(a.copy())
    assert orders.foam_offset(aligned) == 0
    a[270:277, 889:899] = 0
    assert orders.foam_offset(Image.fromarray(a)) is None
    a[335:342, 889:899] = (255, 252, 230)
    off = Image.fromarray(a)
    assert orders.foam_offset(off) == 65
    frames = iter([off, aligned, aligned, *[Image.new("RGB", BASE)] * 7])
    taps = []
    runner = SimpleNamespace(
        wait=lambda _: None, clock=lambda: 0, log=lambda _: None, observe=lambda: "end",
        device=SimpleNamespace(screenshot=lambda: next(frames), tap=lambda *pt: taps.append(pt)),
    )
    assert orders.froth(runner) == ("end", None)
    assert taps == [(1083, 585)]


def test_failure_is_not_a_claim_or_generic_reward():
    view = View(BASE, [h("营业失败", 640, 156), h("经营评分", 556, 230),
                       h("营业失败，确认后退出", 639, 465), h("退出", 427, 664),
                       h("重新挑战", 851, 663), h("获得道具", 639, 267)])
    assert view.scene == "coffee_failed"
    with pytest.raises(Manual):
        coffee.settlement(view, 15, claim=True)


def test_clipped_topping_and_syrup_are_distinct_choices():
    frame = Image.new("RGB", BASE)
    rng = np.random.default_rng(77)
    topping = Image.fromarray(rng.integers(0, 255, (12, 10, 3), dtype=np.uint8)).resize(
        (64, 72)
    )
    frame.paste(topping, (905, 564))
    frame.paste("black", (900, 613, 980, 642))
    frame.paste(topping.resize((48, 54)), (428, 194))
    assert orders.ingredients(frame, 221, True) == [6]
    assert not orders.checked(frame, 6)
    frame.paste("white", (966, 560, 976, 570))
    assert orders.checked(frame, 6)
    frame.paste("black", (905, 564, 969, 635))
    assert 6 not in orders.ingredients(frame, 221, True)
    for x, color in zip(
        orders.COLUMNS, [(50, 133, 215), (230, 189, 39), (205, 59, 14)]
    ):
        frame.paste(color, (x - 9, 392, x + 9, 430))
    frame.paste((220, 175, 35), (360, 207, 376, 236))
    assert orders.syrup(np.asarray(frame, np.int16), 368, 221) == 4
    assert orders.syrup(np.asarray(frame, np.int16), 284, 221) is None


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


def test_lost_foreground_keeps_matching_run_pending(tmp_path):
    _, book, row, _ = fake_run(tmp_path)
    coffee.interrupted(book, "another")
    assert book.latest("coffee") == row
    coffee.interrupted(book, row["id"])
    last = book.latest("coffee")
    assert last["interrupted"] and last["state"] == "pending"
    assert "after" not in last
    with pytest.raises(Manual):
        book.preview(
            "coffee", coffee.REPLAY, row["before"], "new", row["options"], replay=True
        )


def test_execute_invalidates_changed_resource_or_stage(tmp_path):
    stage = coffee.STAGES["challenge"]
    options = {"stage": stage.id, "reserve": 300, "allowFirst": True}
    runner = SimpleNamespace(
        emit=lambda *a, **k: None,
        last_state=SimpleNamespace(mode="ready"),
        observe=lambda: menu(stage),
        wait=lambda _: None,
        device=SimpleNamespace(
            foreground=lambda: True, tap=lambda *a: pytest.fail("unexpected tap")
        ),
    )
    request = {
        "serial": "test",
        "mode": "preview",
        "mission": coffee.REPLAY,
        "activityOptions": options,
    }
    assert jobs.run(runner, request, tmp_path) == "done"
    book = Ledger("test", runner.emit, tmp_path)
    preview = book.latest("coffee")
    request.update(mode="execute", token=preview["id"])
    for f in (menu(stage, have=299), menu(stage, "800PT"), menu(coffee.STAGES["bold"])):
        runner.observe = lambda frame=f: frame
        with pytest.raises(Manual):
            jobs.run(runner, request, tmp_path)
        assert book.latest("coffee") == preview


def test_large_valid_last_order_is_not_a_spurious_jump():
    vision = SimpleNamespace(recognize=lambda *a: [SimpleNamespace(text="1010")])
    assert orders.revenue(Image.new("RGB", BASE), vision, 731) == 1010


def test_city_route_reads_independent_shop_with_no_start():
    from msa.flow import Runner

    game_menu = View(BASE, [h("邮箱", 1019, 187, "mail"), h("城中动向", 215, 413)])
    menu_jitter = View(BASE, [h("邮箱", 1019, 187, "mail"), h("城中动向", 222, 408)])
    city = View(
        BASE, [h("万能事务", 640, 326), h("内幕交换", 1007, 402), h("知名度", 639, 664)]
    )
    tasks = View(
        BASE,
        [
            h("城中动向", 155, 31),
            h("万能事务", 163, 55),
            h("咖啡工坊", 183, 566),
            h("红藤秘弈", 689, 566),
        ],
    )
    travel = View(
        BASE,
        [
            h("相关活动地点", 123, 128),
            h("咖啡工坊", 140, 225),
            h("奖励预览", 840, 507),
            h("快速移动", 995, 663),
        ],
    )

    def world(x, y):
        return View(BASE, [h("菜单", 1188, 47, "menu"), h("咖啡工坊", x, y)])

    far = world(559, 187)
    near = world(548, 163)
    shop = world(751, 378)
    intro = menu(coffee.STAGES["intro"], "854PT")
    frames = iter(
        [game_menu, game_menu, menu_jitter]
        + [city, city, View(BASE, [h("万能事务", 633, 331), *city.hits[1:]])]
        + [tasks] * 3
        + [travel] * 3
        + [world(0, 0)]
        + [far] * 3
        + [near] * 3
        + [shop] * 3
        + [intro]
    )
    calls = []
    dev = SimpleNamespace(
        screenshot=lambda: next(frames),
        tap=lambda *p: calls.append(p),
        gesture=lambda *p: calls.append(p),
    )
    runner = Runner(
        dev, SimpleNamespace(read=lambda f: f), lambda *a, **kw: None, lambda s: None
    )
    coffee.prepare(runner, coffee.STAGES["intro"])
    assert calls == [
        (215, 413),
        (640, 326),
        (183, 566),
        (995, 663),
        (226, 569, 226, 469, 430),
        (226, 569, 226, 469, 430),
        (751, 378),
    ]


def test_autoselected_next_stage_has_title_but_list_reset_to_top():
    stage = coffee.STAGES["theory"]
    first = menu(stage, lit=False, have=285)
    first.hits = [h for h in first.hits if h.point != stage.menu]
    first.hits.append(h("奶与咖的交织", 162, 358))
    gestures = []
    r = SimpleNamespace(
        observe=lambda: first, last_state=SimpleNamespace(mode="ready"),
        wait=lambda s: None, device=SimpleNamespace(gesture=lambda *pt: gestures.append(pt)),
    )
    coffee.prepare(r, stage)
    assert gestures == [(248, 539, 248, 231, 620)]
    with pytest.raises(Manual, match="未确认关卡已解锁"):
        coffee.info(first, stage.id, True)


def test_independent_shop_rejects_a_moving_or_changed_label():
    before = View(BASE, [h("邮箱", 1019, 187, "mail"), h("城中动向", 215, 413)])
    changed = View(BASE, [h("邮箱", 1019, 187, "mail"), h("城中大事", 215, 413)])
    calls = []
    frames = iter([before, changed])
    r = SimpleNamespace(
        observe=lambda: next(frames),
        last_state=SimpleNamespace(mode="ready"),
        wait=lambda s: None,
        device=SimpleNamespace(tap=lambda *p: calls.append(p)),
    )
    with pytest.raises(Manual):
        coffee.route_to_shop(r, before)
    assert not calls
