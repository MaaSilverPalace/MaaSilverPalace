"""PC navigation replay. All actions are recorded in memory, never sent to a device."""

import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image, ImageDraw

from msa import __main__ as worker
from msa import (
    capabilities,
    coffee,
    combat_nav,
    energy,
    energy_clock,
    entry,
    estate,
    free_rewards,
    gift_profile,
    leisure,
    pc,
    pc_hud,
    pc_ui,
    route,
    screens,
    warrant_rewards,
)
from msa.adb import DeviceError, FocusLost
from msa.flow import Manual, Runner, TaskOptions
from msa.ledger import Ledger
from msa.pipeline.context import PipelineSession
from msa.pipeline.routes import validate_platform
from msa.pipeline.runtime import _can_recover_task, _prepare_pc_recovery
from msa.practice import Practice
from msa.states import identify
from msa.vision import Hit
from tests.pipeline_daily_replay import pc_estate_board
from tests.test_pc_layout import city, hit, page, training


def replay(*frames):
    pending = iter(frames)
    taps = []
    device = SimpleNamespace(
        screenshot=lambda: next(pending),
        tap=lambda *pt: taps.append(pt),
        is_pc=True,
        back=lambda: taps.append("Esc"),
        interact=lambda: taps.append("F"),
        foreground=lambda: True,
        exit_reason=lambda: None,
    )
    vision = SimpleNamespace(read=lambda value: value, pc=True)
    timer = [0.0]
    runner = Runner(
        device,
        vision,
        Mock(),
        wait=lambda t=0: timer.__setitem__(0, timer[0] + t),
        clock=lambda: timer[0],
        serial="pc-cn-test",
    )
    runner.task = "activity"
    return runner, taps


def menu():
    return page(
        ("城中大事", 300, 319),
        ("角色", 445, 319),
        ("地图", 1050, 319),
        ("侦探行令", 976, 319),
        ("城中动向", 300, 398),
        ("同谋", 757, 399),
    )


def overview():
    return page(("万能事务", 640, 267), ("内幕交换", 933, 390), ("168/300", 1090, 40))


def cafe_pages():
    return (
        overview(),
        page(
            ("城中动向", 97, 32),
            ("万能事务", 104, 52),
            ("咖啡工坊", 121, 522),
            ("红藤秘弈", 524, 522),
        ),
        page(
            ("相关活动地点", 99, 102),
            ("咖啡工坊", 113, 179),
            ("咖啡工坊", 972, 40),
            ("奖励预览", 957, 533),
            ("快速移动", 1079, 657),
        ),
    )


def stage(have=20, *, weekly=False, left=3):
    name = "永恒与瞬息" if weekly else "实战锻炼"
    v = page(
        (name, 113, 43),
        (name + "·三阶", 1035, 80),
        ("敌方情报", 997, 235),
        ("阅历49", 1021, 289),
        ("进入历练", 1112, 657),
        ("消耗：60" if weekly else "消耗：30", 1113, 621),
        (f"{have}/240+", 1119, 39),
    )
    if weekly:
        v.hits.append(hit(f"本周可收取奖励次数：{left}/3", 99, 78))
    return v


@pytest.mark.parametrize(("name", "category", "x", "y", "dx", "duration"), [
    ("动机分析", "日常筹备", 543, 218, -3, 440),
    ("狼王的狩猎", "行装整顿", 545, 109, -2, 660),
])
def test_pc_fast_travel_checks_for_interaction_before_passing_the_gate(
    name, category, x, y, dx, duration,
):
    nearby, prompt = city(), city()
    nearby.hits.extend([hit(name, x, y), hit(category, x, y + 20)])
    prompt.hits.extend([hit("F", 630, 374), hit("开启历练", 731, 374)])
    pc_hud.enrich(nearby)
    pc_hud.enrich(prompt)
    target = stage()
    target.hits[:2] = [hit(name, 113, 43), hit(name + "·三阶", 1035, 80)]
    r, taps = replay(nearby, nearby, prompt, prompt, target)
    r.device.walk = lambda *args: taps.append(args)
    assert route.seek_gate(r, name) is target
    assert taps == [(dx, -132, duration), "F"]


def test_pc_gate_does_not_walk_past_a_partially_drawn_prompt():
    shadow = city()
    shadow.hits.extend([
        hit("凝结实验", 517, 145), hit("潜质探索", 517, 172),
        hit("开启历练", 731, 374),
    ])
    pc_hud.enrich(shadow)
    r, taps = replay(*[shadow] * 120)
    r.device.walk = lambda *args: taps.append(args)
    with pytest.raises(Manual, match="入口"):
        route.seek_gate(r, "凝结实验")
    assert not taps


def test_clipped_equipment_label_allows_one_tilt_but_never_authorizes_movement():
    v = city()
    pc_hud.enrich(v)
    v.hits.extend([hit("行装整顿", 540, 21), hit("乱兑的强动", 539, 4)])
    name = "乱党的骚动"
    assert not route.landmark(v, name)
    r, taps = replay(*[v] * 120)
    r.device.turn = lambda *args: taps.append(args)
    r.device.walk = lambda *args: taps.append(("walk", *args))
    route.reveal_clock(r, v, name)
    with pytest.raises(Manual, match="入口"):
        route.seek_gate(r, name)
    assert taps == [(0, -2600, 360)]

    for changed in (replace(v, pc=False), replace(v, hits=v.hits[:-2]),
                    replace(v, hits=v.hits + [hit("开启历练", 731, 374)]),
                    replace(v, hits=v.hits + [hit("支付", 620, 340)]),
                    replace(v, hits=v.hits + [hit("滚石的炮火", 545, 60)])):
        r, taps = replay(changed)
        r.device.turn = Mock()
        route.reveal_clock(r, changed, "滚石的炮火")
        route.reveal_clock(r, changed, name)
        r.device.turn.assert_not_called()
        assert not taps


def test_pc_waits_for_opening_catalogue_to_finish_sliding_before_selecting_a_tab():
    def growth(y):
        return training(
            ("培养目标", 232, 217), ("培养还需获取资源", 432, 210),
            ("更换培养目标", 982, 555), ("行装整顿", 233, y),
        )

    first, ready = growth(432), growth(410)
    r, taps = replay(ready, ready)
    r.task = "practice"
    r.press(first, "equipment", "行装整顿")
    assert taps == [(233, 410)]

    missing = replace(ready, hits=ready.hits[:-1])
    r, taps = replay(ready, missing, ready, ready)
    r.task = "practice"
    r.press(first, "equipment", "行装整顿")
    assert taps == [(233, 410)]

    for changed in (menu(), missing,
                    replace(ready, hits=ready.hits + [hit("确认", 630, 310)]),
                    replace(ready, pc=False)):
        # A missing tab may recover. A different page must abort immediately.
        r, taps = replay(ready, *([changed] * 4 if changed is missing else [changed]))
        r.task = "practice"
        with pytest.raises(Manual):
            r.press(first, "equipment", "行装整顿")
        assert not taps


def refill(have=20, held=6, crystals=620):
    return replace(
        page(
            ("选择精力补充方式", 428, 232),
            ("取消", 525, 508),
            ("确认", 754, 507),
            (str(held), 592, 345),
            (str(crystals), 688, 345),
            (str(crystals), 1223, 40),
            (f"{have}/240", 1122, 40),
            ("消耗1稳定剂补充60精力", 639, 392),
            ("下次恢复00:00:03完全恢复16:48:03", 626, 462),
        ),
        stabilizer_selected=True,
    )


def quantity(have=20, held=6):
    return page(
        ("精力补充", 426, 224), ("稳定剂", 560, 359), ("精力", 718, 359),
        (f"1/{held}", 574, 335), ("60", 740, 335), ("兑换次数：1", 640, 395),
        ("1", 450, 428), (str(held), 764, 428), (f"{have}/240", 1208, 40),
        ("取消", 525, 479), ("确认", 754, 479),
    )


def test_quantity_exchange_requires_all_fields_and_no_other_cost():
    view = quantity(33, 24)
    assert identify(view).key == "energy_exchange"
    assert screens.pc_stabilizer_exchange(view) == (24, "33/240", (754, 479), (525, 479))
    for pos in range(len(view.hits)):
        assert not screens.pc_stabilizer_exchange(replace(view, hits=view.hits[:pos] + view.hits[pos+1:]))
    for label in ("反应釜晶体", "不足", "确认", "兑换次数：2", "额外购买", "是否付费"):
        assert not screens.pc_stabilizer_exchange(replace(view, hits=view.hits + [hit(label, 640, 300)]))
    assert not screens.pc_stabilizer_exchange(replace(view, pc=False))


def test_compact_exchange_rereads_missing_title_and_quantity_only_if_crops_agree():
    crops = {(382, 209): "精力补充", (384, 211): "精力补充", (440, 416): "1", (442, 418): "1"}
    for omitted in [None, *crops]:
        view = quantity(33, 24)
        view.hits = [h for h in view.hits if h.text not in ("1", "精力补充")]
        view.hits.append(hit("精力补充SUH", 483, 225))
        pc_ui.refill_fields(view, lambda box, skip=omitted: "" if box[:2] == skip else crops.get(box[:2], ""))
        assert bool(screens.pc_stabilizer_exchange(view)) == (omitted is None)


@pytest.mark.parametrize("case", [
    "ok", "tick", "lag", "timeout", "reverted", "price", "stock", "quantity", "wallet", "stale",
])
def test_pc_two_step_refill_records_one_exchange_and_checks_actual_return_page(tmp_path, case):
    before = quantity()
    fresh = quantity()
    if case == "price":
        fresh.hits.append(hit("反应釜晶体", 530, 350))
    if case == "stock":
        fresh = quantity(20, 5)
    if case == "quantity":
        fresh.hits = [hit("2/6", *h.point) if h.text == "1/6" else h for h in fresh.hits]
    have = 81 if case == "tick" else 80
    result = refill(have, 6 if case == "stale" else 5, 560 if case == "wallet" else 620)
    lag = [stage()] * {"lag": 3, "timeout": 7}.get(case, 0)
    if case == "reverted":
        lag = [stage(), stage(have), stage()]
    r, taps = replay(stage(), refill(), refill(), before, fresh, result, result, *lag, *[stage(have)] * 3)
    r.battle_name, r.battle_tier, r.battle_budget, r.stabilizer_used = "实战锻炼", "三阶", 100, 0
    book = Ledger(r.serial, Mock(), tmp_path)
    settings = Practice(refill=True, mode="party")
    if case in ("ok", "tick", "lag"):
        assert energy.restore(r, book, "20/240", settings) == f"{have}/240"
        row = book.latest("refill")
        assert row["state"] == "complete" and row["matched"] and row["exchangeSent"]
        assert row["after"] == {"have": f"{have}/240", "held": 5, "crystals": 620}
        assert r.stabilizer_used == 1 and r.stabilizer_stock == 5
        assert taps == [(1159, 41), (754, 507), (754, 479), (525, 508)]
    else:
        with pytest.raises(Manual):
            energy.restore(r, book, "20/240", settings)
        assert book.latest("refill")["state"] == "pending"
        expected = [(1159, 41), (754, 507)]
        if case in ("wallet", "stale", "timeout", "reverted"):
            expected.append((754, 479))
        if case in ("timeout", "reverted"):
            expected.append((525, 508))
        assert taps == expected


def test_pc_skipping_battle_keeps_explicit_resource_check_but_cancels_shutdown():
    data = {"op": "run", "tasks": ["enter", "battle"], "reportSchedule": True, "closeAfterRun": True}
    planned = capabilities.pc_request(data, TaskOptions(), Mock(), ready=False)
    assert planned["tasks"] == ["enter"] and planned["reportSchedule"] and not planned["closeAfterRun"]


def test_pc_switch_does_not_change_original_queue_or_use_android_templates(tmp_path):
    data = {
        "op": "run",
        "tasks": ["mail", "battle", "gift", "roam", "estate"],
        "closeAfterRun": True,
        "battle": {"rounds": 3},
        "activities": {"gift": {"reserve": 2}},
    }
    emit = Mock()
    planned = capabilities.pc_request(data, TaskOptions(), emit, ready=False)
    assert planned["tasks"] == ["enter", "mail", "gift", "roam", "estate"]
    assert not planned["closeAfterRun"] and planned["activities"] == data["activities"]
    assert data["closeAfterRun"] and "battle" in data["tasks"]
    assert capabilities.pc_request(data, TaskOptions(), emit, ready=True) is data
    assert [c.kwargs["task"] for c in emit.call_args_list if c.args == ("task",)] == [
        "battle",
        "exit",
    ]
    for folder in ("templates", "templates-pc"):
        path = tmp_path / folder / "battle_prize.png"
        path.parent.mkdir()
        template = Image.new("RGB", (28, 22))
        template.paste("white", (6, 4, 20, 15))
        template.save(path)
        path.with_suffix(".json").write_text("[172,274,200,296,1280,720]")
        assert capabilities.pc_battle_ready(tmp_path, builtin=None) is (
            folder == "templates-pc"
        )
    # Fresh users without user/templates-pc still pass readiness via built-in assets.
    fresh_user = tmp_path / "fresh-user"
    assert capabilities.pc_battle_ready(fresh_user) is True
    assert capabilities.pc_status(fresh_user)["battleReady"] is True


@pytest.mark.parametrize(
    "rect",
    [
        None,
        {},
        [0, 0, 27, 22, 1280, 720],
        [-1, 1, 27, 23, 1280, 720],
        [0, 0, 28, 22, 1920, 1080],
        [False, 0, 28, 22, 1280, 720],
    ],
)
def test_pc_invalid_template_is_not_ready(tmp_path, rect):
    path = tmp_path / "battle_prize.png"
    Image.new("RGB", (28, 22)).save(path)
    path.with_suffix(".json").write_text(json.dumps(rect) if rect is not None else "{")
    assert capabilities.pc_template(path) is None
    path.write_bytes(b"invalid")
    path.with_suffix(".json").write_text("[172,274,200,296,1280,720]")
    assert capabilities.pc_template(path) is None


@pytest.mark.parametrize(
    "data",
    [
        {"op": "run", "tasks": ["enter", "battle"]},
        {"op": "practice", "intent": "lesson"},
        {"op": "practice", "practice": {"mode": "lesson"}},
        {"op": "practice", "intent": "lesson", "practice": {"mode": "party"}},
        {"op": "practice", "intent": "lesson", "practice": {"mode": "lesson", "refill": True}},
        {"op": "practice", "intent": "lesson", "practice": {"mode": "lesson", "rounds": 2}},
    ],
)
def test_no_pc_launch_or_ledger_when_nothing_can_run(tmp_path, monkeypatch, data):
    monkeypatch.setattr(worker, "USER", tmp_path)
    monkeypatch.setattr(capabilities, "ASSETS", tmp_path / "missing-assets")
    monkeypatch.setattr(worker, "emit", Mock())
    monkeypatch.setattr(worker, "Vision", Mock(side_effect=AssertionError))
    monkeypatch.setattr(worker, "Ledger", Mock(side_effect=AssertionError))
    device = Mock(is_pc=True)
    assert worker.track(device, dict(data, serial="pc-cn-test")) == "skip"
    device.prepare.assert_not_called()
    device.screenshot.assert_not_called()


def test_builtin_templates_work_out_of_the_box_and_allow_user_override(
    tmp_path, monkeypatch
):
    from msa import vision

    monkeypatch.setattr(vision, "USER", tmp_path)
    pc_engine = vision.Vision(pc=True, provider="cpu")
    assert "battle_prize" in pc_engine.templates
    assert pc_engine.template_sources["battle_prize"] == "builtin"

    android_engine = vision.Vision(pc=False, provider="cpu")
    for required in (
        "menu",
        "home_anchor",
        "bag",
        "mail",
        "battle_exit",
        "battle_attack",
        "battle_prize",
    ):
        assert required in android_engine.templates
        assert android_engine.template_sources[required] == "builtin"

    # A valid user calibration overrides the built-in template; a corrupt user file falls back cleanly.
    user_pc = tmp_path / "templates-pc"
    user_pc.mkdir(parents=True)
    custom = Image.new("RGB", (28, 22))
    custom.paste("white", (5, 4, 21, 16))
    custom.save(user_pc / "battle_prize.png")
    (user_pc / "battle_prize.json").write_text("[180,270,208,292,1280,720]")
    resolved = capabilities.resolve_template("battle_prize", pc=True, user_root=tmp_path)
    assert resolved is not None and resolved[2] == "user" and resolved[1][:2] == [180, 270]

    (user_pc / "battle_prize.json").write_text("{broken")
    fallback = capabilities.resolve_template("battle_prize", pc=True, user_root=tmp_path)
    assert fallback is not None and fallback[2] == "builtin"


def test_mismatched_selected_platform_precedes_device_creation(tmp_path, monkeypatch):
    for selected, serial in ((False, "pc-cn-test"), (True, "emulator-5554")):
        with pytest.raises(DeviceError, match="不匹配"):
            worker.handle(
                {"op": "run", "serial": serial, "pc": selected, "tasks": ["mail"]}
            )
    runner, taps = replay()
    session = PipelineSession(runner=runner, request={"pc": False}, root=tmp_path)
    with pytest.raises(Manual, match="不匹配"):
        validate_platform(session)
    session.request["pc"] = True
    validate_platform(session)
    runner.vision.pc = False
    with pytest.raises(Manual):
        validate_platform(session)
    assert not taps


def test_pc_only_navigation_to_coffee_map_and_back():
    city, events, cafe = cafe_pages()
    assert [v.scene for v in (city, events, cafe)] == [
        "city_events",
        "city_tasks",
        "coffee_map",
    ]
    assert all(replace(v, pc=False).scene != v.scene for v in (city, events, cafe))
    r, taps = replay(menu(), menu(), city, city, city, events, events, events, cafe)
    assert coffee.route_to_shop(r, menu()) is cafe
    assert taps == [(300, 398), (640, 267), (121, 522)]
    r, taps = replay(cafe, events, events, city, city, menu())
    assert entry.unwind(r, cafe).in_menu and taps == ["Esc"] * 3
    r, taps = replay(page(("确认", 754, 507)))
    with pytest.raises(Manual):
        entry.unwind(r, cafe)
    assert not taps


def test_pc_city_heading_keeps_the_route_when_exchange_is_off_the_central_strip():
    _, events, cafe = cafe_pages()
    title, points = ("城中动向", 85, 43), ("85/300", 1095, 38)
    first = page(title, points, ("万能事务", 640, 265))
    last = page(title, points, ("万能事务", 637, 267))
    gap = page(title, points)
    assert first.scene == last.scene == "city_events"
    assert gap.scene != "city_events"
    assert page(points, ("万能事务", 640, 265)).scene != "city_events"
    r, taps = replay(first, gap, first, last, events, events, events, cafe)
    assert coffee.route_to_shop(r, first) is cafe
    assert taps == [(637, 267), (121, 522)]


def test_pc_coffee_tile_needs_its_own_catalogue_not_a_neighbour():
    _, events, _ = cafe_pages()
    tile = events.hits[2]
    labels = events.hits[:2]
    assert replace(events, hits=[*labels, tile]).scene == "city_tasks"
    for hits in ([tile], [*labels, tile, tile], [*labels, replace(tile, text="红藤秘弈")]):
        assert replace(events, hits=hits).scene != "city_tasks"


def test_pc_auto_peak_checks_reserve_before_leaving_city():
    city, events, cafe = cafe_pages()
    opts = {"stage": "peak", "reserve": 168, "autoPeak": True, "claimReward": True}
    r, taps = replay(menu(), menu(), menu(), city, city, city, city, menu())
    with pytest.raises(coffee.ScheduleTooLow, match="当前行程 168，需 170"):
        coffee.run(r, Mock(), coffee.REPLAY, "run", opts, None)
    assert taps == [(300, 398), "Esc"]
    for balance in ("168/300", "301/300"):
        current = replace(city, hits=city.hits[:-1] + [hit(balance, 1090, 40)])
        r, taps = replay(current, current, events, events, events, cafe)
        assert coffee.route_to_shop(r, current, peak_reserve=166) is cafe
        assert taps == [(640, 267), (121, 522)]


@pytest.mark.parametrize("after", [169, 167, 171])
def test_pc_peak_rechecks_schedule_after_a_gap_before_travel(after):
    city, events, cafe = cafe_pages()
    gap = replace(city, hits=city.hits[:-1])
    tick = replace(city, hits=[*gap.hits, hit(f"{after}/300", 1090, 40)])
    last = replace(tick, hits=[hit("万能事务", 645, 268), *tick.hits[1:]])
    r, taps = replay(city, gap, tick, last, events, events, events, cafe)
    if after == 169:
        assert coffee.route_to_shop(r, city, peak_reserve=167) is cafe
        assert taps == [(645, 268), (121, 522)]
    else:
        with pytest.raises(Manual, match="行程"):
            coffee.route_to_shop(r, city, peak_reserve=167)
        assert not taps


def test_pc_peak_rejects_two_ticks_during_one_short_check():
    city, events, cafe = cafe_pages()
    tick, jump = [replace(city, hits=[*city.hits[:-1], hit(f"{n}/300", 1090, 40)])
                  for n in (169, 170)]
    r, taps = replay(city, tick, jump, jump, events, events, events, cafe)
    with pytest.raises(Manual, match="行程"):
        coffee.route_to_shop(r, city, peak_reserve=167)
    assert not taps


@pytest.mark.parametrize("recover", [True, False])
def test_pc_schedule_report_waits_for_a_late_page_without_blind_input(recover):
    city = replace(overview(), hits=[*overview().hits[:-1], hit("300/300", 1098, 40)])
    gap = page()
    r, taps = replay(gap, replace(gap, transition=True), *([city if recover else gap] * 16))
    assert leisure.report(r) is recover
    assert not taps and r.task == "activity" and 0 < r.clock() < 6


def test_pc_schedule_report_waits_after_leaving_training():
    city = replace(overview(), hits=[*overview().hits[:-1], hit("300/300", 1098, 40)])
    r, taps = replay(training(), page(), menu(), menu(), menu(), city, city, city, city)
    r.return_home = Mock()
    assert leisure.report(r)
    assert r.return_home.call_count == 2 and taps == [(300, 398)]


def test_pc_schedule_report_waits_for_difficulty_after_a_blank():
    city = replace(overview(), hits=[*overview().hits[:-1], hit("300/300", 1098, 40)])
    r, taps = replay(page(), stage(), stage(), menu(), menu(), menu(), city, city, city, city)
    r.return_home = Mock()
    assert leisure.report(r)
    assert taps == ["Esc", (300, 398)] and r.task == "activity"


def test_previous_stage_without_a_button_waits_for_the_same_difficulty():
    old = stage()
    faded = replace(old, hits=[h for h in old.hits if h.text != "进入历练"])
    r, taps = replay(page(), stage(), stage(), training())
    r.expected_name = "狼王的狩猎"
    assert combat_nav.other_stage(r, faded, r.expected_name).scene == "training"
    assert taps == ["Esc"]


def test_pc_uses_companion_shortcut_and_independent_names():
    profile = page(
        ("侧写", 85, 32),
        ("厄什栗", 97, 50),
        ("厄什栗", 237, 214),
        ("默契等级", 455, 182),
        ("赠礼", 557, 162),
    )
    r, taps = replay(menu(), menu(), menu(), profile)
    assert gift_profile.open_profile(r, menu(), "厄什栗") is profile
    assert gift_profile.name(profile) == "厄什栗" and taps == [(757, 399)]
    profile.hits[2] = hit("法索", 237, 214)
    assert not gift_profile.name(profile)
    role = page(
        ("角色身份", 97, 32),
        ("法索·侦探", 109, 51),
        ("法索", 203, 263),
        ("查看手法", 221, 407),
        ("潜质突破", 280, 658),
    )
    assert gift_profile.identity_name(role) == "法索"
    assert not gift_profile.identity(replace(role, pc=False))


def test_pc_clock_cancel_only_and_zero_ambiguity():
    popup = refill(71)
    directory = training()
    directory.hits[-1] = hit("71/240+", 1079, 39)
    r, taps = replay(directory, directory, popup, popup, directory)
    assert "16:48:03" in energy_clock.read_clock(r)
    assert taps == [(1121, 41), (525, 508)]
    clock = page(
        ("空闲行程补充", 386, 193),
        ("选择空闲行程补充方式", 440, 232),
        ("下次恢复00:00:10完全恢复52:24:10", 626, 462),
        ("168/300", 1121, 40),
        ("取消", 525, 508),
        ("确认", 754, 507),
    )
    city = overview()
    r, taps = replay(city, city, clock, clock, city)
    assert "52:24:10" in leisure.read_clock(r)
    assert taps == [(1056, 40), (525, 508)]
    assert not leisure.cancel_point(popup) and not energy_clock.cancel_point(clock)
    popup.hits.append(hit("取消", 495, 544))
    assert not energy_clock.cancel_point(popup)
    assert not leisure.CLOCK.countdown(clock, 167)


def test_pc_stabilizer_pixel_and_text_guards():
    image = Image.new("L", screens.BASE)
    draw = ImageDraw.Draw(image)
    draw.rectangle((547, 253, 637, 357), outline=240, width=2)
    assert screens.stabilizer_selected(image, pc=True)
    assert not screens.stabilizer_selected(image)
    draw.rectangle((643, 253, 733, 357), outline=240, width=2)
    assert not screens.stabilizer_selected(image, pc=True)
    assert energy.offer(refill()) == energy.Stock(6, 620, "20/240", (754, 507))
    for text in (
        "消耗60反应釜晶体补充60精力",
        "消耗2稳定剂补充120精力",
        "取消",
        "已购买",
    ):
        popup = refill()
        popup.hits.append(hit(text, 640, 392))
        with pytest.raises(Manual):
            energy.offer(popup)
    with pytest.raises(Manual):
        energy.offer(replace(refill(), pc=False))


@pytest.mark.parametrize(
    "have,held,crystals,valid",
    [(80, 5, 620, True), (81, 5, 620, True), (80, 6, 620, False), (80, 5, 560, False)],
)
def test_pc_stabilizer_after_counts_before_next_round(tmp_path, have, held, crystals, valid):
    after = refill(have, held, crystals)
    r, taps = replay(
        stage(),
        refill(),
        refill(),
        stage(80),
        stage(80),
        stage(80),
        after,
        after,
        stage(have),
    )
    r.battle_name, r.battle_tier, r.battle_budget, r.stabilizer_used = (
        "实战锻炼",
        "三阶",
        100,
        0,
    )
    book = Ledger(r.serial, Mock(), tmp_path)
    settings = Practice(refill=True, mode="basic")
    if valid:
        assert energy.restore(r, book, "20/240", settings) == f"{have}/240"
        assert book.latest("refill")["after"] == {
            "have": f"{have}/240",
            "held": 5,
            "crystals": 620,
        }
    else:
        with pytest.raises(Manual, match="晶体不变"):
            energy.restore(r, book, "20/240", settings)
        assert book.latest("refill")["state"] == "pending"
    assert taps == [(1159, 41), (754, 507), (1159, 41), (525, 508)]


def test_pc_weekly_count_tier_and_esc_without_user_template():
    v = stage(72, weekly=True)
    assert screens.entrance(v, "三阶", "永恒与瞬息").point == (1112, 657)
    assert screens.weekly_left(v) == 3 and not screens.weekly_left(replace(v, pc=False))
    image = Image.new("RGB", screens.BASE)
    image.paste("white", (165, 211, 235, 236))
    for y in (277, 331, 385):
        image.paste((90, 90, 90), (212, y - 5, 227, y + 5))
    assert screens.unlocked_tier(v, image) == 3
    r, taps = replay(v, v, training())
    assert combat_nav.close_difficulty(r, "永恒与瞬息", "三阶").scene == "training"
    assert taps == ["Esc"]


def test_pc_assistance_is_separate_from_estate_claim():
    ready = pc_estate_board(ready=False)
    ready.hits.extend([hit("协助完成，可领取奖励", 1114, 111), hit("2", 1225, 139)])
    report = page(("协助报告", 640, 159), ("关闭", 469, 658), ("一键协助", 809, 658))
    assert identify(report).key == "estate_report"
    done = pc_estate_board(ready=False)
    done.hits.append(hit("2/2", 1225, 139))
    r, taps = replay(ready, report, report, done)
    r.task = "estate"
    assert estate.assist(r, ready) is done and not r.claim_started
    assert taps == [(1225, 109), (809, 658)]
    bad = replace(report, hits=report.hits + [hit("消耗100", 810, 616)])
    assert identify(bad).mode == "manual"
    r, taps = replay(ready, *[bad] * 6)
    with pytest.raises(Manual):
        estate.assist(r, ready)
    assert taps == [(1225, 109)]


def test_pc_assistance_recovers_missing_badge_and_uses_latest_report_button():
    missing = pc_estate_board(ready=False)
    missing.hits.extend([
        Hit("协助完成，", (1041, 101, 71, 20)),
        Hit("可领取奖励", (1115, 102, 72, 20)),
    ])
    ready = replace(missing, hits=missing.hits + [hit("2", 1225, 139)])
    first = pc_estate_board(ready=False)
    first.hits.extend([hit("协助完成可领取奖励", 1114, 111), hit("2", 1225, 139)])
    assert first.scene == ready.scene == "estate"
    report = page(("协助报告", 640, 159), ("关闭", 469, 658), ("一键协助", 809, 658))
    latest = page(("协助报告", 640, 159), ("关闭", 471, 659), ("一键协助", 811, 659))
    done = pc_estate_board(ready=False)
    done.hits.append(hit("2/2", 1225, 139))
    r, taps = replay(missing, ready, ready, report, latest, done)
    r.task = "estate"
    assert estate.assist(r, first) is done
    assert taps == [(1225, 109), (811, 659)]

    changed = replace(missing, hits=missing.hits + [hit("1", 1225, 139)])
    r, taps = replay(changed)
    r.task = "estate"
    with pytest.raises(Manual):
        estate.assist(r, first)
    assert not taps


def test_pc_assistance_never_exempts_partial_reminders_or_reward_dialogs():
    board = pc_estate_board()
    board.hits.append(Hit("可领取奖励", (1115, 102, 72, 20)))
    assert not screens.assistance(board) and not screens.estate_header(board)
    board.hits.extend([Hit("协助完成，", (1041, 101, 71, 20)), hit("领取奖励", 640, 655)])
    assert not screens.estate_header(board)


def estate_image(*, crest=True, hand=True, dot=True):
    image = Image.new("RGB", screens.BASE)
    draw = ImageDraw.Draw(image)
    gold = (230, 196, 135)
    if crest:
        for x in (37, 47, 57):
            draw.rectangle((x, 35, x + 2, 57), fill=gold)
        draw.polygon(((37, 41), (48, 30), (59, 41)), fill=gold)
    draw.ellipse((1199, 84, 1252, 137), fill=(19, 41, 93))
    if hand:
        draw.ellipse((1216, 106, 1235, 122), outline=gold, width=3)
    if dot:
        draw.ellipse((1241, 87, 1250, 96), fill=(216, 45, 20))
    return image


@pytest.mark.parametrize("missing", ["crest", "hand", "dot", None])
def test_pc_estate_icon_pair_without_phase_or_assistance_text(missing):
    board = pc_estate_board()
    board.hits = [h for h in board.hits if h.text not in ("计划阶段", "里程碑")]
    reads = {(1206, 126, 38, 24): "3", (1211, 127, 29, 23): "3"}
    image = estate_image(**({missing: False} if missing else {}))
    pc_ui.estate_fields(board, lambda box: reads.get(box, ""), image)
    assert bool(screens.income(board)) == (missing != "crest")
    assert bool(screens.assistance(board)) == (missing is None)
    if not missing:
        assert identify(board).key == "estate"
        assert screens.value(board, r"[1-3]", 1225, 139) == "3"
        board.hits.append(hit("确认购买", 640, 361))
        assert not screens.income(board)


def test_pc_assistance_rechecks_badge_and_rejects_conflicts():
    ready = pc_estate_board(ready=False)
    ready.hits.extend([hit("协助完成，可领取奖励", 1114, 111), Hit("3", (1212, 130, 20, 12), .86)])
    pc_ui.estate_fields(ready, lambda _: "3")
    assert screens.at(ready, "3", 1225, 139, threshold=.94)
    changed = replace(ready, hits=[h for h in ready.hits if h.text != "3"] + [hit("3/3", 1225, 139)])
    wallet = replace(ready, hits=[hit("999", 1008, 40) if h.point == (1008, 40) else h for h in ready.hits])
    gap = page()
    for frames in ((changed,), (wallet,), (gap,) * 5):
        runner, taps = replay(*frames)
        with pytest.raises(Manual):
            estate.assist(runner, ready)
        assert not taps


def test_pc_assist_waits_for_an_animated_report_and_never_reopens_it():
    ready = pc_estate_board(ready=False)
    ready.hits.extend([hit("协助完成，可领取奖励", 1114, 111), hit("3", 1225, 139)])
    report = page(("协助报告", 639, 158), ("关闭", 470, 658), ("一键协助", 813, 657))
    gap = page(("协助报告", 639, 158))
    done = pc_estate_board(ready=False)
    done.hits.append(hit("3/3", 1225, 139))
    runner, taps = replay(ready, ready, report, gap, report, report, done)
    runner.task = "estate"
    assert estate.assist(runner, ready) is done
    assert taps == [(1225, 109), (813, 657)]


def test_two_free_items_use_pc_pitch_and_verify_both_icons():
    frame = Image.new("RGB", screens.BASE)
    v = page(("已获得", 640, 156), ("点击空白区域关闭", 640, 664))
    for x, width in ((592, 6), (688, 30)):
        frame.paste("red", (x - 40, 354, x + 40, 434))
        frame.paste("blue", (x - 25, 361, x + 25, 413))
        frame.paste("white", (x - width // 2, 440, x + width // 2, 451))
    reader = lambda box: "1" if box[0] < 610 else "5000"
    free_rewards.read_center_count(v, frame, reader)
    warrant_rewards.read_drops(v, frame, reader)
    assert free_rewards.close_button(v).point == (640, 664)
    assert free_rewards.confirmed_counts(v, v) == [1, 5000]
    other = replace(v, rail_drops=v.rail_drops[::-1])
    assert not free_rewards.confirmed_counts(v, other)
    assert not free_rewards.close_button(replace(v, pc=False))
    assert not free_rewards.close_button(
        replace(v, hits=v.hits + [hit("确认", 754, 507)])
    )


def test_pc_recovers_only_a_confirmed_crash_before_input_once(tmp_path):
    r, taps = replay()
    session = PipelineSession(runner=r, request={"op": "run"}, root=tmp_path)
    session.can_recover = True
    r.report(identify(menu()))
    assert not _can_recover_task(session, "mail")
    r.device.exit_reason = lambda: 4
    r.device.recover_client = Mock()
    for kind in ("gift", "coffee", "battle", "roam"):
        assert not _can_recover_task(session, kind)
    r.claim_started = True
    assert not _can_recover_task(session, "mail")
    r.claim_started = False
    _prepare_pc_recovery(session, "mail")
    assert not _can_recover_task(session, "mail")
    r.device.recover_client.assert_called_once_with(r.vision)
    assert not taps


@pytest.mark.parametrize(
    "code,result", [(0, 1), (259, None), (1, None), (0xC0000005, 4)]
)
def test_pc_process_exit_distinguishes_close_from_crash(code, result):
    device = pc.PCDevice.__new__(pc.PCDevice)
    device.desktop = Mock()
    device._client = object()
    device.desktop.client_exit_code.return_value = code
    assert device.exit_reason() == result
    device.wait = Mock()
    device.game = "only-this-game"
    device.prepare = Mock()
    device.desktop.locate.return_value = object()
    with pytest.raises(FocusLost):
        device.recover_client(Mock())
    device.prepare.assert_not_called()


def test_pc_difficulty_escape_rechecks_after_gap_and_stops_on_change():
    first = stage()
    moved = replace(first, hits=[*first.hits[:4], hit("进入历练", 1120, 659), *first.hits[5:]])
    runner, taps = replay(first, page(), first, moved, training())
    assert combat_nav.close_difficulty(runner, "实战锻炼", "三阶").scene == "training"
    assert taps == ["Esc"]
    runner, taps = replay(first, stage(weekly=True))
    with pytest.raises(Manual):
        combat_nav.close_difficulty(runner, "实战锻炼", "三阶")
    assert not taps


@pytest.mark.parametrize("change", ["fade", "price", "stage", "missing"])
def test_daily_cleanup_rechecks_a_fading_difficulty_page(change):
    from msa.pipeline.handlers_enter import _enter_cleanup

    first = stage()
    first.hits = [h for h in first.hits if h.text != "进入历练"]
    if change == "price":
        first.hits[4] = hit("消耗：60", 1113, 621)
    assert first.scene == "battle_stage"
    frames = [first] * 6 if change == "missing" else [page(), stage(), stage(weekly=change == "stage"), menu()]
    runner, taps = replay(*frames)
    runner.task = "enter"
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["mail"]})
    session.scratch.update({"enter.landed_view": first, "enter.next_task": "mail", "enter.valid": {"home"}})
    if change == "fade":
        assert _enter_cleanup(session, None, None, {})
        assert taps == ["Esc"]
    else:
        with pytest.raises(Manual):
            _enter_cleanup(session, None, None, {})
        assert not taps


@pytest.mark.parametrize("problem", ["motion", "price", "balance"])
def test_pc_difficulty_escape_rejects_unstable_or_conflicting_frames(problem):
    first, second = stage(), stage()
    if problem == "motion":
        second.hits[4] = hit("进入历练", 1126, 657)
    elif problem == "price":
        second.hits[5] = hit("消耗：60", 1113, 621)
    else:
        second.hits.append(hit("35/240+", 1140, 39))
    runner, taps = replay(*([first, second] * 3))
    with pytest.raises(Manual):
        combat_nav.close_difficulty(runner, "实战锻炼", "三阶")
    assert not taps
