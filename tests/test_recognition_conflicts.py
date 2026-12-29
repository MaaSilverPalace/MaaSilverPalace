"""Replay a partial modal on top of an otherwise valid spending screen."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from msa import coffee, combat, combat_nav, gifting, jobs, route, screens
from msa.flow import Manual
from msa.ledger import Ledger
from msa.practice import Practice
from tests.coffee_replay import peak_result
from tests.combat_replay import Replay as BattleReplay
from tests.combat_replay import equipment_cards, offer, panel, stage, travel_panel
from tests.gift_replay import GUEST, bag, client, profile, visit
from tests.msa_replay import Replay, hit
from tests.test_pc_adaptation import replay
from tests.test_pc_adaptation import stage as pc_stage
from tests.test_pc_cafe import pc_result
from tests.test_pc_gate_arrival import gate as pc_gate
from tests.test_pc_layout import page
from tests.test_pc_visitors import WHO, _profile_frame, inventory


class _TapSent(Exception):
    """Stop at the device boundary, before any post-submit navigation."""


def _screen(pc, kind):
    if kind == "gift":
        return inventory(selected=True) if pc else bag(GUEST, selected=True)
    return pc_result(8, "4/4", have=28) if pc else peak_result("4/4", 8, 28)


def _attempt(tmp_path, pc, kind, first, second):
    # One-click gifting first locates the open bag, then starts its stable pair.
    # A later clean pair can recover from OCR gaps, never from a conflicting cost.
    frames = ([first] if kind == "gift" else []) + [first, second, first, first]
    runner = replay(*frames)[0] if pc else client(Replay(*frames))
    runner.task = "activity"
    runner.device.tap = Mock(side_effect=_TapSent)
    book = Ledger(runner.serial, runner.emit, tmp_path)
    if kind == "gift":
        options = {"recipient": WHO if pc else GUEST, "reserve": 1}

        def submit():
            gifting.run(runner, book, jobs.GIFT_TASK, "run", options, None)
    else:
        options = {"stage": "peak", "claimReward": True, "autoPeak": True, "reserve": 20}
        before = {"item": "峰值营业", "cost": 2, "have": 28}
        plan = book.preview(kind, coffee.REPLAY, before, "preview", options, replay=True)
        row = book.save(plan, "pending", "score", score=2000)

        def submit():
            coffee.claim_reward(runner, book, row)

    return runner, submit


@pytest.mark.parametrize("pc", [False, True], ids=["android", "pc"])
@pytest.mark.parametrize("kind", ["gift", "coffee"])
@pytest.mark.parametrize("label", ["花费60晶体", "消耗：60", "付费", "充值", "确定", "提示", "取消", "支付"])
def test_spending_conflict_stops_even_if_clean_pair_follows(tmp_path, pc, kind, label):
    first = _screen(pc, kind)
    conflict = replace(first, hits=[*first.hits, hit(label, 640, 390)])
    runner, submit = _attempt(tmp_path, pc, kind, first, conflict)
    with pytest.raises(Manual):
        submit()
    runner.device.tap.assert_not_called()
    assert not runner.claim_started


@pytest.mark.parametrize("pc", [False, True], ids=["android", "pc"])
@pytest.mark.parametrize("kind", ["gift", "coffee"])
def test_normal_spending_uses_latest_position_and_allows_own_price(tmp_path, pc, kind):
    first = _screen(pc, kind)
    button = next(h for h in first.hits if h.text == ("赠送" if kind == "gift" else "领取奖励"))
    moved = replace(button, box=(button.box[0] + 3, *button.box[1:]))
    second = replace(first, hits=[moved if h is button else h for h in first.hits])
    runner, submit = _attempt(tmp_path, pc, kind, first, second)
    with pytest.raises(_TapSent):
        submit()
    runner.device.tap.assert_called_once_with(*moved.point)
    assert runner.claim_started


@pytest.mark.parametrize("pc", [False, True], ids=["android", "pc"])
@pytest.mark.parametrize("change", ["quota", "daily", "slot", "quality", "recipient", "label_only", "drift"])
def test_single_gift_carries_bag_terms_through_selection(tmp_path, pc, change):
    start = inventory() if pc else bag(GUEST)
    good = _screen(pc, "gift")
    chosen = replace(good, hits=list(good.hits))
    if change == "quality":
        if not pc:
            for frame in (start, good):
                choice = next(h for h in frame.hits if h.icon == "gift_choice")
                frame.hits.append(replace(choice, icon="gift_purple"))
        chosen.hits = [replace(h, icon="gift_gold") if h.icon == "gift_purple" else h
                       for h in good.hits if h.icon != "gift_choice"]
    elif change in {"recipient", "label_only"}:
        if change == "label_only":
            chosen.hits = [h for h in chosen.hits if h.text not in {WHO, GUEST}
                           and not h.text.endswith("今日可接受") and h.icon != "gift_limit"]
        chosen.hits.append(hit("尔阁今日可接受", 1120, 455 if pc else 440))
    elif change in {"slot", "drift"}:
        dx = 3 if change == "drift" else (64 if pc else 79)
        chosen.hits = [
            replace(h, box=(h.box[0] + dx, *h.box[1:]))
            if h.icon in {"gift_mark", "gift_choice", "gift_amount", "gift_purple"} else h
            for h in chosen.hits
        ]
    else:
        for i, h in enumerate(chosen.hits):
            if change == "daily" and "今日可赠送" in h.text:
                chosen.hits[i] = replace(h, text="今日可赠送：7")
            if change == "quota" and h.icon == "gift_limit":
                chosen.hits[i] = replace(h, text="1")
    # A readable conflict on the first selected frame must survive later clean frames.
    frames = [start] * 3 + [chosen, good, good]
    runner = replay(*frames)[0] if pc else client(Replay(*frames))
    runner.device.tap = Mock()
    book = Ledger(runner.serial, runner.emit, tmp_path)
    opts = {"recipient": WHO if pc else GUEST, "reserve": 1}
    if change == "quality":
        opts["rarity"] = "purple"
    if change == "drift":
        gifting.run(runner, book, jobs.GIFT_TASK, "preview", opts, None)
        assert book.latest("gift")["before"]["slot"] == (86 if pc else 123)
    else:
        with pytest.raises(Manual):
            gifting.run(runner, book, jobs.GIFT_TASK, "preview", opts, None)
        assert not book.latest("gift")
    runner.device.tap.assert_called_once_with(86 if pc else 123, 583)
    assert not runner.claim_started


def _visit_frame(pc):
    if pc:
        return page(
            ("提示", 640, 276), ("取消", 525, 426), ("确认", 754, 426),
            (f"是否返回事务所，向{WHO}赠送礼物？", 640, 350),
        )
    frame = visit(GUEST)
    frame.hits.append(hit("提示", 640, 256))
    return frame


@pytest.mark.parametrize("pc", [False, True], ids=["android", "pc"])
@pytest.mark.parametrize("step", ["profile", "visit"])
@pytest.mark.parametrize("label", ["花费60晶体", "是否花费60晶体", "付费", "确定", "提示", "确认", "支付", "消耗：60"])
def test_gift_navigation_stops_for_extra_dialog_even_if_clean_frames_follow(pc, step, label):
    if step == "visit":
        first = _visit_frame(pc)
    else:
        first = _profile_frame() if pc else profile(GUEST)
    covered = replace(first, hits=[*first.hits, hit(label, 640, 390)])
    frames = [first, first, covered, first, first]
    runner = replay(*frames)[0] if pc else client(Replay(*frames))
    runner.device.tap = Mock(side_effect=_TapSent)
    with pytest.raises(Manual):
        gifting._open_bag(runner, WHO if pc else GUEST)
    runner.device.tap.assert_not_called()


@pytest.mark.parametrize("pc", [False, True], ids=["android", "pc"])
@pytest.mark.parametrize("fade", [False, True], ids=["missing-button", "fade"])
def test_visit_native_title_and_confirm_can_recover_after_gap(pc, fade):
    first = _visit_frame(pc)
    button = next(h for h in first.hits if h.text == "确认")
    gap = replace(first, dark=True) if fade else replace(first, hits=[h for h in first.hits if h is not button])
    moved = replace(button, box=(button.box[0] + 3, *button.box[1:]))
    latest = replace(first, hits=[moved if h is button else h for h in first.hits])
    frames = [first, first, gap, first, latest]
    runner = replay(*frames)[0] if pc else client(Replay(*frames))
    runner.device.tap = Mock(side_effect=_TapSent)
    with pytest.raises(_TapSent):
        gifting._open_bag(runner, WHO if pc else GUEST)
    runner.device.tap.assert_called_once_with(*moved.point)


@pytest.mark.parametrize("pc", [False, True], ids=["android", "pc"])
@pytest.mark.parametrize("label", ["", "花费60晶体", "付费", "充值", "提示", "确定", "消耗：60", "消耗×60", "消耗：30"])
def test_stage_only_accepts_its_own_energy_price(tmp_path, monkeypatch, pc, label):
    first = pc_stage(119) if pc else stage()
    first.unlocked_tier = 3 if pc else 2
    button = next(h for h in first.hits if h.text == "进入历练")
    moved = replace(button, box=(button.box[0] + 3, *button.box[1:]))
    last = replace(first, hits=[moved if h is button else h for h in first.hits])
    if label:
        last.hits.append(hit(label, 640, 390))
    # The first read locates the difficulty page. Submit only on the next pair.
    frames = [first, first, last, first, first]
    if pc:
        runner = replay(*frames)[0]
        runner.vision.templates = {"battle_prize"}
    else:
        runner = BattleReplay(*frames).runner()
    runner.battle_budget = 30
    runner.device.tap = Mock()
    monkeypatch.setattr(combat, "finish_round", lambda *_: ("ready", ""))
    plan = Practice(mode="skills", tier=3 if pc else 1, reward="single", cap=30)
    if label:
        with pytest.raises(Manual):
            combat.once(runner, plan, tmp_path)
        runner.device.tap.assert_not_called()
    else:
        assert combat.once(runner, plan, tmp_path) == ("ready", "")
        runner.device.tap.assert_called_once_with(*moved.point)


def test_training_card_cannot_be_selected_behind_partial_dialog():
    first = equipment_cards(0)
    covered = replace(first, hits=[*first.hits, hit("花费60晶体", 640, 390)])
    destination = travel_panel()
    device = BattleReplay(covered, destination)
    with pytest.raises(Manual):
        combat_nav.select_stage(device.runner(), first, "狼王的狩猎")
    assert not device.actions


@pytest.mark.parametrize("pc", [False, True], ids=["android", "pc"])
@pytest.mark.parametrize("label", ["消耗精力：60", "消耗精力：30"])
def test_map_travel_cannot_click_through_second_energy_label(pc, label):
    first = page(
        ("燃烧实验", 984, 42), ("可获得奖励", 964, 513),
        ("消耗精力：30", 1083, 613), ("快速移动", 1083, 657),
    ) if pc else travel_panel()
    assert screens.map_action(first, "燃烧实验")
    covered = replace(first, hits=[*first.hits, hit(label, 640, 390)])
    runner = replay(covered)[0] if pc else BattleReplay(covered).runner()
    runner.device.tap = Mock(side_effect=_TapSent)
    with pytest.raises(Manual):
        combat_nav.travel_to(runner, first, "燃烧实验")
    runner.device.tap.assert_not_called()


@pytest.mark.parametrize("repeat", [True, False], ids=["repeat", "after-travel"])
def test_pc_gate_does_not_send_f_through_a_partial_dialog(repeat):
    first = pc_gate()
    assert combat_nav.open_gate(first)
    covered = replace(first, hits=[*first.hits, hit("付费", 640, 390)])
    destination = pc_stage(119)
    destination.unlocked_tier = 3
    frames = ([] if repeat else [first]) + [covered, first, first, destination]
    runner, taps = replay(*frames)
    runner.battle_name = screens.DRILL
    with pytest.raises(Manual):
        if repeat:
            combat_nav.pc_reopen_in_place(runner, first, screens.DRILL)
        else:
            route.seek_gate(runner, screens.DRILL, after_travel=True)
    assert not taps


def test_android_gate_does_not_move_or_tap_through_a_partial_dialog():
    ready = panel(("菜单", 1188, 47, "menu"), ("开启历练", 756, 379))
    covered = replace(ready, hits=[*ready.hits, hit("花费60晶体", 640, 390)])
    device = BattleReplay(covered, ready, ready, stage())
    with pytest.raises(Manual):
        route.seek_gate(device.runner(), screens.DRILL, after_travel=True)
    assert not device.actions


@pytest.mark.parametrize("extra", ["", "确定", "提示", "消耗：60", "花费60晶体"])
def test_weekly_exit_allows_only_its_native_hint_and_retry_cost(extra):
    first = page(
        ("战斗失败", 639, 159), ("提示", 640, 209),
        ("角色阅历", 450, 493), ("动机", 576, 493), ("演绎", 704, 493), ("手法", 830, 493),
        ("重试", 809, 657), ("消耗：60", 809, 621), ("退出历练", 469, 658), ("100/240", 1119, 40),
    )
    other = replace(first, hits=[*first.hits, hit(extra, 640, 390)]) if extra else first
    runner, taps = replay(other)
    if extra:
        with pytest.raises(Manual):
            combat_nav.stable_tap(runner, first, screens.weekly_exit, "退出重案回顾")
        assert not taps
    else:
        combat_nav.stable_tap(runner, first, screens.weekly_exit, "退出重案回顾")
        assert taps == [(469, 658)]


def test_partial_charge_during_field_reward_cannot_authorize_second_tap():
    arrived = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    covered = replace(arrived, hits=[*arrived.hits, hit("花费60晶体", 640, 390)])
    device = BattleReplay(arrived, arrived, covered, *([arrived] * 5), offer())
    combat_nav.follow(device.runner())
    assert device.actions == [("tap", 757, 379)]
