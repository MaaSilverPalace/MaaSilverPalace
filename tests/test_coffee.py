"""Shop navigation, stage authorization, first clear and interruption guards."""

from types import SimpleNamespace

import pytest

from msa import coffee, jobs
from msa.flow import Manual
from msa.ledger import Ledger
from msa.viewport import BASE
from msa.vision import View
from tests.coffee_replay import (
    details,
    drops,
    fake_run,
    h,
    menu,
    outcome,
)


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
        assert runner.claim_started
        taps.append(point)

    runner.device.tap = tap
    coffee.claim_reward(runner, book, row)
    assert book.latest("coffee")["rewardClaimed"]
    assert not runner.claim_started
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
        serial="test",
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
        (222, 408),
        (633, 331),
        (183, 566),
        (995, 663),
        (226, 569, 226, 469, 430),
        (226, 569, 226, 469, 430),
        (751, 378),
    ]


@pytest.mark.parametrize("pc", [False, True], ids=["android", "pc"])
@pytest.mark.parametrize("case", ["gap", "animation", "moving", "missing", "target", "charge", "page"])
def test_shop_counter_rechecks_after_approach_without_another_walk(pc, case):
    from tests.pipeline_daily_replay import _make_runner
    from tests.test_pc_cafe import menu as pc_menu
    from tests.test_pc_gate_arrival import world as pc_world

    def world(*labels):
        if pc:
            return pc_world(*labels)
        return View(BASE, [h("菜单", 1188, 47, "menu"), *(h(*label) for label in labels)])

    def prompt(dx=0, label="咖啡工坊"):
        if pc:
            return world(("F", 630 + dx, 374), (label, 731 + dx, 375))
        return world((label, 751 + dx, 378))

    far = world(("咖啡工坊", 559, 187))
    first = prompt()
    gap = world()
    if case == "animation":
        gap = prompt()
        gap.transition = True
    elif case == "target":
        gap = prompt(label="开启历练")
    elif case == "charge":
        gap = prompt()
        gap.hits.append(h("消耗：10", 640, 390))
    elif case == "page":
        gap = pc_menu() if pc else menu(coffee.STAGES["intro"])

    latest = prompt(11)
    checks = [first, gap, prompt(3), latest]
    if case == "moving":
        checks = [prompt(dx) for dx in (0, 10, 0, 10, 0, 10)]
    elif case == "missing":
        checks = [first, gap]
    # A single walk brings up the prompt. The same HUD lingers after input.
    views = [far] * 3 + [first] + checks
    if case == "animation":
        views.append(latest)
    if case in ("gap", "animation"):
        views.append(pc_menu() if pc else menu(coffee.STAGES["intro"]))
    runner, device, _, _ = _make_runner(views, is_pc=pc)
    device.interact = lambda: device.inputs.append("F")
    device.walk = lambda *args: device.inputs.append(("walk", *args))
    walk = ("walk", 0, -100, 430) if pc else ("gesture", 226, 569, 226, 469, 430)
    if case in ("gap", "animation"):
        coffee.prepare(runner, coffee.STAGES["intro"])
        assert device.inputs == [walk, "F" if pc else (762, 378)]
        assert device.captures == len(views)
    else:
        failures = {"moving": "位置尚未稳定", "missing": "未连续显示", "target": "交互目标已变化",
                    "charge": "消耗提示", "page": "页面已变化"}
        with pytest.raises(Manual, match=failures[case]):
            coffee.prepare(runner, coffee.STAGES["intro"])
        assert device.inputs == [walk]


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
