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


@pytest.mark.parametrize("stage", coffee.STAGES.values(), ids=lambda s: s.id)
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


def fake_run(tmp_path):
    stage = coffee.STAGES["challenge"]
    book = Ledger("test", lambda *a, **k: None, tmp_path)
    before, _ = coffee.info(menu(stage), stage.id, True)
    plan = book.preview(
        "coffee",
        coffee.REPLAY,
        before,
        "preview",
        {"stage": stage.id, "allowFirst": True},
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
        [game_menu] * 3
        + [city] * 3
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
