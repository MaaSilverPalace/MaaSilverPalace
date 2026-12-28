"""PC arena, offer and settlement checks using generated pixels and a local ledger."""

from dataclasses import replace
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw

from msa import capabilities, combat, combat_nav, pc_hud, pc_weekly, rewards, screens
from msa.flow import Manual, TaskOptions
from msa.ledger import Ledger
from msa.pipeline import PipelineSession, execute_graph, run_pipeline
from msa.practice import Practice
from msa.states import identify
from tests.pipeline_battle_replay import (
    _battle_registry,
    _isolated_pipeline_dir,
    _make_runner,
    _stage_view,
    _write_plan,
)
from tests.test_pc_adaptation import replay, stage
from tests.test_pc_layout import city, hit, page, training


def arena(*, prompt=False):
    view = page(("Esc", 47, 60), ("历练完成", 68, 179))
    view.hits[0] = replace(view.hits[0], score=.73)
    if prompt:
        view.hits[1] = replace(view.hits[1], score=.805)
        view.hits.extend([hit("F", 631, 375), hit("领取奖励", 727, 374)])
    return view


def offer(energy=97):
    return page(
        ("领取奖励", 365, 192), ("可消耗精力领取对应奖励，请确认是否领取", 513, 249),
        ("消耗x60获取奖励", 534, 318), ("放弃奖励", 524, 507),
        ("领取奖励", 753, 506), (f"{energy}/240+", 1193, 38),
    )


def card():
    image = Image.new("RGB", screens.BASE)
    image.paste((240, 215, 106), (870, 312, 882, 324))
    return image


@pytest.mark.parametrize("name,boss", [("永恒与瞬息", "生与死"), ("告别与焚毁", "灰姑娘")])
def test_boss_uses_its_own_objective_and_only_paired_field_prompt(name, boss):
    view = arena(prompt=True)
    assert pc_hud.weekly_goal(view, name, f"击败“{boss}”")
    assert not pc_hud.weekly_goal(view, name, "击败“未知”")
    assert pc_hud.completed_trial(view)
    assert not pc_hud.completed_trial(replace(view, pc=False))
    assert not pc_hud.completed_trial(replace(view, hits=view.hits[:-1]))
    for extra in ["支付", "09:55.80", "击败“灰姑娘”", "战斗失败", "放弃奖励"]:
        assert not pc_hud.completed_trial(replace(view, hits=view.hits + [hit(extra, 636, 121)]))
    fading = page(("Esc", 46, 60), ("历练完成", 79, 179), ("|领取奖励", 728, 375))
    runner, taps = replay(view, fading, view, view, offer())
    runner.battle_name, runner.weekly_arena = name, True
    assert pc_weekly.approach(runner)
    assert taps == ["F"] and runner.last_state.key == "weekly_claim"


def test_white_shaft_with_wings_and_warm_flash_are_distinct():
    image = Image.new("RGB", screens.BASE)
    d = ImageDraw.Draw(image)
    d.rectangle((595, 265, 685, 335), fill=(192, 205, 232))
    d.line((640, 201, 640, 399), (190, 207, 239), width=3)
    d.ellipse((631, 291, 649, 309), fill="white")
    point = pc_weekly.orb(image)
    assert point and abs(point[0] - 640) < 10 and abs(point[1] - 300) < 10
    d.rectangle((595, 265, 685, 335), fill=(247, 203, 182))
    d.ellipse((631, 291, 649, 309), fill="white")
    assert not pc_weekly.orb(image)


def test_furnace_finds_distant_wings_and_rejects_flame_or_duplicate():
    image = Image.new("RGB", screens.BASE, (84, 38, 26))
    d = ImageDraw.Draw(image)
    d.ellipse((206, 137, 226, 161), fill=(255, 235, 189))
    assert not pc_weekly.furnace_orb(image)
    for x in (690, 320):
        d.rectangle((x - 6, 258, x + 6, 270), fill=(201, 213, 239))
        d.line((x - 15, 264, x + 15, 264), fill=(201, 225, 244), width=3)
        d.rectangle((x - 2, 262, x + 2, 266), fill="white")
        if x == 690:
            kind, cx, cy = pc_weekly._target(arena(), image, pc_weekly.FURNACE)
            assert kind == "far" and abs(cx - x) <= 2 and abs(cy - 264) <= 2
            assert pc_weekly._target(arena(), image, pc_weekly.ORB_STAGE)[0] == "search"
    assert not pc_weekly.furnace_orb(image)


@pytest.mark.parametrize("title_x", [70, 86, 89])
def test_squad_crest_can_merge_but_never_tap_a_paid_prompt(title_x):
    view = page(("搭档", title_x, 43), ("快速编队", 917, 657), ("开始战斗", 1143, 657))
    assert screens.squad_button(view).point == (1143, 657)
    view.hits.append(hit("消耗精力", 515, 318))
    assert not screens.squad_button(view)


def test_squad_animation_requires_two_new_complete_frames_before_start():
    panel = page(("调整反应釜", 83, 660), ("快速编队", 917, 657),
                 ("开始战斗", 1142, 657), ("关闭", 1230, 42, "close"))
    ready = replace(panel, hits=panel.hits + [hit("搭档", 88, 42)])
    assert not screens.squad_button(panel) and screens.pc_squad_loading(panel)
    for fading in (panel, replace(panel, transition=True)):
        r, taps = replay(fading, ready, ready)
        combat_nav.stable_tap(r, ready, screens.squad_button, "开始战斗")
        assert taps == [(1142, 657)]
    for invalid in (
        replace(panel, hits=panel.hits[1:]), replace(panel, hits=panel.hits[:-1]),
        replace(panel, hits=panel.hits + [hit("消耗晶体", 600, 350)]),
        replace(panel, pc=False),
    ):
        r, taps = replay(invalid, ready, ready)
        with pytest.raises(Manual):
            combat_nav.stable_tap(r, ready, screens.squad_button, "开始战斗")
        assert taps == []
    r, taps = replay(*[panel] * 10)
    with pytest.raises(Manual):
        combat_nav.stable_tap(r, ready, screens.squad_button, "开始战斗")
    assert not taps


def test_weekly_only_plan_does_not_require_ordinary_marker():
    req = {"op": "run", "tasks": ["battle"], "farmTargets": list(pc_weekly.ORB_STAGES), "allowWeekly": True}
    assert capabilities.pc_request(req, TaskOptions(), lambda *a, **k: None, ready=False) is req
    for changed in ({"allowWeekly": False}, {"farmTargets": ["实战锻炼", "永恒与瞬息"]},
                    {"farmTargets": []}, {"farmTargets": ["未知"]}):
        assert capabilities.pc_request({**req, **changed}, TaskOptions(), lambda *a, **k: None,
                                       ready=False) is None


@pytest.mark.parametrize("extra", ["消耗x30获取奖励", "2倍", "晶体", "购买", "取消", "领取奖励",
                                  "本周可收取奖励次数：1/3", "放弃奖励", "98/240+"])
def test_single_weekly_offer_rejects_mixed_prompts(extra):
    view = offer()
    assert identify(view).key == "weekly_claim" and not screens.reward_prompt(view)
    assert not screens.weekly_offer(replace(view, pc=False))
    view.hits.append(hit(extra, 1150, 38))
    assert not screens.weekly_offer(view)


@pytest.mark.parametrize("case", ["other_run", "quota", "paid", "reserve", "other_stage",
                                 "changed", "conflict", "no_selection", "not_allowed"])
def test_weekly_offer_without_quota_must_match_current_run(case, tmp_path):
    image = card()
    frames = [offer(), offer()]
    if case == "paid":
        frames[1].hits.append(hit("晶体", 580, 318))
    elif case == "changed":
        frames[1:] = [offer(100), offer(100)]
    elif case == "conflict":
        frames[1].hits.append(hit("95/240+", 1150, 38))
    elif case == "no_selection":
        image = Image.new("RGB", screens.BASE)
    runner, taps = replay(*[image] * len(frames))
    runner.vision.read = lambda _: frames.pop(0)
    runner.battle_name = "告别与焚毁" if case == "other_stage" else "永恒与瞬息"
    runner.battle_tier = "一阶"
    runner.weekly_offer_id = "other" if case == "other_run" else "this"
    runner.weekly_left = 2 if case == "quota" else 3
    runner.allow_weekly = case != "not_allowed"
    book = Ledger(runner.serial, runner.emit, tmp_path)
    row = book.save({
        "kind": "battle", "id": "this", "task": screens.battle_task("一阶", "永恒与瞬息"),
        "before": {"weekly": 3, "cost": 60, "have": "96/240"}, "progress": "1/1", "options": {},
    }, "verified", "胜利")
    with pytest.raises(Manual):
        rewards.submit(runner, book, row, Practice(reward="weekly", reserve=40 if case == "reserve" else 0))
    assert not taps and book.latest("battle") == row


def case_receipt():
    view = page(("历练成功", 639, 159), ("获得", 639, 189), ("8750", 535, 454),
                ("300", 830, 453), ("确认", 640, 658))
    view.hits[0] = replace(view.hits[0], score=.868)
    return view


def test_weekly_confirm_is_only_a_five_drop_pc_receipt():
    win = case_receipt()
    assert identify(win).key == "battle_success"
    assert not screens.victory(win)
    assert pc_weekly.result_exit(win) is win.hits[-1]
    for i in range(len(win.hits)):
        assert not pc_weekly.result_exit(replace(win, hits=win.hits[:i] + win.hits[i + 1:]))
    for extra in (hit("确认", 636, 255), hit("退出历练", 469, 658), hit("领取奖励", 753, 506),
                  hit("重试", 809, 657), hit("消耗x60", 535, 319), hit("购买", 808, 249),
                  hit("双倍", 417, 300), hit("其他按钮", 900, 630)):
        assert not pc_weekly.result_exit(replace(win, hits=win.hits + [extra]))
    for invalid in (replace(win, pc=False), replace(win, transition=True),
                    replace(win, hits=win.hits[:-1] + [hit("确认", 640, 511)])):
        assert not pc_weekly.result_exit(invalid)


def test_weekly_receipt_uses_distinct_card_slots_not_fixed_loot_amounts():
    win = case_receipt()
    win.hits[2] = hit("14500", 731, 452)
    assert identify(win).key == "battle_success"
    for x, y in ((826, 453), (640, 285)):
        win.hits[2] = hit("14500", x, y)
        assert not pc_weekly.result_exit(win)


@pytest.mark.parametrize("claim,review", [("single", False), ("double", False), ("weekly", True)])
def test_weekly_confirm_requires_current_weekly_submission(tmp_path, claim, review):
    win = case_receipt()
    r, taps = replay(*[win] * 50)
    book = Ledger(r.serial, r.emit, tmp_path)
    row = book.save({
        "kind": "battle", "id": "test", "task": screens.battle_task("一阶", "永恒与瞬息"),
        "before": {"weekly": 2, "cost": 60, "have": "66/240"},
    }, "pending", "提交", claim=claim)
    with pytest.raises(Manual):
        rewards.finish(r, book, row, review=review)
    assert not taps and book.latest("battle") == row


@pytest.mark.parametrize("one_button", [False, True])
@pytest.mark.parametrize("name,tier,quota,entry,have,remaining", [
    ("永恒与瞬息", "三阶", 3, 96, 97, 37),
    ("告别与焚毁", "一阶", 1, 60, 60, 0),
    ("告别与焚毁", "一阶", 1, 60, 60, 1),
])
def test_weekly_f_to_one_submit_and_both_counters(
    tmp_path, monkeypatch, one_button, name, tier, quota, entry, have, remaining,
):
    def difficulty(energy, left):
        view = stage(energy, weekly=True, left=left)
        view.hits[:2] = [hit(name, 113, 43), hit(f"{name}·{tier}", 1035, 80)]
        return view

    win = case_receipt() if one_button else page(
        ("历练成功", 639, 159), ("获得", 639, 189), ("退出历练", 469, 658), ("再来一次", 809, 657)
    )
    balance = difficulty(remaining, quota - 1)
    prompt, image = arena(prompt=True), card()
    stale = difficulty(have, quota)
    offers = [offer(entry), offer(have), offer(have)]
    if entry != have:
        # One natural tick while the counter is redrawing. Discard the pre-gap button.
        offers[1:1] = [offer(entry), offer(entry)]
        offers[2].hits.pop()
        offers[-1].hits[-2] = hit("领取奖励", 757, 506)
    r, taps = replay(prompt, prompt, *[image] * len(offers), prompt, arena(), win, win,
                     stale, stale, difficulty(remaining, quota), balance, balance)
    r.vision.read = lambda value: offers.pop(0) if value is image else value
    r.battle_name, r.battle_tier, r.task = name, tier, "battle"
    r.weekly_arena, r.allow_weekly, r.same_next = True, True, False
    r.battle_total, r.weekly_left = 1, quota
    book = Ledger(r.serial, r.emit, tmp_path)
    row = book.save({
        "kind": "battle", "id": "one", "task": screens.battle_task(tier, name),
        "before": {"weekly": quota, "cost": 60, "have": f"{entry}/240"}, "options": {},
    }, "pending", "进场")
    monkeypatch.setattr(combat, "fight", lambda *_: {"普攻": 41})
    settings = Practice(reward="weekly")
    assert combat.finish_round(r, book, row, settings)[1] == f"{remaining}/240"
    saved = book.latest("battle")
    assert saved["matched"] and saved["state"] == "complete" and saved["claim"] == "weekly"
    assert saved["before"]["have"] == f"{have}/240" and saved["entry"] == f"{entry}/240"
    assert saved["after"] == {"have": f"{remaining}/240", "weekly": quota - 1}
    with pytest.raises(Manual):
        combat.finish_round(r, book, row, settings)
    assert taps == ["F", (757 if entry != have else 753, 506), (640 if one_button else 469, 658)]


@pytest.mark.parametrize("case", ["direct", "quota_only", "energy_only", "wrong_stage", "single_exit", "retry"])
def test_weekly_result_without_replay_button(tmp_path, case):
    after = stage(97 if case == "quota_only" else 37, weekly=case != "wrong_stage",
                  left=3 if case == "energy_only" else 2)
    if case in ("single_exit", "retry"):
        after = page(("历练成功", 639, 159), ("获得", 639, 189), ("退出历练", 640, 658))
        if case == "retry":
            after.hits.append(hit("重试", 810, 658))
    r, taps = replay(*[after] * 50)
    book = Ledger(r.serial, r.emit, tmp_path)
    pending = book.save({
        "kind": "battle", "id": "week", "task": screens.battle_task("三阶", "永恒与瞬息"),
        "before": {"weekly": 3, "cost": 60, "have": "97/240"},
    }, "pending", "提交", claim="weekly")
    if case in ("single_exit", "direct"):
        result = rewards.finish(r, book, pending)
        assert result["receipt"]
        if case == "direct":
            assert result["evidence"] == "weekly_counters"
    else:
        with pytest.raises(Manual):
            rewards.finish(r, book, pending)
        assert book.latest("battle") == pending
    assert taps == ([(640, 658)] if case == "single_exit" else [])


def test_pc_opens_catalogue_from_other_difficulty_only_for_expected_plan():
    previous = stage(98, weekly=True)
    cases = training(("告别与焚毁", 599, 214), ("60", 695, 213), ("前往", 636, 557))
    r, taps = replay(previous, previous, cases)
    target = "告别与焚毁"
    assert not combat_nav.other_stage(r, previous, target)
    r.expected_name = target
    r.repeat_stage = True
    assert not combat_nav.other_stage(r, previous, target)
    r.repeat_stage = False
    assert not combat_nav.other_stage(r, replace(previous, pc=False), target)
    assert not combat_nav.other_stage(r, replace(previous, hits=previous.hits+[hit("支付", 600, 120)]), target)
    assert combat_nav.other_stage(r, previous, target) is cases
    assert taps == ["Esc"]


def test_pc_previous_gate_map_requires_a_new_plan_and_matching_observations():
    previous = page(
        ("电激实验", 987, 40), ("可获得奖励：", 964, 513), ("消耗精力：30", 1083, 613),
        ("前往", 993, 658), ("追踪", 1168, 658),
    )
    target = "重力实验"
    home = city()
    pc_hud.enrich(home)
    r, taps = replay(previous, home)
    assert not combat_nav.other_stage(r, previous, target)
    r.expected_name = "电激实验"
    assert not combat_nav.other_stage(r, previous, "电激实验")
    r.expected_name = target
    assert not combat_nav.other_stage(r, replace(previous, pc=False), target)
    assert not combat_nav.other_stage(
        r, replace(previous, hits=previous.hits + [hit("支付", 600, 120)]), target
    )
    r.repeat_stage = True
    assert not combat_nav.other_stage(r, previous, target)
    r.repeat_stage = False
    assert combat_nav.other_stage(r, previous, target) is home
    assert taps == ["Esc"]
    for changed in (home, replace(previous, hits=previous.hits[:-1]),
                    replace(previous, hits=previous.hits[:3] + [hit("快速移动", 1083, 657)])):
        r, taps = replay(*([changed] * 5))
        r.expected_name = target
        with pytest.raises(Manual):
            combat_nav.other_stage(r, previous, target)
        assert not taps


@pytest.mark.parametrize("pipeline", [False, True])
@pytest.mark.parametrize("source", ["difficulty", "map"])
def test_explicit_pc_location_plan_can_leave_a_prior_stage_without_starting(tmp_path, pipeline, source):
    if source == "map":
        previous = page(
            ("电激实验", 987, 40), ("可获得奖励：", 964, 513), ("消耗精力：30", 1083, 613),
            ("前往", 993, 658), ("追踪", 1168, 658),
        )
    else:
        previous = _stage_view("实战锻炼", energy_text="8/240+", pc=True)
    name = "永恒与瞬息"
    cases = training((name, 409, 214), ("60", 507, 213), ("前往", 448, 557))
    cases.hits[4] = hit("8/240+", 1079, 38)
    target = replace(stage(8, weekly=True), unlocked_tier=3)
    prior = [previous] * (2 if source == "map" else 3)
    runner, dev = _make_runner(prior + [cases] * 3 + [target], is_pc=True)
    runner.farm_revision = str(uuid4())
    _write_plan(tmp_path, runner.serial, runner.farm_revision, [
        {"Name": name, "Category": "重案回顾", "Limit": 1, "Marks": [], "Tier": 3},
    ])
    settings = Practice(mode="party")
    if pipeline:
        status = run_pipeline(
            runner, {"op": "practice", "practice": settings, "intent": "locate"},
            root=tmp_path, registry=_battle_registry(), pipeline_dir=_isolated_pipeline_dir(tmp_path),
        )
    else:
        status, _ = combat.operate(runner, settings, "locate", tmp_path)
    assert status == "done"
    assert runner.battle_name == name and runner.battle_tier == "三阶"
    assert dev.taps == [("back",), ("tap", 448, 557)]
    assert not (tmp_path / "actions.jsonl").exists()


def test_weekly_camera_changes_only_after_stable_frames_and_stops_on_static_scene(monkeypatch):
    image = Image.new("RGB", screens.BASE)
    r, taps = replay(*[image] * 9)
    r.vision.read = lambda _: arena()
    r.battle_name, r.weekly_arena = pc_weekly.FURNACE, True
    r.device.turn = lambda *args: taps.append(("turn", *args))
    r.device.walk = lambda *args: taps.append(("walk", *args))
    points = iter([(750, 287, 9), (612, 280, 9)] + [(610, 280, 9)] * 7)
    monkeypatch.setattr(pc_weekly, "furnace_orb", lambda _: next(points))
    with pytest.raises(Manual, match="视角没有变化"):
        pc_weekly.approach(r)
    assert taps == [("walk", 0, -110, 950)] * 2


def test_furnace_turn_sees_dark_wall_gradients_but_ignores_exposure_and_sparks():
    import numpy as np

    wall = np.full((36, 60), 36, dtype=np.int16)
    flash = wall + 25
    flash[4:8, 8:12] = 245
    assert not combat_nav._background_changed(wall, flash, low_contrast=True)
    pan = wall + np.repeat([-14, 0, 14], 20)
    assert combat_nav._background_changed(wall, pan, low_contrast=True)


def test_centred_orb_can_get_closer_without_shifting_against_a_wall(monkeypatch):
    images = []
    for width in (47, 60, 69):
        im = Image.new("RGB", screens.BASE)
        left = 645 - width // 2
        im.paste((211, 222, 252), (left, 268, left + width, 275))
        images.extend([im, im])
    prompt = arena(prompt=True)
    r, taps = replay(*images, prompt, prompt, offer())
    r.vision.read = lambda im: arena() if isinstance(im, Image.Image) else im
    r.battle_name, r.weekly_arena = pc_weekly.FURNACE, True
    r.device.walk = lambda *args: taps.append(args)
    monkeypatch.setattr(pc_weekly, "orb", lambda _: (645, 270))
    assert pc_weekly.approach(r)
    assert taps == [(0, -110, 520)] * 3 + ["F"]


def test_furnace_short_step_and_recover_only_under_the_orb(monkeypatch):
    plain = Image.new("RGB", screens.BASE)
    glow = plain.copy()
    glow.paste((199, 215, 240), (280, 66, 850, 84))
    win, prompt = arena(), arena(prompt=True)
    r, taps = replay(plain, plain, glow, glow, glow, plain, plain, offer())
    views = iter([win, win, prompt, win, win, prompt, prompt])
    r.vision.read = lambda im: next(views) if isinstance(im, Image.Image) else im
    r.battle_name, r.weekly_arena = pc_weekly.FURNACE, True
    r.device.walk = lambda *args: taps.append(args)
    monkeypatch.setattr(pc_weekly, "orb", lambda _: (610, 216))
    assert pc_weekly.approach(r)
    assert taps == [(0, -110, 210), (0, 110, 210), "F"]


def test_weekly_prompt_needs_a_fresh_pair_after_window_recovery():
    from msa.ui_stability import reset_observations

    prompt = arena(prompt=True)
    r, taps = replay(prompt, prompt, *[page(("提示", 641, 211))] * 12)
    r.battle_name, r.weekly_arena = pc_weekly.FURNACE, True
    capture = r.device.screenshot
    count = 0

    def interrupted():
        nonlocal count
        count += 1
        if count == 2:
            reset_observations()
        return capture()

    r.device.screenshot = interrupted
    with pytest.raises(Manual, match="未确认历练"):
        pc_weekly.approach(r)
    assert taps == []


@pytest.mark.parametrize("pipeline", [False, True])
def test_pc_repeat_uses_verified_directory_when_return_has_no_f_prompt(
    tmp_path, pipeline
):
    name = "凶手的执意"
    directory = training((name, 565, 216), ("30", 514, 307), ("前往", 581, 305))
    travel = page(
        (name, 997, 40), ("可获得奖励：", 964, 513),
        ("消耗精力：30", 1083, 613), ("快速移动", 1083, 657),
    )
    gate = city()
    pc_hud.enrich(gate)
    gate.hits.extend([hit("F", 631, 374), hit("开启历练", 732, 375)])
    stage_page = _stage_view(name, "四阶", "94/240+", unlocked_tier=4, pc=True)
    r, dev = _make_runner(
        [directory, directory, directory, travel, travel, gate, gate, gate, stage_page],
        is_pc=True,
    )
    r.task, r.round_number, r.repeat_stage = "battle", 2, True
    r.expected_name = r.battle_name = name
    if pipeline:
        session = PipelineSession(
            runner=r, request={"op": "run", "tasks": ["battle"]}, root=tmp_path
        )
        session.scratch["battle_nav.tier"] = 4
        ok, session = execute_graph(
            session, "Battle_Nav_Locate", {}, _battle_registry(),
            pipeline_dir=_isolated_pipeline_dir(tmp_path),
        )
        assert ok and not session.error, (session.error, dev.events[-4:])
        assert session.subgraph_result["status"] == "done"
    else:
        assert name in combat_nav.locate(r, tier=4)
    assert dev.taps == [("tap", 581, 305), ("tap", 1083, 657), ("interact",)]


def test_pc_repeat_requires_same_stage_and_clear_directory():
    directory = training(("凶手的执意", 565, 216), ("30", 514, 307), ("前往", 581, 305))
    r, dev = _make_runner([], is_pc=True)
    r.task, r.round_number, r.repeat_stage = "battle", 2, True
    r.expected_name = r.battle_name = "凶手的执意"
    assert not combat_nav.repeat_at_gate(r, directory)
    for view in (
        replace(directory, pc=False), replace(directory, transition=True), city(),
        replace(directory, hits=directory.hits + [hit("支付", 600, 120)]),
        replace(directory, hits=directory.hits[:4] + directory.hits[5:]),
        _stage_view("实战锻炼", pc=True),
    ):
        assert combat_nav.repeat_at_gate(r, view)
    r.expected_name = "英雄的道路"
    assert combat_nav.repeat_at_gate(r, directory)
    assert not dev.taps


def test_pc_plan_repeats_locally_before_switch_to_weekly(tmp_path, monkeypatch):
    """Run the real pipeline, local F return, offers, results, and ledger across three rounds."""
    def world(label=""):
        view = city()
        pc_hud.enrich(view)
        if label:
            view.hits.extend([hit("F", 631, 374), hit(label, 732, 375)])
        return view

    def normal_offer(have):
        view = offer(have)
        view.hits[2] = hit("消耗x30获取奖励", 534, 318)
        view.hits.append(hit("消耗x60获取2倍奖励", 547, 408))
        return view

    win = page(("历练成功", 639, 159), ("获得", 639, 189),
               ("退出历练", 469, 658), ("再来一次", 809, 657))
    normal, weekly = "实战锻炼", "永恒与瞬息"
    first, second, done = [_stage_view(normal, energy_text=f"{n}/240+", pc=True) for n in (160, 130, 100)]
    cases = training((weekly, 409, 214), ("60", 507, 213), ("前往", 448, 557))
    cases.hits[4] = hit("100/240+", 1079, 38)
    before = replace(stage(100, weekly=True), unlocked_tier=3)
    after = replace(stage(40, weekly=True, left=2), unlocked_tier=3)
    reward, gate, prompt = world("领取奖励"), world("开启历练"), arena(prompt=True)
    opened, lost, ready, latest = (offer(100) for _ in range(4))
    opened.hits[0] = hit("领取奖励pSUH", 421, 196)
    lost.hits.pop(4)
    del ready.hits[:2]
    latest.hits[4] = hit("领取奖励", 756, 507)
    frames = [
        first, first, first, reward, reward, *[normal_offer(160)] * 3, win, win,
        world(), world(), gate, gate, second, second,
        second, second, second, reward, reward, *[normal_offer(130)] * 3, win, win,
        done, done, done, done, cases, cases, cases,
        before, before, before, prompt, prompt, opened, ready, lost, ready, latest, win, win, after, after,
    ]
    r, dev = _make_runner(frames, is_pc=True)
    r.allow_weekly, r.farm_revision, r.farm_targets = True, str(uuid4()), [normal, normal, weekly]
    _write_plan(tmp_path, r.serial, r.farm_revision, [
        {"Name": normal, "Category": "日常筹备", "Limit": 2, "Marks": [], "Tier": 1},
        {"Name": weekly, "Category": "重案回顾", "Limit": 1, "Marks": [], "Tier": 3},
    ])
    rounds = []

    def fought(active, options):
        rounds.append((active.round_number, active.battle_name, options.reward))
        active.weekly_arena = active.battle_name == weekly
        active.battle_total = 1
        return {"普攻": 25}

    monkeypatch.setattr(combat, "fight", fought)
    monkeypatch.setattr(combat_nav, "training", lambda _: cases)
    monkeypatch.setattr(rewards, "selected", lambda *_, **kw: "single" if kw["pc"] else None)
    settings = Practice(mode="party", reward="single", tier=1, rounds=3, cap=120)
    session = PipelineSession(
        runner=r, request={"op": "run", "tasks": ["battle"], "battle": settings, "intent": "fight_single"},
        root=tmp_path, queue=["enter", "battle"], current_index=1, battle=settings, intent="fight_single",
    )
    ok, session = execute_graph(session, "Battle_Start", {}, _battle_registry(),
                                pipeline_dir=_isolated_pipeline_dir(tmp_path))
    assert ok and not session.error, (session.error, dev.events[-4:])
    assert rounds == [(1, normal, "single"), (2, normal, "single"), (3, weekly, "weekly")]
    assert r.battle_budget == 0 and session.task_results["battle"][0] == "done"
    assert "已完成 3 局 · 合计 120 精力" in session.task_results["battle"][1]
    assert dev.taps.count(("interact",)) == 4
    assert dev.taps.count(("tap", 753, 506)) == 2
    assert dev.taps.count(("tap", 756, 507)) == 1
    assert dev.taps.count(("tap", 469, 658)) == 3
    assert dev.taps.count(("tap", 1112, 657)) == 3
    assert dev.taps.count(("back",)) == 1 and ("tap", 448, 557) in dev.taps
    receipts = [fields["item"] for event, fields in dev.events
                if event == "action" and fields["item"]["state"] == "complete"]
    assert [row["after"]["have"] for row in receipts] == ["130/240", "100/240", "40/240"]
    assert all(row["matched"] and row["receipt"] for row in receipts)
