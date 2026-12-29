"""Continuous PC and Android OCR sequences, with no client or device access."""

from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from msa import combat, combat_nav, rewards, route, screens
from msa.flow import Manual
from msa.ledger import Ledger
from msa.pipeline import PipelineSession
from msa.pipeline.handlers_battle import _battle_done
from msa.practice import Practice
from msa.states import identify
from msa.viewport import ScreenDevice, check_combat_frame
from tests.combat_replay import (
    Replay,
    equipment_cards,
    hit,
    offer,
    panel,
    stage,
    travel_panel,
)
from tests.test_pc_adaptation import stage as pc_stage
from tests.test_pc_settlement import pc_offer

MENU = ("菜单", 1188, 47, "menu")
LIVE = combat.Hud(0, 120, (1020, 540), "4200/4400", 7)
END = combat.Hud(7, total=7)


@pytest.mark.parametrize("pc", [False, True])
def test_one_terminal_counter_is_not_victory_and_restored_attack_can_move(monkeypatch, pc):
    fresh = replace(LIVE, seconds=119, attack=(1022, 541))
    device = Replay(LIVE, END, LIVE, fresh, END, END)
    device.is_pc = pc
    device.combat_action = lambda move, ms: device.short_press(640, 360, ms)
    monkeypatch.setattr(combat, "scan", lambda _, frame, **kw: frame)
    runner = device.runner()
    counts = combat.fight(runner, Practice(mode="basic"))
    assert counts["普攻"] == len(device.actions) == 2
    assert device.actions[1][1:3] == ((640, 360) if pc else fresh.attack)
    assert runner.last_state.key == "battle_finished"


def test_full_screen_counter_is_subject_to_the_same_confirmation(monkeypatch):
    goal = panel(("退出", 91, 50, "battle_exit"), ("击败所有敌人：7/7", 174, 224))
    assert identify(goal).key == "battle_goal"
    device = Replay(LIVE, goal, LIVE, LIVE, END, goal)

    def scan(_, frame, **kw):
        if frame is goal:
            device.wait(.6)
            return None
        return frame

    monkeypatch.setattr(combat, "scan", scan)
    counts = combat.fight(device.runner(), Practice(mode="basic"))
    assert counts["普攻"] == len(device.actions) == 2


@pytest.mark.parametrize("pc", [False, True])
def test_stale_device_input_is_discarded_without_advancing_rotation(monkeypatch, pc):
    source = Replay(LIVE, LIVE, END, END)
    source.is_pc = pc

    class Delayed(ScreenDevice):
        def screenshot(self):
            return source.screenshot()

        delayed = True

        def short_press(self, *args):
            if self.delayed:
                self.delayed = False
                source.wait(.9)
            check_combat_frame()
            source.short_press(*args)

        def combat_action(self, move, duration):
            self.short_press(640, 360, duration)

    monkeypatch.setattr(combat, "scan", lambda _, frame, **kw: frame)
    runner = source.runner()
    runner.device = Delayed(source)
    counts = combat.fight(runner, Practice(mode="basic"))
    assert counts["普攻"] == len(source.actions) == 1
    check_combat_frame()


@pytest.mark.parametrize("after", [(177, 177), (173, 173), (177, 176)])
def test_pc_countdown_rechecks_an_impossible_drop_without_poisoning_the_clock(monkeypatch, after):
    # Knight trial at 21:9. 02:58.92 was read as 02:53.92 for a single frame.
    live = replace(LIVE, seconds=178)
    bad = replace(live, seconds=173)
    device = Replay(live, bad, *(replace(live, seconds=s) for s in after), END, END)
    device.is_pc = True
    samples, attacks = [], []

    def scan(_, frame, **kw):
        samples.append(frame)
        return frame

    device.combat_action = lambda *_: attacks.append(len(samples))
    monkeypatch.setattr(combat, "scan", scan)
    if after[0] == 173:
        with pytest.raises(Manual, match="倒计时变化异常"):
            combat.fight(device.runner(), Practice(mode="basic"))
        assert attacks == [1]
    else:
        combat.fight(device.runner(), Practice(mode="basic"))
        assert attacks == [1, 4]


@pytest.mark.parametrize("pause", [1, 26])
def test_pc_pause_discards_pre_pause_finish_and_reacquires_the_same_fight(monkeypatch, pause):
    from msa.ui_stability import reset_observations

    live = replace(LIVE, seconds=120 - pause)
    device = Replay(LIVE, END, END, live, live, END, END)
    device.is_pc = True
    samples, attacks = [], []

    def scan(_, frame, **kw):
        samples.append(frame)
        if len(samples) == 3:
            device.wait(pause)
            reset_observations()
        return frame

    device.combat_action = lambda *_: attacks.append(len(samples))
    monkeypatch.setattr(combat, "scan", scan)
    combat.fight(device.runner(), Practice(mode="basic"))
    assert attacks == [1, 5]
    assert len(samples) == 7


def test_android_gate_flicker_stops_movement_and_uses_latest_prompt():
    partial = panel(MENU, ("开启历练", 710, 379))
    ready = panel(MENU, ("开启历练", 756, 379))
    moved = panel(MENU, ("开启历练", 759, 378))
    device = Replay(partial, panel(MENU), panel(MENU), ready, panel(), ready, moved, stage())
    assert route.seek_gate(device.runner(), screens.DRILL, after_travel=True).scene == "battle_stage"
    assert device.actions == [("tap", 759, 378)]
    device = Replay(partial, panel(MENU, ("对话", 756, 379)), ready, ready)
    with pytest.raises(Manual):
        route.seek_gate(device.runner(), screens.DRILL, after_travel=True)
    assert not device.actions


def test_android_card_requires_new_pair_after_button_loss_and_animation():
    first = equipment_cards(0)
    missing = equipment_cards(0)
    missing.hits.pop(6)
    fresh = equipment_cards(0)
    fresh.hits[6] = hit("前往", 403, 612)
    target = travel_panel()
    target.hits[0] = hit("狼王的狩猎", 876, 42)
    device = Replay(missing, replace(first, transition=True), first, fresh, target)
    assert combat_nav.select_stage(device.runner(), first, "狼王的狩猎") is target
    assert device.actions == [("tap", 403, 612)]


@pytest.mark.parametrize("conflict", [hit("60", 472, 182), hit("逃犯的计谋", 350, 183)])
def test_replaced_price_or_title_cannot_be_repaired_by_later_matches(conflict):
    first = equipment_cards(0)
    changed = equipment_cards(0)
    changed.hits[5 if conflict.text == "60" else 4] = conflict
    device = Replay(changed, first, first)
    with pytest.raises(Manual):
        combat_nav.select_stage(device.runner(), first, "狼王的狩猎")
    assert not device.actions


def battle(book, *, have=120, claim=None, weekly=False, elapsed=0):
    row = {
        "kind": "battle", "id": "one", "progress": "1/1", "options": {},
        "task": screens.battle_task("三阶", "永恒与瞬息" if weekly else "实战锻炼"),
        "before": {"cost": 60 if weekly or claim == "double" else 30, "have": f"{have}/240"},
        "entered_at": (datetime.now() - timedelta(seconds=elapsed)).isoformat(),
    }
    if weekly:
        row["before"]["weekly"] = 3
    return book.save(row, "pending" if claim else "verified", "", claim=claim)


def prompt(pc, weekly=False, have=120):
    if pc:
        view = pc_offer(weekly=weekly)
        view.hits.append(hit(f"{have}/240+", 1193, 38))
        return view
    if weekly:
        return panel(
            ("本周可收取奖励次数：3/3", 550, 265), ("领取奖励", 295, 151),
            ("消耗精力：60", 466, 320), ("放弃奖励", 496, 544),
            ("领取奖励", 782, 544), (f"{have}/240+", 1151, 39),
        )
    view = offer()
    view.hits[-1] = hit(f"{have}/240+", 1151, 39)
    return view


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("weekly", [False, True])
@pytest.mark.parametrize("extra", [
    "消耗x10", "晶体", "额外支付", "花费20", "兑换60", "付费", "取消", "提示", "确定",
])
def test_extra_charge_invalidates_an_otherwise_valid_offer(monkeypatch, tmp_path, pc, weekly, extra):
    first = prompt(pc, weekly)
    assert (screens.weekly_offer if weekly else screens.reward_prompt)(first)
    changed = replace(first, hits=first.hits + [hit(extra, 630, 362)])
    device = Replay(first, changed, first, first)
    device.is_pc = pc
    runner = device.runner()
    book = Ledger("test", runner.emit, tmp_path)
    row = battle(book, weekly=weekly)
    runner.battle_name = "永恒与瞬息" if weekly else "实战锻炼"
    runner.battle_tier = "三阶"
    runner.allow_weekly, runner.weekly_offer_id, runner.weekly_left = True, row["id"], 3
    monkeypatch.setattr(rewards, "selected", lambda *a, **kw: "single")
    with pytest.raises(Manual):
        rewards.submit(runner, book, row, Practice(mode="party", reward="weekly" if weekly else "single"))
    assert not device.actions and book.latest("battle") == row


def test_zero_weekly_quota_cannot_be_hidden_by_an_older_count(tmp_path):
    first = prompt(False, weekly=True)
    changed = replace(first, hits=first.hits + [hit("本周可收取奖励次数：0/3", 620, 365)])
    device = Replay(first, changed, first, first)
    runner = device.runner()
    runner.allow_weekly = True
    book = Ledger("test", runner.emit, tmp_path)
    row = battle(book, weekly=True)
    with pytest.raises(Manual):
        rewards.submit(runner, book, row, Practice(mode="party", reward="weekly"))
    assert not device.actions and book.latest("battle") == row


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("weekly", [False, True])
@pytest.mark.parametrize("have,elapsed,ok", [(90, 1, False), (122, 1, False), (122, 361, True)])
def test_offer_must_match_entry_plus_possible_regeneration(
    monkeypatch, tmp_path, pc, weekly, have, elapsed, ok,
):
    page = prompt(pc, weekly, have)
    device = Replay(page, page)
    device.is_pc = pc
    runner = device.runner()
    book = Ledger("test", runner.emit, tmp_path)
    row = battle(book, weekly=weekly, elapsed=elapsed)
    runner.battle_name = "永恒与瞬息" if weekly else "实战锻炼"
    runner.battle_tier = "三阶"
    runner.allow_weekly, runner.weekly_offer_id, runner.weekly_left = True, row["id"], 3
    settings = Practice(mode="party", reward="weekly" if weekly else "single")
    monkeypatch.setattr(rewards, "selected", lambda *a, **kw: "single")
    if not ok:
        with pytest.raises(Manual, match="进本至领奖"):
            rewards.submit(runner, book, row, settings)
        assert not device.actions and book.latest("battle") == row
        return
    pending = rewards.submit(runner, book, row, settings)
    assert pending["entry"] == "120/240" and pending["before"]["have"] == "122/240"
    assert device.actions == [("tap", 753, 507) if pc else ("tap", 782, 544)]


def victory(pc, badges=0, dx=0):
    xs = (417, 514, 612, 711, 809) if pc else (360, 483, 606, 728)
    view = panel(
        ("历练成功", 639, 159 if pc else 190), ("获得", 639, 189 if pc else 226),
        ("退出历练", (469 if pc else 427) + dx, 658 if pc else 663),
        ("再来一次", 809 if pc else 851, 657 if pc else 663),
        *(("双倍", x + dx, 300 if pc else 289) for x in xs[:badges]),
    )
    view.pc = pc
    return view


@pytest.mark.parametrize("pc", [False, True])
def test_result_ignores_stray_badge_and_waits_for_drops_before_one_exit(tmp_path, pc):
    stray = victory(pc)
    stray.hits.append(hit("双倍", 100, 95))
    device = Replay(*[stray] * 52)
    device.is_pc = pc
    runner = device.runner()
    book = Ledger("test", runner.emit, tmp_path)
    row = battle(book, claim="double")
    with pytest.raises(Manual):
        rewards.finish(runner, book, row)
    assert not device.actions and book.latest("battle") == row
    device.frames = iter([victory(pc), victory(pc, 4), victory(pc, 5, dx=3)])
    assert rewards.finish(runner, book, row)["receipt"]
    assert device.actions == [("tap", 472, 658) if pc else ("tap", 430, 663)]


def test_android_exit_hands_off_only_after_fresh_difficulty_close(tmp_path):
    win = victory(False)
    difficulty = stage()
    difficulty.hits.append(hit("关闭", 1185, 42, "close"))
    latest = stage()
    latest.hits.append(hit("关闭", 1188, 43, "close"))
    device = Replay(win, panel(), difficulty, difficulty, stage(), difficulty, latest, panel(MENU))
    runner = device.runner()
    runner.battle_name, runner.battle_tier = screens.DRILL, "一阶"
    runner.report(identify(win))
    session = PipelineSession(runner=runner, request={"op": "run"}, root=tmp_path)
    session.queue, session.current_index = ["enter", "battle", "mail"], 1
    session.scratch.update({"battle.round_outcome": {"status": "ok"}, "battle.result": ("done", "ok")})
    assert _battle_done(session, None, None, {})
    assert device.actions == [("tap", 1188, 43)] and runner.last_state.key == "home"


def test_pc_result_fade_does_not_repeat_exit_or_interrupt_reconciliation(tmp_path):
    device = Replay(victory(True), panel(), pc_stage(60), pc_stage(60))
    device.is_pc = True
    runner = device.runner()
    book = Ledger("test", runner.emit, tmp_path)
    row = book.save(battle(book, claim="double"), "verified", "", receipt=True)
    assert combat.return_to_balance(runner, book, row) == "60/240"
    assert book.latest("battle")["state"] == "complete" and not device.actions
