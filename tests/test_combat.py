"""Offline contract tests. No live game or calibrated account assets required."""

from dataclasses import asdict, replace
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from msa import combat, combat_nav, estate, rewards, screens
from msa.combat_hud import CINDER, CYNTHIA, DETECTIVE, Controls
from msa.dungeons import GROUP_BY_NAME, GROUPS, energy_cost
from msa.flow import Manual, Runner, TaskOptions, plan
from msa.ledger import Ledger, exclusive
from msa.party import Party, reserves
from msa.practice import Practice
from msa.states import identify
from msa.viewport import Viewport
from msa.vision import Hit, View, split_training_buttons, verify_stage_energy


def hit(text, x, y, icon=""):
    return Hit(text, (x - 6, y - 6, 12, 12), 1, icon)


def panel(*rows):
    return View((1280, 720), [hit(*row) for row in rows])


def offer():
    return panel(
        ("领取奖励", 295, 151),
        ("可消耗精力领取对应奖励，请确认是否领取", 479, 220),
        ("消耗x30获取奖励", 506, 308),
        ("消耗x60获取2倍奖励", 520, 419),
        ("放弃奖励", 496, 544),
        ("领取奖励", 782, 544),
        ("121/240+", 1151, 39),
    )


def stage():
    return panel(
        ("实战锻炼", 163, 44),
        ("敌方情报", 896, 284),
        ("阅历5", 923, 351),
        ("实战锻炼·一阶", 928, 91),
        ("进入历练", 1038, 663),
        ("消耗：30", 1039, 617),
        ("119/240+", 1055, 40),
    )


def test_stage_energy_needs_matching_crops_and_unambiguous_entrance():
    page = stage()
    image = Image.new("RGB", screens.BASE)
    draw = ImageDraw.Draw(image)
    draw.line((1090, 41, 1104, 41), fill=(209, 199, 159), width=2)
    draw.line((1097, 34, 1097, 48), fill=(209, 199, 159), width=2)
    page.hits[-1] = replace(page.hits[-1], text="86/240+", score=0.885)
    assert not screens.energy(page)
    cases = ("conflict", "empty", "duplicate", "confirm", "price", "moved", "ok")
    for condition in cases:
        view = replace(page, hits=list(page.hits))
        second = {"conflict": "36/240", "empty": ""}.get(condition, "86/240")
        reads = iter(["86/240", second])
        if condition == "duplicate":
            view.hits.append(replace(hit("36/240", 1151, 40), score=0.82))
        elif condition == "confirm":
            view.hits.append(hit("确认", 640, 500))
        elif condition == "price":
            view.hits.pop(-2)
        elif condition == "moved":
            view.hits[-1] = replace(hit("86/240+", 1151, 40), score=0.885)
        verify_stage_energy(view, lambda box, reads=reads: next(reads), image)
        assert screens.energy(view) == ("86/240" if condition == "ok" else "")
        assert screens.refill_icon(view) == ((1097, 41) if condition == "ok" else None)


def board(ready=True):
    return panel(
        ("城市地产", 161, 43),
        ("计划阶段", 639, 115),
        ("里程碑", 122, 213),
        ("购买流动沙龙", 200, 249),
        ("可获得奖励", 122, 300),
        ("当前可领取", 324, 85) if ready else ("04：58后可领取收益", 292, 84),
        ("28,879" if ready else "61,332", 897, 40),
        ("114,734" if ready else "115,816", 1026, 40),
    )


class Replay:
    def __init__(self, *frames):
        self.frames = iter(frames)
        self.t = 0
        self.actions = []
        self.templates = {
            "battle_exit": True,
            "battle_attack": True,
            "battle_prize": True,
        }

    def wait(self, seconds=0):
        self.t += seconds + 0.01

    def foreground(self):
        return True

    def screenshot(self):
        return next(self.frames)

    def read(self, view):
        return view

    def tap(self, *args):
        self.actions.append(("tap", *args))

    def gesture(self, *args):
        self.actions.append(("gesture", *args))

    def short_press(self, *args):
        self.actions.append(("press", *args))

    def runner(self, claim=True):
        return Runner(
            self,
            self,
            lambda *a, **k: None,
            self.wait,
            lambda: self.t,
            serial="test",
            options=TaskOptions(claim_estate=claim),
        )


@pytest.mark.parametrize(
    "key,value",
    [
        ("mode", "auto"),
        ("seconds", True),
        ("seconds", 180),
        ("burst_ms", 0),
        ("reserve", -1),
        ("reserve", True),
        ("rounds", True),
        ("rounds", 0),
        ("rounds", 9),
        ("rounds", 1.5),
        ("reward", "stop"),
        ("reward", "triple"),
        ("auto_refill", True),
    ],
)
def test_bad_settings(key, value):
    with pytest.raises(ValueError):
        Practice.parse({**asdict(Practice()), key: value})


def test_scope_and_legacy_settings():
    assert (
        Practice.parse({"presses": 8, "hold_ms": 65, "interval_ms": 500}) == Practice()
    )
    with pytest.raises(ValueError):
        plan(["practice"])
    assert plan(["battle", "estate", "sign"]) == ["enter", "battle", "estate", "sign"]
    with pytest.raises(TypeError):
        TaskOptions.parse({"claim_estate": 1})
    assert not TaskOptions.parse({}).claim_estate
    replay = Replay()
    for intent in ["lesson", "fight", "fight_single"]:
        with pytest.raises(Manual):
            combat.operate(
                replay.runner(), Practice(mode="basic", reward="double"), intent
            )
    assert not replay.actions


def test_entrance_and_reserve(tmp_path):
    v = stage()
    v.unlocked_tier = 1
    assert identify(v).key == "battle_stage"
    assert screens.entrance(v).point == (1038, 663)
    replay = Replay(v, v, v)
    with pytest.raises(Manual, match="预留"):
        combat.once(
            replay.runner(),
            Practice(mode="skills", reward="double", reserve=60),
            tmp_path,
        )
    assert not replay.actions
    for i, new in [
        (2, "阅历29"),
        (3, "实战锻炼·二阶"),
        (4, "快速挑战"),
        (5, "消耗：60"),
    ]:
        bad = stage()
        bad.hits[i] = replace(bad.hits[i], text=new)
        assert not screens.entrance(bad)
    v.hits.append(hit("取消", 500, 540))
    assert not screens.entrance(v)


def test_world_vs_confirmation():
    fr = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    assert identify(fr).key == "battle_arrived"
    assert screens.reward_button(fr)
    p = offer()
    assert identify(p).key == "battle_claim" and not screens.reward_button(p)
    for i in range(6):
        bad = offer()
        del bad.hits[i]
        assert not screens.reward_prompt(bad)
    p.hits.append(hit("确认购买", 540, 400))
    assert not screens.reward_prompt(p)


@pytest.mark.parametrize("extra", ["确认", "取消", "开启历练", "领取奖励", "消耗精力"])
def test_reward_beam_needs_a_unique_non_spending_prompt(extra):
    v = panel(("领取奖励", 758, 378))
    assert screens.world_reward_label(v) and not screens.reward_button(v)
    v.hits.append(hit(extra, 500, 540))
    assert not screens.world_reward_label(v)


def test_plus_arc_needs_independent_numeric_crop():
    v = offer()
    v.hits[-1] = hit("87/240(", 1143, 40)
    assert not screens.energy(v)
    assert screens.reward_energy_hint(v) == v.hits[-1]
    v.hits.append(hit("87/240(", 1100, 40))
    assert not screens.reward_energy_hint(v)
    v.hits.pop()
    del v.hits[0]
    assert not screens.reward_energy_hint(v)


def test_radio_buttons():
    image = Image.new("RGB", (1280, 720))
    assert rewards.selected(image) is None
    draw = ImageDraw.Draw(image)
    for y in [308, 420]:
        draw.ellipse((925, y - 10, 945, y + 10), fill=(230, 200, 125))
        assert rewards.selected(image) == ("single" if y == 308 else None)
    draw.rectangle((920, 293, 950, 323), fill="black")
    assert rewards.selected(image) == "double"


def test_unchanged_proposal_or_stop(monkeypatch):
    a = rewards.Offer("single", "121/240", (782, 544))
    for second in [
        replace(a, energy="120/240"),
        replace(a, point=(500, 544)),
        replace(a, choice="double"),
    ]:
        samples = iter((a, second))
        monkeypatch.setattr(
            rewards, "inspect", lambda _, samples=samples: next(samples)
        )
        with pytest.raises(Manual):
            rewards.stable(Replay().runner(), Practice())


def test_double_switch_never_falls_back(monkeypatch):
    a = rewards.Offer("single", "121/240", (782, 544))
    monkeypatch.setattr(rewards, "inspect", lambda _: a)
    replay = Replay()
    with pytest.raises(Manual, match="预留"):
        rewards.select(replay.runner(), Practice(reward="double", reserve=90))
    assert not replay.actions
    with pytest.raises(Manual, match="切换"):
        rewards.select(replay.runner(), Practice(reward="double"))
    assert replay.actions == [("tap", 934, 420)]


def test_natural_regeneration_needs_a_second_matching_offer(monkeypatch):
    single = rewards.Offer("single", "121/240", (782, 544))
    gained = replace(single, energy="122/240")
    for third in (
        gained,
        replace(gained, energy="123/240"),
        replace(gained, choice="double"),
    ):
        replay = Replay()
        samples = iter([single, gained, third])
        monkeypatch.setattr(
            rewards, "inspect", lambda _, samples=samples: next(samples)
        )
        if third == gained:
            assert rewards.stable(replay.runner(), Practice()) == gained
        else:
            with pytest.raises(Manual):
                rewards.stable(replay.runner(), Practice())
        assert not replay.actions


@pytest.mark.parametrize("second", ["fresh", "slow", "guard"])
def test_late_claim_frame_is_discarded_before_input(monkeypatch, second):
    frames = [offer(), offer(), offer()]
    if second == "guard":
        frames[1].hits.append(hit("是否补充精力", 550, 420))
    replay = Replay(*frames)
    delays = iter([3.21, 0.6 if second == "fresh" else 3.35, 3.15])

    def read(img):
        replay.wait(next(delays))
        return img

    replay.read = read
    monkeypatch.setattr(rewards, "selected", lambda _: "single")
    if second == "fresh":
        assert rewards.inspect(replay.runner()).energy == "121/240"
    else:
        with pytest.raises(Manual):
            rewards.inspect(replay.runner())
    assert not replay.actions


def test_post_battle_directory_waits_for_actual_debit(tmp_path):
    book = Ledger("test", lambda *a, **k: None, tmp_path)
    draft = book.preview(
        "battle", screens.BATTLE, {"have": "119/240", "cost": 30}, "", {}, replay=True
    )
    receipt = book.save(draft, "verified", "", receipt=True, claim="single")
    after = stage()
    after.hits[-1] = hit("90/240+", 1055, 40)
    replay = Replay(stage(), stage(), stage(), after, after)
    assert combat.reconcile(replay.runner(), book, receipt) == "90/240"
    assert not replay.actions and book.latest("battle")["matched"]


def test_stage_regeneration_keeps_original_single_budget(monkeypatch, tmp_path):
    first = stage()
    first.unlocked_tier = 2
    second = stage()
    second.unlocked_tier = 2
    second.hits[-1] = hit("120/240+", 1055, 40)
    rp = Replay(first, first, second, second)
    r = rp.runner()
    r.battle_budget = 30

    def record(_, book, row, settings):
        assert settings.reward == "single" and row["before"]["cost"] == 30
        assert row["before"]["have"] == "120/240"
        return "ready", ""

    monkeypatch.setattr(combat, "finish_round", record)
    assert combat.once(
        r, Practice(mode="skills", tier=1, reward="single", cap=30), tmp_path
    ) == ("ready", "")
    assert rp.actions == [("tap", 1038, 663)]


def test_claim_only_once_even_on_interruption(tmp_path, monkeypatch):
    book = Ledger("test", lambda *a, **k: None, tmp_path)
    settings = Practice(mode="skills", reward="double")
    row = book.preview(
        "battle", screens.BATTLE, {"have": "120/240"}, "", asdict(settings), replay=True
    )
    row = book.save(row, "verified", "10/10", progress="10/10")
    replay = Replay()
    monkeypatch.setattr(
        rewards, "inspect", lambda _: rewards.Offer("double", "121/240", (782, 544))
    )

    def interrupted(*point):
        assert book.latest("battle")["state"] == "pending"
        raise RuntimeError("cable")

    replay.tap = interrupted
    with exclusive(tmp_path):
        with pytest.raises(RuntimeError, match="cable"):
            rewards.submit(replay.runner(), book, row, settings)
        with pytest.raises(Manual):
            rewards.submit(replay.runner(), book, row, settings)
    with pytest.raises(Manual, match="未重复执行"):
        combat.once(replay.runner(), settings, tmp_path)
    assert not replay.actions


def test_drops_are_two_independent_rows(monkeypatch):
    view = panel(
        ("历练成功", 639, 190),
        ("获得", 639, 226),
        ("再来一次", 851, 663),
        ("退出历练", 427, 663),
        *(("双倍", x, 289) for x in (360, 483, 606, 728)),
    )
    assert identify(view).key == "battle_success"
    counts = iter(["1600", "4", "6", "150", "1600", "4", "7", "150"])
    monkeypatch.setattr(combat, "line", lambda *args: next(counts))
    assert rewards.quantities(None, None, view) == {
        "盎司": 3200,
        "《万物研究》进阶篇": 8,
        "《万物研究》入门篇": 13,
        "声望": 300,
    }
    view.hits.pop()
    assert not rewards.quantities(None, None, view)


def test_flame_two_single_loot_does_not_leak_to_other_tiers(monkeypatch):
    v = panel(
        ("历练成功", 639, 190),
        ("获得", 639, 226),
        ("再来一次", 851, 663),
        ("退出历练", 427, 663),
        ("150", 756, 466),
        ("2300", 632, 466),
        ("消耗：30", 851, 619),
    )
    monkeypatch.setattr(combat, "line", lambda *args: "2")
    task = screens.battle_task("二阶", "燃烧实验")
    assert rewards.single_loot(None, None, v, task) == {
        "潜质突破材料 · 燃烧": 2,
        "盎司": 2300,
        "声望": 150,
    }
    for other in [
        screens.battle_task("一阶", "燃烧实验"),
        screens.battle_task("二阶", "凝结实验"),
    ]:
        assert not rewards.single_loot(None, None, v, other)
    v.hits.append(hit("双倍", 510, 290))
    assert not rewards.single_loot(None, None, v, task)


def test_blue_tip_two_steps_require_the_exact_description_and_active_button():
    first = panel(
        ("蓝光攻击", 401, 106),
        ("敌人预备攻击时出现蓝光，意味着本次攻击可被打断", 637, 505),
    )
    assert not screens.combat_tip(first)
    first.hits.append(hit("下一页", 1034, 305, "blue_next"))
    assert identify(first).key == "battle_tip"
    assert screens.combat_tip(first).point == (1034, 305)
    end = panel(
        ("蓝光攻击", 402, 107),
        ("发动更加强力的攻击，以打断敌人的攻击", 635, 505),
        ("确定", 639, 661),
    )
    assert identify(end).key == "battle_tip" and screens.tip_step(
        end
    ) != screens.tip_step(first)
    assert screens.combat_tip(end).point == (639, 661)
    end.hits.append(hit("确认购买", 680, 388))
    assert not screens.combat_tip(end)
    first.hits.pop(1)
    assert not screens.combat_tip(first)


@pytest.mark.parametrize("confirmed", [False, True])
def test_multi_kill_jump_pauses_input_until_confirmed(monkeypatch, confirmed):
    monkeypatch.setattr(combat, "scan", lambda _, f, **kw: f)
    replay = Replay(
        combat.Hud(0, 120, (1020, 540), total=7),
        combat.Hud(6, 119, (1040, 570), total=7),
        combat.Hud(6 if confirmed else 0, 119, (1020, 540), total=7),
        combat.Hud(7, total=7), combat.Hud(7, total=7),
    )
    runner = replay.runner()
    messages = []
    runner.log = messages.append
    counts = combat.fight(runner, Practice(mode="basic"))
    assert counts["普攻"] == 2
    assert replay.actions == [("press", 1020, 540, 65)] * 2
    assert any("已击败 6/7" in msg for msg in messages) == confirmed


def test_interrupted_jump_needs_two_fresh_frames(monkeypatch):
    monkeypatch.setattr(combat, "scan", lambda _, f, **kw: f)
    start = combat.Hud(0, 120, (1020, 540), total=7)
    jump = replace(start, kills=6, seconds=119, attack=(1040, 570))
    confirmed = replace(jump, attack=start.attack)
    replay = Replay(start, jump, None, jump, confirmed, combat.Hud(7, total=7), combat.Hud(7, total=7))
    combat.fight(replay.runner(), Practice(mode="basic", interval_ms=300))
    assert replay.actions == [("press", 1020, 540, 65)] * 2


def test_disappearing_attack_only_extends_wait_for_same_battle(monkeypatch):
    view = panel(
        ("场内 · 退出标志", 91, 50, "battle_exit"),
        ("击败所有敌人：6/7", 174, 224),
    )
    values = {582: "02:05.17", 600: "333/1558"}
    monkeypatch.setattr(combat, "line", lambda v, im, box: values.get(box[0], ""))
    check = combat.same_encounter
    assert check(None, None, view, 6, 7, 130, 5)
    assert not check(None, None, view, 2, 7, 130, 5)
    assert not check(None, None, view, 6, 9, 130, 5)
    assert not check(None, None, view, 6, 7, 100, 5)
    assert not check(None, None, view, 6, 7, 160, 5)
    for key in list(values):
        text = values.pop(key)
        assert not check(None, None, view, 6, 7, 130, 5)
        values[key] = text
    view.hits.append(hit("确认购买", 780, 480))
    assert not check(None, None, view, 6, 7, 130, 5)


def test_recovery_needs_a_living_consistent_pair():
    live = combat.Hud(6, 125, (1020, 540), "333/1558", 7)
    previous = (live, 1)
    assert combat.restored_pair(
        previous, replace(live, seconds=124, hp="272/1558"), 1.4
    )
    assert not combat.restored_pair(previous, live, 3)
    for frame in [
        replace(live, hp="0/1558"),
        replace(live, hp=""),
        replace(live, hp="3513/3513"),
        replace(live, kills=5),
        replace(live, seconds=126),
        replace(live, seconds=110),
        replace(live, total=8),
        replace(live, attack=(500, 500)),
    ]:
        assert not combat.restored_pair(previous, frame, 1.4)


@pytest.mark.parametrize("lit", [False, True])
@pytest.mark.parametrize("gap,confirmed", [(11, True), (11, False), (20, True)])
def test_recovery_waits_without_taps_and_cannot_extend_forever(
    monkeypatch, gap, confirmed, lit
):
    stable = combat.Hud(6, 130, (1020, 540), "658/1558", 7)
    after = replace(stable, seconds=120, hp="333/1558")
    broken = panel(
        ("场内 · 退出标志", 91, 50, "battle_exit"), ("击败所有敌人：6/7", 174, 224)
    )
    monkeypatch.setattr(combat, "scan", lambda _, f, **kw: None if f is broken else f)
    monkeypatch.setattr(combat, "same_encounter", lambda *a: confirmed)
    monkeypatch.setattr(
        combat, "read_controls", lambda _: Controls(CYNTHIA, skill=True, ultimate=lit)
    )
    # The simulated clock advances 0.10 s per failed HUD read.
    replay = Replay(
        stable, *([broken] * (gap * 10)), after, after, combat.Hud(7, total=7), combat.Hud(7, total=7)
    )
    r = replay.runner()
    messages = []
    r.log = messages.append
    if gap < 18 and confirmed:
        combat.fight(r, Practice(mode="burst"))
        # Neither skill nor ultimate can reuse the observation before the gap.
        assert replay.actions == []
        assert any("本局已恢复" in msg for msg in messages)
    else:
        with pytest.raises(Manual, match="不重新进本"):
            combat.fight(r, Practice(mode="burst"))
        assert replay.actions == []


@pytest.mark.parametrize("evidence", ["live", "dead", "wrong_clock", "expired"])
def test_flickering_new_progress_allows_waiting_only(monkeypatch, evidence):
    start = combat.Hud(1, 174, (1020, 540), "3513/3513", 7)
    partial = replace(start, kills=2, seconds=167)
    if evidence == "dead":
        partial = replace(partial, hp="0/3513")
    elif evidence == "wrong_clock":
        partial = replace(partial, seconds=82)
    after = replace(start, kills=3, seconds=164)
    missing = panel()
    monkeypatch.setattr(combat, "scan", lambda _, f, **kw: None if f is missing else f)
    replay = Replay(
        start,
        *([missing] * 72),
        partial,
        missing,
        partial,
        *([missing] * (54 if evidence == "expired" else 28)),
        after,
        after,
        combat.Hud(7, total=7), combat.Hud(7, total=7),
    )
    if evidence == "live":
        combat.fight(replay.runner(), Practice(mode="basic"))
        assert replay.actions == [("press", 1020, 540, 65)] * 2
    else:
        with pytest.raises(Manual, match="不重新进本"):
            combat.fight(replay.runner(), Practice(mode="basic"))
        assert replay.actions == [("press", 1020, 540, 65)]


@pytest.mark.parametrize("glitch", ["clock", "kills", "repeat", "unconfirmed"])
def test_one_bad_read_pauses_until_two_fresh_living_huds(monkeypatch, glitch):
    monkeypatch.setattr(combat, "scan", lambda _, f, **kw: f)
    start = combat.Hud(6, 126, (1020, 540), "3448/3513", 7)
    bad = replace(start, kills=0) if glitch == "kills" else replace(start, seconds=166)
    after = replace(start, seconds=125, hp="3424/4070")
    end = combat.Hud(7, total=7)
    if glitch == "repeat":
        replay = Replay(start, bad, bad)
        with pytest.raises(Manual, match="回退"):
            combat.fight(replay.runner(), Practice(mode="basic"))
        assert replay.actions == [("press", 1020, 540, 65)]
        return
    replay = Replay(start, bad, after, end if glitch == "unconfirmed" else after, end, end)
    combat.fight(replay.runner(), Practice(mode="basic"))
    expected = 1 if glitch == "unconfirmed" else 2
    assert replay.actions == [("press", 1020, 540, 65)] * expected


@pytest.mark.parametrize("recovery_frames", [1, 2])
def test_fleeting_home_during_combat_needs_two_living_huds(monkeypatch, recovery_frames):
    live = combat.Hud(0, 179, (1020, 540), "9085/9085", 1)
    home = panel(("菜单", 1188, 47, "menu"))
    after = replace(live, seconds=178)
    replay = Replay(live, *([home] * 6), *([after] * recovery_frames), combat.Hud(1, total=1), combat.Hud(1, total=1))
    monkeypatch.setattr(combat, "scan", lambda _, f, **kw: None if f is home else f)
    combat.fight(replay.runner(), Practice(mode="basic"))
    # The first restored HUD is evidence only, never an attack.
    assert replay.actions == [("press", 1020, 540, 65)] * recovery_frames


@pytest.mark.parametrize("pc,extra", [
    (True, None), (False, ("确认", 750, 450)), (False, ("开启历练", 756, 379)),
    (False, ("邮件", 78, 248, "mail")),
])
def test_persistent_home_or_interaction_stops_combat(monkeypatch, pc, extra):
    live = combat.Hud(0, 179, (1020, 540), "9085/9085", 1)
    home = replace(panel(("菜单", 1188, 47, "menu")), pc=pc)
    if extra:
        home.hits.append(hit(*extra))
    replay = Replay(live, *([home] * (6 if extra else 16)))
    replay.is_pc = pc
    replay.combat_action = lambda move, ms: replay.short_press(1020, 540, ms)
    monkeypatch.setattr(combat, "scan", lambda _, f, **kw: None if f is home else f)
    with pytest.raises(Manual, match="已停止战斗输入"):
        combat.fight(replay.runner(), Practice(mode="basic"))
    assert replay.actions == [("press", 1020, 540, 65)]


def test_ending_or_time_jump_blocks_input(monkeypatch):
    for end in (
        combat.Hud(10),
        combat.Hud(1, 89, (1020, 540)),
        combat.Hud(5, 135, (1020, 540)),
    ):
        frames = (combat.Hud(2, 90, (1020, 540)), end, end)
        monkeypatch.setattr(combat, "scan", lambda _, f, **kw: f)
        replay = Replay(*frames)
        if end.kills == 10:
            combat.fight(replay.runner(), Practice(mode="basic"))
        else:
            with pytest.raises(Manual):
                combat.fight(replay.runner(), Practice(mode="basic"))
        assert replay.actions == [("press", 1020, 540, 65)]


@pytest.mark.parametrize(
    "controls,button",
    [
        (Controls(DETECTIVE, skill=True, gravity_full=True), (895, 453)),
        (Controls(CINDER, attack_prompt=True, heat_full=True), (1020, 540)),
        (Controls(CYNTHIA, attack_prompt=True), (1020, 540)),
    ],
)
def test_burst_requires_another_fresh_frame(monkeypatch, controls, button):
    monkeypatch.setattr(combat, "read_controls", lambda _: controls)
    monkeypatch.setattr(combat, "scan", lambda _, f, **kw: f)
    h = combat.Hud(1, 95, (1020, 540))
    for first in [(h,), (h, h)]:
        replay = Replay(*first, combat.Hud(10), combat.Hud(10))
        combat.fight(replay.runner(), Practice(mode="burst", burst_ms=900))
        assert replay.actions[0] == ("press", 1020, 540, 65)
        assert replay.actions[1:] == (
            [("gesture", *button, *button, 900)] if len(first) == 2 else []
        )


def test_merged_price_requires_separate_matching_controls_on_one_card():
    view = panel(
        ("待办事项", 155, 31),
        ("历练", 144, 52),
        ("日常筹备", 137, 267, "daily"),
        ("行装整顿", 124, 290, "equipment"),
        ("燃烧实验", 547, 184),
    )
    joined = Hit("30前往", (445, 285, 144, 27), 0.99)
    view.hits.append(joined)
    controls = {(468, 286, 36, 25): "30", (533, 284, 55, 28): "前往"}

    def read(rect):
        return Hit(controls[rect], rect)

    for key, text in (("price", "60"), ("button", "确认")):
        rect = list(controls)[0 if key == "price" else 1]
        old, controls[rect] = controls[rect], text
        split_training_buttons(view, read)
        assert joined in view.hits and not combat_nav.card(view, "燃烧实验")
        controls[rect] = old
    view.hits.append(hit("60", 492, 298))
    split_training_buttons(view, read)
    assert joined in view.hits
    view.hits.pop()
    split_training_buttons(view, read)
    assert joined not in view.hits
    assert combat_nav.card(view, "燃烧实验").point == (560, 298)
    assert not combat_nav.card(view, "凝结实验")


@pytest.mark.parametrize("name", tuple(GROUP_BY_NAME))
def test_plan_selects_only_named_destination_and_cost(name):
    group = GROUPS[GROUP_BY_NAME[name]]
    grid = group["layout"] == "grid"
    cost = energy_cost(name)
    title = panel(
        ("待办事项", 155, 31),
        ("历练", 144, 52),
        ("日常筹备", 137, 267, "daily"),
        ("行装整顿", 124, 290, "equipment"),
        (name, 505, 182),
        (str(cost), 447 if grid else 627, 296 if grid else 182),
        ("前往", 527 if grid else 555, 296 if grid else 612),
    )
    assert combat_nav.card(title, name)
    title.hits[-2] = hit("90", *title.hits[-2].point)
    assert not combat_nav.card(title, name)
    target = panel(
        (name, 876, 42),
        ("可获得奖励：", 853, 483),
        (f"消耗精力：{cost}", 1001, 607),
        ("前往", 890, 663),
        ("追踪", 1107, 663),
    )
    assert screens.map_action(target, name).text == "前往"
    replay = Replay()
    with pytest.raises(Manual, match="快速移动"):
        combat_nav.travel_to(replay.runner(), target, name)
    assert not replay.actions and replay.t == 0
    target.hits[-2:] = [hit("快速移动", 1002, 663)]
    assert screens.map_action(target, name).text == "快速移动"
    target.hits[2] = hit("消耗精力：99", 1001, 607)
    assert not screens.map_action(target, name)
    gate = panel(
        (name, 163, 42),
        ("敌方情报", 896, 308),
        ("阅历32", 923, 375),
        (name + "·三阶", 928, 91),
        ("进入历练", 1038, 663),
        (f"消耗：{cost}", 1039, 617),
        ("119/240+", 1055, 40),
    )
    if cost == 60:
        assert not screens.entrance(gate, "三阶", name)
        gate.hits.append(hit("本周可收取奖励次数：3/3", 157, 88))
    assert screens.entrance(gate, "三阶", name)
    assert not screens.entrance(gate, "一阶", name)
    assert not screens.entrance(gate, "三阶", "其他副本")
    assert screens.is_battle(screens.battle_task("三阶", name))


def equipment_cards(start):
    rows = []
    for i, title in enumerate(tuple(GROUPS["equipment"]["stages"])[start:start + 4]):
        x = 350 + 236 * i
        rows.extend([(title, x, 183), ("30", x + 122, 182), ("前往", x + 50, 611)])
    return panel(
        ("待办事项", 155, 31), ("历练", 144, 52),
        ("日常筹备", 137, 267, "daily"), ("行装整顿", 133, 428, "equipment"),
        *rows,
    )


@pytest.mark.parametrize("index", range(8))
def test_equipment_scrolls_to_exact_card_from_opposite_end(index):
    names = tuple(GROUPS["equipment"]["stages"])
    assert names[0] == "狼王的狩猎" and names[7] == "逃犯的计谋"
    name = names[index]
    reverse = index < 4
    pages = [equipment_cards(i) for i in ((4, 2, 0) if reverse else (0, 2, 4))]
    if 2 <= index < 6:
        pages.pop()
    target = travel_panel()
    target.hits[0] = hit(name, 876, 42)
    replay = Replay(*(page for page in pages for _ in range(2)), target)
    assert combat_nav.select_stage(replay.runner(), pages[0], name) is target
    a, b = (508, 1000) if reverse else (1000, 508)
    assert replay.actions[:-1] == [("gesture", a, 355, b, 355, 600)] * (len(pages) - 1)
    assert replay.actions[-1] == ("tap", *combat_nav.card(pages[-1], name).point)


def test_equipment_scroll_stops_on_stale_conflicting_or_covered_cards():
    page = equipment_cards(0)
    name = "逃犯的计谋"
    replay = Replay(*[page] * 8)
    with pytest.raises(Manual, match="没有点击"):
        combat_nav.select_stage(replay.runner(), page, name)
    assert replay.actions == [("gesture", 1000, 355, 508, 355, 600)]
    for changed in (
        equipment_cards(2),
        replace(page, hits=page.hits + [hit("确认", 640, 410)]),
        replace(page, hits=page.hits + [hit("实战锻炼", 504, 182)]),
    ):
        replay = Replay(page, changed)
        with pytest.raises(Manual, match="未滑动"):
            combat_nav.select_stage(replay.runner(), page, name)
        assert not replay.actions
    end = equipment_cards(4)
    for extra in (hit("60", 1180, 181), hit("未开放", 1108, 612), hit(name, 1058, 185)):
        assert not combat_nav.card(replace(end, hits=end.hits + [extra]), name)


def test_direct_travel_rechecks_label_before_tap(monkeypatch):
    from msa import route

    name = "燃烧实验"
    target = panel(
        (name, 876, 42),
        ("可获得奖励：", 853, 483),
        ("消耗精力：30", 1001, 607),
        ("快速移动", 1002, 663),
    )
    monkeypatch.setattr(combat_nav, "wait_for", lambda *args: None)
    monkeypatch.setattr(route, "seek_gate", lambda runner, gate, **kw: gate)
    replay = Replay(target)
    assert combat_nav.travel_to(replay.runner(), target, name) == name
    assert replay.actions == [("tap", 1002, 663)]
    changed = panel(("前往", 890, 663), ("追踪", 1107, 663))
    replay = Replay(changed)
    with pytest.raises(Manual, match="没有点击"):
        combat_nav.travel_to(replay.runner(), target, name)
    assert not replay.actions


def travel_panel(x=1002):
    return panel(
        ("燃烧实验", 876, 42),
        ("可获得奖励：", 853, 483),
        ("消耗精力：30", 1001, 607),
        ("快速移动", x, 663),
    )


def test_travel_waits_for_two_stable_reads_after_animation(monkeypatch):
    from msa import route

    monkeypatch.setattr(route, "seek_gate", lambda runner, gate, **kw: gate)
    partial = travel_panel()
    partial.hits.pop()
    home = panel(("菜单", 1188, 47, "menu"))
    replay = Replay(
        travel_panel(1017), partial, travel_panel(1016), travel_panel(1014), home
    )
    assert (
        combat_nav.travel_to(replay.runner(), travel_panel(), "燃烧实验") == "燃烧实验"
    )
    assert replay.actions == [("tap", 1014, 663)]


@pytest.mark.parametrize(
    "risk", ["target", "cost", "duplicate_cost", "popup", "pin", "never_settles"]
)
def test_travel_does_not_retry_an_unsafe_or_moving_button(risk):
    frame = travel_panel(1017)
    if risk == "target":
        frame.hits[0] = hit("实战锻炼", 876, 42)
    elif risk == "cost":
        frame.hits[2] = hit("消耗精力：60", 1001, 607)
    elif risk == "duplicate_cost":
        frame.hits.append(hit("消耗精力：60", 1001, 607))
    elif risk == "popup":
        frame.hits.append(hit("确认购买", 645, 442))
    elif risk == "pin":
        frame.hits[-1:] = [hit("前往", 890, 663), hit("追踪", 1107, 663)]
    replay = Replay(*([frame, travel_panel()] * 20))
    with pytest.raises(Manual, match="没有点击"):
        combat_nav.travel_to(replay.runner(), travel_panel(), "燃烧实验")
    assert not replay.actions and replay.t < 5
    if risk != "never_settles":
        assert replay.t < 0.5


@pytest.mark.parametrize("start", ["nearby", "gate", "difficulty"])
def test_no_direct_travel_can_start_near_the_planned_gate(start):
    name = "凶手的执意"
    menu = ("菜单", 1188, 47, "menu")
    nearby = panel(menu, (name, 553, 160), ("手法积累", 553, 182))
    gate = panel(menu, ("开启历练", 756, 379))
    difficulty = stage()
    difficulty.unlocked_tier = 1
    difficulty.hits[0] = hit(name, 163, 44)
    difficulty.hits[3] = hit(name + "·一阶", 928, 91)
    replay = Replay(
        *([nearby] * 3 if start == "nearby" else []),
        *([gate] * 2 if start != "difficulty" else []),
        difficulty,
    )
    runner = replay.runner()
    runner.battle_name = name
    assert name + "一阶" in combat_nav.locate(runner)
    expected = []
    if start == "nearby":
        expected.append(("gesture", 225, 570, 225, 438, 1180))
    if start != "difficulty":
        expected.append(("tap", 756, 379))
    assert replay.actions == expected


def test_android_drill_uses_the_common_route_even_when_the_label_loads_late():
    menu = ("菜单", 1188, 47, "menu")
    home = panel(menu)
    target = travel_panel()
    target.hits[0] = hit(screens.DRILL, 876, 42)
    gate = panel(menu, ("开启历练", 756, 379))
    difficulty = stage()
    replay = Replay(target, home, home, home, gate, gate, difficulty)
    assert combat_nav.travel_to(replay.runner(), target, screens.DRILL) is difficulty
    assert replay.actions == [
        ("tap", 1002, 663), ("gesture", 225, 570, 225, 438, 440), ("tap", 756, 379)
    ]


def test_calibrated_drill_approach_does_not_repeat_a_stale_step(monkeypatch):
    # No second movement based on a vanished label after a calibrated step.
    home = panel(("菜单", 1188, 47, "menu"))
    replay = Replay(*([home] * 7))
    positions = iter(["far", "far", *([None] * 5)])
    monkeypatch.setattr(combat_nav, "gate_step", lambda *_: next(positions))
    with pytest.raises(Manual, match="沙漏"):
        combat_nav.approach(replay.runner())
    assert replay.actions == [("gesture", 225, 570, 225, 460, 400)]


def test_stage_price_can_fade_in_after_the_title_only_on_the_same_difficulty():
    opening = stage()
    opening.hits.pop(5)
    ready = stage()
    ready.unlocked_tier = 1
    replay = Replay(ready)
    assert combat_nav.select_tier(replay.runner(), opening, screens.DRILL, 1) == (ready, "一阶")
    assert not replay.actions

    changed = stage()
    changed.hits[3] = hit("实战锻炼·二阶", 928, 91)
    for page in (opening, changed, panel(("确认", 640, 400))):
        replay = Replay(page)
        with pytest.raises(Manual):
            combat_nav.select_tier(replay.runner(), opening, screens.DRILL, 1)
        assert not replay.actions


def test_android_local_label_only_steers_and_the_open_menu_decides(monkeypatch):
    from msa.route import landmark

    menu = ("菜单", 1188, 47, "menu")
    page = panel(menu, ("狼王的狩猎", 550, 163), ("行装整顿", 550, 185))
    gate = panel(menu, ("开启历练", 756, 379))
    assert landmark(page, screens.DRILL) == (550, 163)
    assert landmark(panel(menu, ("行装整顿", 550, 185)), screens.DRILL) == (550, 163)
    wrong = stage()
    wrong.hits[0] = hit("狼王的狩猎", 163, 44)
    wrong.hits[3] = hit("狼王的狩猎·一阶", 928, 91)
    wrong.hits.append(hit("关闭", 1185, 42, "close"))
    right = stage()
    right.unlocked_tier = 1
    replay = Replay(page, page, page, gate, gate, wrong, wrong, wrong, gate)
    runner = replay.runner()
    runner.battle_name = screens.DRILL
    monkeypatch.setattr(combat_nav, "locate_training", lambda *_: right)
    assert "实战锻炼一阶" in combat_nav.locate(runner, 1)
    assert replay.actions == [
        ("gesture", 225, 570, 224, 438, 1180), ("tap", 756, 379), ("tap", 1185, 42)
    ]


def test_nearby_approach_stops_when_label_disappears_or_repeats():
    from msa.route import seek_gate

    menu = ("菜单", 1188, 47, "menu")
    name = "凶手的执意"
    nearby = panel(menu, (name, 553, 160), ("手法积累", 553, 182))
    other = panel(menu, (name, 553, 160))
    for remaining, steps in (([other], 1), ([nearby] * 7, 4)):
        replay = Replay(nearby, nearby, *remaining)
        with pytest.raises(Manual, match="入口"):
            seek_gate(replay.runner(), name)
        assert replay.actions == [("gesture", 225, 570, 225, 438, 1180)] * steps
        assert replay.t < 10


@pytest.mark.parametrize("name,group,y,ms", [
    ("狼王的狩猎", "行装整顿", 160, 440), ("燃烧实验", "潜质探索", 220, 660),
])
@pytest.mark.parametrize("gate_appears", [True, False])
def test_android_approach_checks_gate_after_short_step(name, group, y, ms, gate_appears):
    target = travel_panel()
    target.hits[0] = hit(name, 876, 42)
    menu = ("菜单", 1188, 47, "menu")
    home = panel(menu)
    nearby = panel(menu, (name, 553, y), (group, 553, y + 22))
    gate = panel(menu, ("开启历练", 756, 379))
    difficulty = stage()
    difficulty.hits[0] = hit(name, 163, 44)
    difficulty.hits[3] = hit(name + "·一阶", 928, 91)
    # The name can outlast the category after we move. Don't stop early or
    # move on the remaining name alone, even if the gate never appears.
    partial = panel(menu, (name, 553, y))
    after = [partial, gate, gate, difficulty] if gate_appears else [partial] * 80
    replay = Replay(target, home, nearby, nearby, *after)
    expected = [("tap", 1002, 663), ("gesture", 225, 570, 225, 438, ms)]
    if gate_appears:
        assert combat_nav.travel_to(replay.runner(), target, name) is difficulty
        expected.append(("tap", 756, 379))
    else:
        with pytest.raises(Manual, match="未确认.*入口"):
            combat_nav.travel_to(replay.runner(), target, name)
    assert replay.actions == expected


@pytest.mark.parametrize("reconfirmed", [True, False])
def test_android_high_gate_reframes_without_walking_on_stale_name(reconfirmed):
    from msa.route import landmark, seek_gate

    name = "狼王的狩猎"
    menu = ("菜单", 1188, 47, "menu")
    first = panel(menu, (name, 543, 109), ("行装整顿", 543, 129))
    high = panel(menu, (name, 525, 52), ("行装整顿", 525, 74))
    assert landmark(high, name) == (525, 52)
    assert landmark(replace(high, pc=True), name) is None
    assert landmark(panel(menu, (name, 870, 52), ("行装整顿", 870, 74)), name) is None
    recovered = panel(menu, (name, 534, 212), ("行装整顿", 534, 234))
    partial = panel(menu, (name, 534, 212))
    gate = panel(menu, ("开启历练", 759, 378))
    difficulty = stage()
    difficulty.hits[0] = hit(name, 163, 44)
    difficulty.hits[3] = hit(name + "·一阶", 928, 91)
    after = [recovered, recovered, gate, gate, difficulty] if reconfirmed else [partial] * 80
    replay = Replay(first, first, high, high, *after)
    expected = [("gesture", 225, 570, 222, 438, 660), ("gesture", 714, 219, 714, 144, 360)]
    if reconfirmed:
        assert seek_gate(replay.runner(), name) is difficulty
        expected.extend([("gesture", 225, 570, 220, 438, 1180), ("tap", 759, 378)])
    else:
        with pytest.raises(Manual, match="未确认.*入口"):
            seek_gate(replay.runner(), name)
    assert replay.actions == expected


def test_android_without_an_entrance_never_walks_indefinitely():
    from msa.route import seek_gate

    menu = ("菜单", 1188, 47, "menu")
    clipped = panel(menu, ("行装整顿", 545, 15))
    for after_travel, moves in ((True, 2), (False, 0)):
        replay = Replay(*[clipped] * 120)
        with pytest.raises(Manual, match="未确认.*入口"):
            seek_gate(replay.runner(), "逃犯的计谋", after_travel=after_travel)
        assert replay.actions == [("gesture", 225, 570, 225, 438, 440)] * moves


def test_android_late_gate_requires_the_glow_on_two_new_frames_and_stops_at_prompt():
    from msa.route import _lit_gate, seek_gate

    def scene(box=None):
        frame = Image.new("RGB", screens.BASE)
        if box:
            ImageDraw.Draw(frame).rectangle(box, fill=(205, 225, 251))
        return frame

    empty = scene()
    glow = scene((474, 76, 592, 438))
    assert _lit_gate(glow) == (533, 94)
    assert _lit_gate(scene((490, 182, 750, 264))) is None
    assert _lit_gate(scene((395, 50, 692, 445))) is None
    assert _lit_gate(scene((474, 76, 592, 438)).convert("L")) is None
    home = panel(("菜单", 1188, 47, "menu"))
    prompt = panel(("菜单", 1188, 47, "menu"), ("开启历练", 756, 379))
    difficulty = stage()
    replay = Replay(empty, empty, empty, empty, glow, empty, glow, glow, prompt, prompt, difficulty)
    replay.read = lambda image: home if isinstance(image, Image.Image) else image
    assert seek_gate(replay.runner(), screens.DRILL, after_travel=True) is difficulty
    assert replay.actions == [
        ("gesture", 225, 570, 225, 438, 440),
        ("gesture", 225, 570, 225, 438, 440),
        ("gesture", 225, 570, 220, 438, 440),
        ("tap", 756, 379),
    ]


def test_travel_confirmations_are_not_interchangeable():
    v = panel(
        ("当前位置更接近目标点，是否确认使用快速移动？", 635, 349),
        ("提示", 640, 256),
        ("取消", 496, 443),
        ("确认", 782, 443),
    )
    assert screens.closer_confirm(v) and not screens.pin_confirm(v)
    v.hits.append(hit("购买", 340, 365))
    assert not screens.closer_confirm(v)


def test_auto_switch_after_zero_needs_two_living_frames(monkeypatch):
    monkeypatch.setattr(combat, "scan", lambda _, frame, **kw: frame)

    def human(life):
        return combat.Hud(0, 145, (1020, 540), life, 7)

    replay = Replay(
        human("20/1558"),
        human("0/1558"),
        human(""),
        human("4070/4070"),
        human("3999/4070"),
        combat.Hud(7, total=7), combat.Hud(7, total=7),
    )
    counts = combat.fight(replay.runner(), Practice(mode="basic"))
    assert counts["普攻"] == 2
    assert replay.actions == [("press", 1020, 540, 65)] * 2
    party = Party()
    assert party.observe("0/1558", 2) == "wait"
    assert party.observe("0/1558", 12) == "timeout"


def test_switch_requires_stable_portraits_and_skips_gray_reserve():
    im = Image.new("RGB", (1280, 720))
    draw = ImageDraw.Draw(im)
    for y, color in [(157, "#fcbd71"), (237, "#737373")]:
        draw.rectangle((1118, y - 22, 1170, y + 22), fill=color)
        draw.rectangle((1118, y - 22, 1170, y - 12), fill="white")
        draw.rectangle((1118, y + 28, 1170, y + 30), fill="white")
    assert reserves(im) == (157,)
    party = Party()
    assert party.observe("245/3513", 4) == "ready"
    assert not party.candidate(im, "245/3513", 4)
    assert party.candidate(im, "245/3513", 5) == 157
    party.sent(157, 5)
    assert party.observe("245/3513", 5.4) == "wait"
    assert party.observe("4070/4070", 5.9) == "wait"
    assert party.observe("3999/4070", 6.4) == "changed"
    assert not party.candidate(im, "3999/4070", 7)
    assert not party.candidate(im, "3999/4070", 9)
    combat.validate(Practice(mode="party"), "fight_single")


def test_weekly_spend_needs_separate_evidence(tmp_path):
    dialog = panel(
        ("本周可收取奖励次数：3/3", 550, 265),
        ("领取奖励", 295, 151),
        ("消耗精力：60", 466, 320),
        ("放弃奖励", 496, 544),
        ("领取奖励", 782, 544),
        ("120/240+", 1151, 39),
    )
    cfg = Practice(mode="party", reward="weekly")
    book = Ledger("test", lambda *a, **kw: None, tmp_path)
    base = {
        "id": "one",
        "kind": "battle",
        "task": screens.battle_task("一阶", "永恒与瞬息"),
        "progress": "1/1",
        "options": {},
        "before": {"have": "120/240", "cost": 60, "weekly": 3},
    }
    row = book.save(base, "verified", "核实奖励")
    sim = Replay(dialog, dialog)
    runner = sim.runner()
    with pytest.raises(Manual):
        rewards.submit(runner, book, row, cfg)
    assert not sim.actions
    runner.allow_weekly = True
    with pytest.raises(Manual):
        rewards.submit(runner, book, row, Practice(mode="basic"))
    assert not sim.actions
    assert not screens.weekly_offer(offer())
    pending = rewards.submit(runner, book, row, cfg)
    assert sim.actions == [("tap", 782, 544)]
    assert pending["before"]["weekly"] == 3
    receipt = book.save(pending, "verified", "结算", receipt=True)
    stage_view = panel(
        ("永恒与瞬息", 163, 42),
        ("敌方情报", 896, 308),
        ("阅历32", 923, 375),
        ("永恒与瞬息·一阶", 928, 91),
        ("进入历练", 1038, 663),
        ("消耗：60", 1039, 617),
        ("60/240+", 1055, 40),
        ("本周可收取奖励次数：2/3", 157, 88),
    )
    assert (
        combat.reconcile(Replay(stage_view, stage_view).runner(), book, receipt)
        == "60/240"
    )
    final = book.latest("battle")
    assert final["matched"] and final["after"]["weekly"] == 2
    stage_view.hits[-1] = hit("本周可收取奖励次数：3/3", 157, 88)
    with pytest.raises(Manual):
        combat.reconcile(Replay(stage_view, stage_view).runner(), book, receipt)
    assert not book.latest("battle")["matched"]


def test_prize_edges_handle_half_pixel_offsets_and_glow(tmp_path, monkeypatch):
    import numpy as np

    from msa import vision

    monkeypatch.setattr(vision, "USER", tmp_path)
    folder = tmp_path / "templates"
    folder.mkdir()
    # A high-contrast synthetic calibration. No account images are needed.
    pattern = np.random.default_rng(42).choice([40, 220], (26, 35)).astype("float32")
    Image.fromarray(pattern.astype("uint8")).save(folder / "battle_prize.png")
    shifted = sum(np.roll(pattern, (i, j), (0, 1)) for i in (0, 1) for j in (0, -1)) / 4
    live = Image.fromarray((shifted * 0.6 + 95).astype("uint8"))
    frame = Image.new("RGB", screens.BASE)
    frame.paste(live, (715, 106))
    reader = SimpleNamespace()
    assert combat_nav.prize_edges(reader, frame, 715, 106, 35, 26)
    assert not combat_nav.prize_edges(reader, frame, 280, 530, 35, 26)
    assert not combat_nav.prize_edges(reader, frame, 710, 106, 35, 26)


def test_reward_glare_recheck_is_unique_and_uses_original_image(monkeypatch):
    frame = Image.new("RGB", screens.BASE)
    a = SimpleNamespace(box=(715, 106, 35, 26), score=0.59)
    b = SimpleNamespace(box=(280, 530, 35, 26), score=0.96)
    reader = SimpleNamespace(templates={"battle_prize": True})
    seen = []

    def verify(vision, image, *box):
        assert image is frame
        seen.append(box)
        return box == a.box

    monkeypatch.setattr(combat_nav, "prize_edges", verify)
    results = iter([[], [a, b], [a, b]])
    reader.recognize = lambda *args: next(results)
    assert combat_nav.marker(reader, frame) == (732, 119)
    assert seen == [a.box, b.box]
    assert combat_nav.marker(reader, frame) is None


def test_approach_stops_at_field_button(monkeypatch):
    start = panel(("菜单", 1188, 47, "menu"), ("18m", 773, 194))
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    monkeypatch.setattr(combat_nav, "marker", lambda *a: (773, 168))
    preview = Replay(start, start, end, end)
    assert combat_nav.follow_to_reward(preview.runner()) == ("arrived", 757, 379)
    assert preview.actions == [("gesture", 225, 570, 248, 460, 780)]
    replay = Replay(start, start, end, end, offer())
    combat_nav.follow(replay.runner())
    assert replay.actions == [("gesture", 225, 570, 248, 460, 780), ("tap", 757, 379)]


def test_reward_interaction_can_flicker_before_offer_without_a_second_tap():
    arrived = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    field = panel(("菜单", 1188, 47, "menu"))
    replay = Replay(arrived, arrived, field, arrived, offer())
    combat_nav.follow(replay.runner())
    assert replay.actions == [("tap", 757, 379)]


@pytest.mark.parametrize("pc", [False, True])
def test_reward_interaction_retries_only_the_stable_field_prompt_once(pc):
    if pc:
        arrived = replace(
            panel(("菜单", 1188, 47, "menu"), ("F", 682, 374), ("领取奖励", 733, 374)),
            pc=True,
        )
    else:
        arrived = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    replay = Replay(*([arrived] * 10), offer())
    replay.is_pc = pc
    replay.interact = lambda: replay.actions.append(("F",))
    combat_nav.follow(replay.runner())
    assert replay.actions == [("F",) if pc else ("tap", 757, 379)] * 2


def test_reward_interaction_times_out_without_repeating_confirmation():
    arrived = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    replay = Replay(*([arrived] * 50))
    with pytest.raises(Manual, match="领奖确认页超时"):
        combat_nav.follow(replay.runner())
    assert replay.actions == [("tap", 757, 379)] * 2
    partial = panel(("领取奖励", 782, 544), ("放弃奖励", 496, 544))
    replay = Replay(arrived, arrived, partial, *([arrived] * 8), offer())
    combat_nav.follow(replay.runner())
    assert replay.actions == [("tap", 757, 379)]
    replay = Replay(arrived, arrived, panel(("确认购买", 782, 544)))
    with pytest.raises(Manual, match="未提交领奖"):
        combat_nav.follow(replay.runner())
    assert replay.actions == [("tap", 757, 379)]


@pytest.mark.parametrize("x", [279, 1001])
def test_reward_near_corner_needs_a_pair_then_reacquires(monkeypatch, x):
    home = panel(("菜单", 1188, 47, "menu"))
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    markers = iter([(x, 194), None, (x, 194), (x, 194), (196, 264), (196, 264)])
    monkeypatch.setattr(combat_nav, "marker", lambda *a: next(markers))
    replay = Replay(*([home] * 6), end, end, offer())
    combat_nav.follow(replay.runner())
    first, second, tap = replay.actions
    assert first[:3] == second[:3] == ("gesture", 735, 309)
    assert (first[3] - 735) * (x - 640) > 0
    assert 0 < 735 - second[3] < abs(first[3] - 735)
    assert tap == ("tap", 757, 379)


@pytest.mark.parametrize("sign", [1, -1])
def test_side_pin_small_drift_rechecks_before_one_correction(monkeypatch, sign):
    home = panel(("菜单", 1188, 47, "menu"))
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    # First three positions from the failed 英雄的道路 run. The rest simulate recovery.
    path = [(919, 158), (1051, 229), (1049, 227), (1049, 227), (704, 155)]
    pins = iter((640 + sign * (x - 640), y) for x, y in path for _ in range(2))
    monkeypatch.setattr(combat_nav, "marker", lambda *args: next(pins))
    replay = Replay(*([home] * 10), end, end, offer())
    combat_nav.follow(replay.runner())
    assert [sign * (a[3] - 735) for a in replay.actions[:3]] == [64, 61, 79]
    assert replay.actions[3][:3] == ("gesture", 225, 570)
    assert replay.actions[4:] == [("tap", 757, 379)]


def test_turn_distinguishes_camera_movement_from_a_frozen_pin():
    import numpy as np

    rng = np.random.default_rng(42)
    scene = rng.integers(0, 200, (90, 160), dtype=np.uint8)
    def frame(a):
        return Image.fromarray(a).resize((1280, 720), Image.Resampling.NEAREST)

    for moved in (True, False):
        turn = combat_nav.RewardTurn()
        assert turn.adjust(1051, 229, image=frame(scene)) > 0
        after = frame(np.roll(scene, 12, axis=1) if moved else scene + 20)
        assert turn.adjust(1051, 229, image=after) is None
        assert bool(turn.adjust(1051, 229, image=after)) == moved
        if moved:
            assert turn.adjust(1051, 229, image=frame(scene)) is None
            assert turn.adjust(1051, 229, image=frame(scene)) == 0


def test_stuck_corner_marker_cannot_trigger_repeated_camera_swipes(monkeypatch):
    home = panel(("菜单", 1188, 47, "menu"))
    monkeypatch.setattr(combat_nav, "marker", lambda *a: (279, 194))
    replay = Replay(*([home] * 8))
    with pytest.raises(Manual, match="不会重开"):
        combat_nav.follow(replay.runner())
    assert len(replay.actions) == 1
    assert replay.actions[0][:3] == ("gesture", 735, 309)
    assert replay.actions[0][3] < 735


@pytest.mark.parametrize("digits", [(None, None), ("4m", "14m"), ("30m", "1m"), ("2m", "12m")])
def test_reward_pin_drives_each_step_without_meter_ocr(monkeypatch, digits):
    def field(text, x, y):
        rows = [("菜单", 1188, 47, "menu")]
        if text:
            rows.append((text, x, y + 26))
        return panel(*rows)

    # A side pin moves up as the camera turns. Even two inconsistent OCR
    # readings below the same pin must have no effect on steering or timing.
    points = [(176, 356), (177, 300), (229, 228), (501, 160), (530, 135)]
    pins = iter(pt for pt in points for _ in digits)
    frames = [field(text, x, y) for x, y in points for text in digits]
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    monkeypatch.setattr(combat_nav, "marker", lambda *a: next(pins))
    monkeypatch.setattr(combat_nav, "line", lambda *a, **k: pytest.fail("Unexpected distance OCR"))
    replay = Replay(*frames, end, end, offer())
    combat_nav.follow(replay.runner())
    assert [a[3] - 735 for a in replay.actions[:3]] == [-107, -122, -124]
    assert replay.actions[3:] == [
        ("gesture", 225, 570, 201, 460, 780),
        ("gesture", 225, 570, 206, 460, 480),
        ("tap", 757, 379),
    ]


def test_reward_pin_stops_for_a_frozen_view_even_if_digits_change(monkeypatch):
    monkeypatch.setattr(combat_nav, "marker", lambda *a: (618, 170))
    frames = [
        panel(("菜单", 1188, 47, "menu"), (f"{n}m", 618, 196))
        for n in (14, 14, 11, 11, 8, 8)
    ]
    replay = Replay(*frames)
    with pytest.raises(Manual, match="奖励标记.*连续未移动.*不会重开"):
        combat_nav.follow(replay.runner())
    assert replay.actions == [("gesture", 225, 570, 221, 460, 780)] * 2


def _reward_world(terrain):
    image = Image.new("RGB", (1280, 720))
    image.paste(Image.fromarray(terrain), (139, 65))
    return image


def test_android_top_pin_uses_minimap_motion_until_reward_prompt(monkeypatch):
    import numpy as np

    # The HUD pin reaches the upper arc, vanishes, then returns almost unchanged.
    points = [(618, 154), (621, 135), (622, 119), (623, 115), (623, 115),
              (633, 115), (633, 115), None, (631, 115)]
    ground = np.random.default_rng(15).integers(30, 175, (104, 104), dtype=np.uint8)
    home = panel(("菜单", 1188, 47, "menu"))
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    frames, pins = [], []
    for i, point in enumerate(points):
        frame = _reward_world(np.roll(ground, (i * 2, -i), axis=(0, 1)))
        frames.extend([frame, frame])
        pins.extend([point, point])
    markers = iter(pins)
    monkeypatch.setattr(combat_nav, "marker", lambda *_: next(markers))
    arrived = Image.new("RGB", (1280, 720))
    replay = Replay(*frames, arrived, arrived)
    replay.read = lambda image: end if image is arrived else home
    assert combat_nav.follow_to_reward(replay.runner()) == ("arrived", 757, 379)
    assert len(replay.actions) == len(points) - 1
    assert all(a[:3] == ("gesture", 225, 570) for a in replay.actions)


def test_android_minimap_rejects_brightness_arrow_single_patch_and_rotation():
    import numpy as np

    ground = np.random.default_rng(16).integers(25, 170, (104, 104), dtype=np.uint8)
    before = combat_nav._reward_minimap(_reward_world(ground))
    moved = np.roll(ground, (2, -1), axis=(0, 1))
    assert combat_nav._minimap_shift(before, moved.astype(np.float32) + 25) == (-1, 2)
    changed = ground.copy()
    changed[:40, :40] = moved[:40, :40]
    changed[40:64, 40:64] = 255
    for after in (changed, ground + 25, np.rot90(ground), np.zeros_like(ground)):
        assert combat_nav._minimap_shift(before, combat_nav._reward_minimap(_reward_world(after))) is None


def test_android_top_pin_does_not_count_tilt_as_walking(monkeypatch):
    import numpy as np

    home = panel(("菜单", 1188, 47, "menu"))
    monkeypatch.setattr(combat_nav, "marker", lambda *_: (633, 115))
    terrain = np.random.default_rng(17).integers(0, 200, (104, 104), dtype=np.uint8)
    first = _reward_world(terrain)
    after_tilt = _reward_world(np.roll(terrain, 2, axis=0))
    replay = Replay(*([first] * 4 + [after_tilt] * 2))
    replay.read = lambda _: home
    with pytest.raises(Manual, match="连续未移动"):
        combat_nav.follow_to_reward(replay.runner())
    assert [a[:3] for a in replay.actions] == [("gesture", 225, 570), ("gesture", 714, 219)]


def test_reward_pin_disappearance_resets_pair_and_never_drives_from_text(monkeypatch):
    field = panel(("菜单", 1188, 47, "menu"), ("12m", 643, 180))
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    pins = iter([(643, 154), None, (643, 154), (711, 150), None])
    monkeypatch.setattr(combat_nav, "marker", lambda *a: next(pins))
    replay = Replay(*([field] * 5), end, end, offer())
    combat_nav.follow(replay.runner())
    assert replay.actions == [("tap", 757, 379)]


def field_after_combat(monkeypatch, *frames, total=1):
    live = combat.Hud(0, 179, (1020, 540), "9085/9085", total)
    replay = Replay(live, *frames)

    def scan(_, frame, **kwargs):
        if isinstance(frame, combat.Hud):
            return frame
        # The first field frame arrives after the full-read debounce.
        replay.t += .5

    monkeypatch.setattr(combat, "scan", scan)
    return replay


def test_living_hud_breaks_reward_pair_and_requires_new_combat_pair(monkeypatch):
    home = panel(("菜单", 1188, 47, "menu"))
    live = combat.Hud(0, 178, (1020, 540), "9085/9085", 1)
    replay = field_after_combat(monkeypatch, home, live, live, home, home)
    observations = []

    def marker(*_):
        observations.append(len(replay.actions))
        return 640, 160

    monkeypatch.setattr(combat_nav, "marker", marker)
    runner = replay.runner()
    combat.fight(runner, Practice(mode="basic"))
    assert runner.last_state.key == "battle_finished"
    assert observations == [1, 2, 2]
    assert replay.actions == [("press", 1020, 540, 65)] * 2


@pytest.mark.parametrize("total", [1, 7])
def test_missed_final_count_searches_then_follows_only_a_fresh_pair(monkeypatch, total):
    menu = ("菜单", 1188, 47, "menu")
    field = panel(menu)
    end = panel(menu, ("领取奖励", 757, 379))
    # The last observed kill count was zero. No completed objective is shown.
    # One flicker must stop rotation but cannot confirm completion.
    pin = (640, 160)
    points = iter([None] * 3 + [pin, None, pin, pin, pin, pin])
    monkeypatch.setattr(combat_nav, "marker", lambda *_: next(points))
    replay = field_after_combat(monkeypatch, *([field] * 9), end, end, total=total)
    runner = replay.runner()
    combat.fight(runner, Practice(mode="basic"))
    assert runner.last_state.key == "battle_finished"
    assert replay.actions == [("press", 1020, 540, 65), ("gesture", 735, 309, 837, 309, 402)]
    assert combat_nav.follow_to_reward(runner) == ("arrived", 757, 379)
    assert replay.actions[2:] == [("gesture", 225, 570, 225, 460, 780)]


def test_missed_final_count_at_reward_needs_no_turn_or_tap(monkeypatch):
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    replay = field_after_combat(monkeypatch, end, end)
    runner = replay.runner()
    combat.fight(runner, Practice(mode="basic"))
    assert runner.last_state.key == "battle_finished"
    assert replay.actions == [("press", 1020, 540, 65)]


def test_field_search_never_treats_empty_world_as_won(monkeypatch):
    field = panel(("菜单", 1188, 47, "menu"))
    monkeypatch.setattr(combat_nav, "marker", lambda *_: None)
    replay = field_after_combat(monkeypatch, *([field] * 20))
    runner = replay.runner()
    with pytest.raises(Manual, match="搜索一轮"):
        combat.fight(runner, Practice(mode="basic"))
    assert runner.last_state.key != "battle_finished"
    assert replay.actions[1:] == [("gesture", 735, 309, 837, 309, 402)] * 8


def test_sweep_budget_shared_after_a_pin_is_lost(monkeypatch):
    field = panel(("菜单", 1188, 47, "menu"))
    pins = iter([None] * 3 + [(620, 150)] * 2 + [None] * 20)
    monkeypatch.setattr(combat_nav, "marker", lambda *_: next(pins))
    replay = field_after_combat(monkeypatch, *([field] * 25))
    runner = replay.runner()
    combat.fight(runner, Practice(mode="basic"))
    with pytest.raises(Manual, match="搜索一轮"):
        combat_nav.follow_to_reward(runner)
    assert replay.actions[1:] == [("gesture", 735, 309, 837, 309, 402)] * 8


def test_android_lost_pin_turns_in_place_and_uses_only_the_new_heading(monkeypatch):
    menu = ("菜单", 1188, 47, "menu")
    field = panel(menu)
    end = panel(menu, ("领取奖励", 757, 378))
    # A real approach lost its high pin, then found it left of centre.
    pins = iter([(700, 116)] * 2 + [(690, 116)] + [None] * 3 + [(492, 126)] * 2)
    monkeypatch.setattr(combat_nav, "marker", lambda *_: next(pins))
    replay = Replay(*([field] * 8), end, end)
    assert combat_nav.follow_to_reward(replay.runner()) == ("arrived", 757, 378)
    assert replay.actions == [
        ("gesture", 225, 570, 235, 460, 480),
        ("gesture", 735, 309, 837, 309, 402),
        ("gesture", 225, 570, 200, 460, 480),
    ]


@pytest.mark.parametrize("context", ["before_entry", "pc", "weekly"])
def test_field_search_only_follows_a_live_ordinary_android_battle(monkeypatch, context):
    home = panel(("菜单", 1188, 47, "menu"))
    replay = field_after_combat(monkeypatch, *([home] * 4))
    if context == "before_entry":
        next(replay.frames)
    if context == "pc":
        replay.is_pc = True
        replay.combat_action = lambda move, ms: replay.short_press(1020, 540, ms)
    runner = replay.runner()
    if context == "weekly":
        runner.battle_name = next(k for k, group in GROUP_BY_NAME.items() if group == "cases")
    monkeypatch.setattr(combat_nav, "marker", lambda *_: pytest.fail("unexpected search"))
    with pytest.raises(Manual, match="停止战斗输入"):
        combat.fight(runner, Practice(mode="basic"))
    assert all(action[0] == "press" for action in replay.actions)


@pytest.mark.parametrize("interrupt", ["defeat", "gate", "claim", "menu"])
def test_field_search_interruptions_never_authorize_an_action(monkeypatch, interrupt):
    menu = ("菜单", 1188, 47, "menu")
    other = {"defeat": defeat_page(), "gate": panel(menu, ("开启历练", 756, 379)),
             "claim": offer(), "menu": panel(menu, ("邮件", 78, 248, "mail"))}
    monkeypatch.setattr(combat_nav, "marker", lambda *_: (640, 155))
    replay = field_after_combat(monkeypatch, panel(menu), other[interrupt])
    with pytest.raises(combat.Defeated if interrupt == "defeat" else Manual):
        combat.fight(replay.runner(), Practice(mode="basic"))
    assert replay.actions == [("press", 1020, 540, 65)]


def test_reward_pin_rechecks_after_camera_and_reverse_before_interacting(monkeypatch):
    field = panel(("菜单", 1188, 47, "menu"))
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    pins = iter([(640, 116)] * 4 + [(640, 547)] * 2 + [None])
    monkeypatch.setattr(combat_nav, "marker", lambda *a: next(pins))
    replay = Replay(*([field] * 6), end, field, end, end, offer())
    combat_nav.follow(replay.runner())
    assert replay.actions == [
        ("gesture", 225, 570, 225, 460, 480),
        ("gesture", 714, 219, 713, 478, 480),
        ("gesture", 225, 570, 225, 678, 360),
        ("tap", 757, 379),
    ]


def test_reward_pin_pc_steers_by_shoulder_and_uses_interact_once(monkeypatch):
    field = replace(panel(("菜单", 1188, 47, "menu")), pc=True)
    end = replace(panel(("菜单", 1188, 47, "menu"), ("F", 682, 374), ("领取奖励", 733, 374)), pc=True)
    pins = iter([(276, 199)] * 2 + [(535, 175)] * 2 + [(498, 130)] * 2)
    monkeypatch.setattr(combat_nav, "marker", lambda *a: next(pins))
    replay = Replay(*([field] * 6), end, end, offer())
    replay.is_pc = True
    replay.turn = lambda *args: replay.actions.append(("turn", *args))
    replay.walk = lambda *args: replay.actions.append(("walk", *args))
    replay.interact = lambda: replay.actions.append(("F",))
    combat_nav.follow(replay.runner())
    assert replay.actions == [
        ("turn", -4200, 0, 400),
        ("walk", 0, -110, 430),
        ("walk", -6, -110, 230),
        ("F",),
    ]


def test_pc_turn_tracks_pin_around_the_top_arc_then_slows_down(monkeypatch):
    field = replace(panel(("菜单", 1188, 47, "menu")), pc=True)
    end = replace(panel(("菜单", 1188, 47, "menu"), ("F", 682, 374), ("领取奖励", 733, 374)), pc=True)
    # PC positions from the rooftop: projected error grows until the camera
    # passes the edge of the map, then the pin starts moving inwards again.
    points = [(705, 120), (808, 132), (887, 151), (933, 166), (956, 174),
              (969, 180), (980, 186), (1009, 202), (997, 194), (938, 168),
              (825, 149), (701, 161), (602, 165), (596, 119)]
    pins = iter(p for p in points for _ in range(2))
    monkeypatch.setattr(combat_nav, "marker", lambda *a: next(pins))
    replay = Replay(*([field] * (2 * len(points))), end, end, offer())
    replay.is_pc = True
    replay.turn = lambda *args: replay.actions.append(("turn", *args))
    replay.walk = lambda *args: replay.actions.append(("walk", *args))
    replay.interact = lambda: replay.actions.append(("F",))
    combat_nav.follow(replay.runner())
    # The upper arc (y <= 160) uses smaller corrections. Only the side
    # segment calls for full turns before the marker returns towards centre.
    assert replay.actions[3:10] == [("turn", 4200, 0, 400)] * 7
    for action in replay.actions[:3] + replay.actions[10:12]:
        assert action[0] == "turn" and 0 < action[1] <= 3200 and action[2:] == (0, 400)
    assert [a[0] for a in replay.actions[12:]] == ["walk", "walk", "F"]


def test_reward_marker_never_steers_through_menu_gate_or_popup(monkeypatch):
    monkeypatch.setattr(combat_nav, "marker", lambda *a: (279, 194))
    for other in [
        ("邮件", 78, 248, "mail"),
        ("开启历练", 756, 379),
        ("确认购买", 740, 544),
    ]:
        view = panel(("菜单", 1188, 47, "menu"), other)
        assert combat_nav.waypoint(None, None, view) is None


def test_estate_collection_ends_on_cooldown_even_if_wallet_lags(tmp_path):
    book = Ledger("test", lambda *a, **k: None, tmp_path)
    row = book.preview("estate", screens.ESTATE, screens.income(board(False)).balances(), "", {})
    pending = book.save(row, "pending", "")
    replay = Replay(board(False), board(False))
    assert "已进入冷却" in estate.reconcile(replay.runner(), book, pending, collect=True)
    result = book.latest("estate")
    assert result["state"] == "complete" and "after" not in result and not replay.actions


def test_estate_cooldown_and_manual_mode(tmp_path):
    for frame, enabled, result in [
        (board(), False, "available"),
        (board(False), False, "empty"),
        (board(False), True, "empty"),
    ]:
        rp = Replay(frame, frame)
        assert estate.run(rp.runner(enabled), tmp_path)[0] == result
        assert not rp.actions
    frame = board()
    frame.hits.append(hit("是否购买", 300, 400))
    assert not screens.income(frame)


def test_estate_assist_is_an_independent_indicator():
    frame = board()
    frame.hits.append(hit("协助完成，可领取奖励", 1040, 129))
    assert screens.income(frame).ready == (324, 85)
    assert screens.overlay(frame)
    frame.hits.append(hit("领取奖励", 638, 484))
    assert not screens.income(frame)
    frame = board()
    frame.hits.append(hit("协助完成，可领取奖励", 639, 300))
    assert not screens.income(frame)


def test_income_only_from_wallet_difference(tmp_path):
    rp = Replay(board(), board(), board(), board(False), board(False))
    assert "32,453" in estate.run(rp.runner(), tmp_path)[1]
    assert rp.actions == [("tap", 324, 85)]
    latest = Ledger("test", None, tmp_path).latest("estate")
    assert latest["state"] == "complete"
    assert latest["after"]["coins"] - latest["before"]["coins"] == 1082


def earning(delta=0):
    view = board()
    view.hits.extend(
        [
            hit(f"{32_452 + delta:,}", 179, 119),
            hit("1,082", 353, 120),
            hit("+117/分钟", 123, 155),
            hit("+2/分钟", 342, 153),
        ]
    )
    return view


def test_income_prefers_the_hit_area_below_the_gold_label(tmp_path):
    rp = Replay(earning(), earning(1), earning(3), board(False), board(False))
    assert "32,453" in estate.run(rp.runner(), tmp_path)[1]
    assert rp.actions == [("tap", 301, 119)]


def test_estate_waits_for_menu_text_after_closing_sign_in(tmp_path):
    from tests.test_msa import mail_menu

    waiting = mail_menu()
    ready = mail_menu(hit("地产", 970, 414))
    rp = Replay(waiting, waiting, ready, ready, board(False), board(False))
    assert estate.run(rp.runner(), tmp_path)[0] == "empty"
    assert rp.actions == [("tap", 970, 414)]


def test_dropped_estate_tap_is_recovered_at_most_once(tmp_path, monkeypatch):
    now = datetime.now()
    monkeypatch.setattr(
        estate,
        "datetime",
        type("Clock", (datetime,), {"now": lambda: now + timedelta(seconds=20)}),
    )
    rp = Replay(
        earning(),  # wait for the assistance reminder to settle
        earning(),
        earning(),
        *(earning(i) for i in range(6)),
        board(False),
        board(False),
    )
    assert "1,082" in estate.run(rp.runner(), tmp_path)[1]
    assert rp.actions == [("tap", 301, 119)] * 2
    latest = Ledger("test", None, tmp_path).latest("estate")
    assert latest["state"] == "complete" and latest["attempt"] == 2


@pytest.mark.parametrize(
    "reason",
    [
        "review",
        "already",
        "old",
        "early",
        "stale",
        "decrease",
        "missing",
        "changed",
        "overlay",
    ],
)
def test_no_estate_retry_without_conclusive_evidence(tmp_path, reason):
    rp = Replay()
    book = Ledger("test", lambda *a, **k: None, tmp_path)
    row = book.preview(
        "estate", screens.ESTATE, screens.income(earning()).balances(), "", {}
    )
    row = book.save(row, "pending", "", attempt=2 if reason == "already" else 1)
    age = {"old": 300, "early": 1}.get(reason, 20)
    row["at"] = (datetime.now() - timedelta(seconds=age)).isoformat()
    frames = [earning(i if reason != "stale" else 0) for i in range(6)]
    if reason == "decrease":
        frames[3] = earning(0)
    if reason == "missing":
        frames[3] = board()
    if reason == "changed":
        frames[3] = board(False)
    if reason == "overlay":
        frames[3].hits.append(hit("确认", 618, 526))
    rp = Replay(*frames)
    book.latest = lambda _: row
    with pytest.raises(Manual, match="冷却"):
        estate.reconcile(rp.runner(), book, row, collect=reason != "review")
    assert not rp.actions


def old_harvest(tmp_path, age):
    import json

    book = Ledger("test", lambda *a, **k: None, tmp_path)
    row = book.preview(
        "estate", screens.ESTATE, screens.income(earning()).balances(), "", {}
    )
    row.update(state="pending", at=(datetime.now() - age).isoformat())
    with book.path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    return book, row


def test_late_estate_review_never_invents_a_deposit(tmp_path):
    book, row = old_harvest(tmp_path, timedelta(hours=2))
    rp = Replay(earning(), earning(2))
    assert "未核实" in estate.reconcile(rp.runner(), book, row)
    updated = book.latest("estate")
    assert updated["state"] == "expired" and "after" not in updated and not rp.actions


def test_yesterdays_interruption_does_not_lock_today(tmp_path):
    import json

    book, old = old_harvest(tmp_path, timedelta(days=1))
    rp = Replay(earning(), earning(1), earning(2), earning(4), board(False), board(False))
    assert "32,453" in estate.run(rp.runner(), tmp_path)[1]
    assert rp.actions == [("tap", 301, 119)]
    assert any(
        e["state"] == "expired" and e["id"] == old["id"]
        for e in map(json.loads, book.path.read_text("utf-8").splitlines())
    )
    current = book.latest("estate")
    assert current["state"] == "complete" and current["id"] != old["id"]


def test_aged_estate_interruption_still_needs_new_harvest_proof(tmp_path):
    book, row = old_harvest(tmp_path, timedelta(days=1))
    rp = Replay(*([board()] * 9))
    with pytest.raises(Manual, match="收益冷却"):
        estate.run(rp.runner(), tmp_path)
    assert not rp.actions and book.latest("estate") == row


def test_both_refills_are_preview_only():
    def page(choice):
        return panel(
            ("选择精力补充方式", 375, 200),
            (choice, 640, 399),
            ("取消", 495, 544),
            ("确认", 782, 544),
            ("115/240", 1050, 40),
            ("6", 580, 343),
            ("62", 700, 343),
        )

    directory = SimpleNamespace(
        scene="training",
        size=(1280, 720),
        hits=[hit("115/240", 1000, 39)],
        refill_plus=(1049, 41),
        dark=False,
        guard="",
    )
    first = page("消耗1稳定剂补充60精力")
    second = page("消耗60反应釜晶体补充60精力")
    assert (
        "稳定剂 6" in identify(first).amount and "反应釜晶体" in identify(second).amount
    )
    assert identify(first).mode == "manual"
    directory.find = lambda *a, **k: []
    replay = Replay(directory, directory, first, first, second, second, directory)
    assert "已取消" in combat_nav.refill(replay.runner())
    assert replay.actions == [("tap", 1049, 41), ("tap", 700, 281), ("tap", 495, 544)]


def test_single_choice_never_switches_or_reissues(monkeypatch, tmp_path):
    settings = Practice(mode="basic", reward="single", reserve=90)
    book = Ledger("test", lambda *a, **k: None, tmp_path)
    rp = Replay()
    runner = rp.runner()
    monkeypatch.setattr(
        rewards, "inspect", lambda _: rewards.Offer("single", "121/240", (782, 544))
    )
    row = book.preview(
        "battle", screens.BATTLE, {"have": "120/240"}, "", asdict(settings), replay=True
    )
    row = book.save(row, "verified", "10/10", progress="10/10")
    pending = rewards.submit(runner, book, row, settings)
    assert pending["before"]["cost"] == 30
    assert pending["before"]["have"] == "121/240"
    with pytest.raises(Manual):
        rewards.submit(runner, book, row, settings)
    assert rp.actions == [("tap", 782, 544)]


def test_only_verified_exit_not_retry(monkeypatch, tmp_path):
    book = Ledger("test", lambda *a, **k: None, tmp_path)
    view = panel(
        ("历练成功", 639, 190),
        ("获得", 639, 226),
        ("再来一次", 851, 663),
        ("退出历练", 427, 663),
    )
    rp = Replay(view, view)
    row = book.preview(
        "battle", screens.BATTLE, {"have": "121/240", "cost": 30}, "", {}, replay=True
    )
    row = book.save(row, "pending", "", claim="single", progress="10/10")
    monkeypatch.setattr(rewards, "quantities", lambda *args: {"盎司": 1600})
    row = rewards.finish(rp.runner(), book, row)
    assert row["receipt"] and rp.actions == [("tap", 427, 663)]
    v = stage()
    v.hits[-1] = hit("91/240+", 1055, 40)
    rp = Replay(v, v)
    assert combat.reconcile(rp.runner(), book, row) == "91/240"
    assert not rp.actions and book.latest("battle")["matched"]


@pytest.mark.parametrize(
    "settings, intent",
    [
        (None, "fight_single"),
        (Practice(), "fight_single"),
        (Practice(mode="basic"), None),
        (Practice(mode="skills", reward="double"), "fight_single"),
        (Practice(mode="skills", reward="double", reserve=190), "fight_double"),
        (Practice(mode="burst", rounds=9), "fight_single"),
    ],
)
def test_queue_requires_explicit_settings_before_enter(settings, intent):
    replay = Replay()
    with pytest.raises(ValueError):
        replay.runner().run(["mail", "battle"], battle=settings, intent=intent)
    assert not replay.actions


@pytest.mark.parametrize(
    "balances,reserve,requested,expected",
    [
        ([121, 61, 1], 0, 2, 2),
        ([121, 61], 10, 5, 2),
        ([59], 0, 4, 1),
        ([180, 120, 60, 0], 0, 8, 4),
        ([150, 90, 30], 30, 8, 3),
    ],
)
def test_queue_reenters_only_after_verified_balance(
    monkeypatch, balances, reserve, requested, expected
):
    replay = Replay(stage())
    rounds = []

    def once(runner, settings, root):
        assert runner.task == "battle"
        runner.round_cost = 60
        rounds.append(runner.round_number)
        return "已核账", f"{balances[len(rounds) - 1]}/240"

    monkeypatch.setattr(combat, "once", once)
    config = Practice(mode="burst", reward="double", reserve=reserve, rounds=requested)
    assert (
        replay.runner().run(["battle"], battle=config, intent="fight_double") == "done"
    )
    assert rounds == list(range(1, expected + 1))
    assert not replay.actions


def test_queue_failure_does_not_retry_or_continue(monkeypatch):
    replay = Replay(stage())
    rounds = []

    def once(runner, settings, root):
        rounds.append(runner.round_number)
        if runner.round_number == 2:
            raise Manual("核账失败")
        runner.round_cost = 30
        return "已核账", "150/240"

    monkeypatch.setattr(combat, "once", once)
    assert (
        replay.runner().run(
            ["battle"], battle=Practice(mode="basic", rounds=4), intent="fight_single"
        )
        == "manual"
    )
    assert rounds == [1, 2]
    assert not replay.actions


def test_estate_handoff_to_combat_goes_straight_to_guide(monkeypatch, tmp_path):
    city = panel(("菜单", 1188, 47, "menu"))
    menu = panel(("邮件", 500, 531, "mail"), ("待办事项", 304, 315))
    # Enter on the estate page. The task finds income on cooldown and closes
    # the page before starting the battle. No category sweep is needed.
    guide = panel(
        ("待办事项", 150, 30),
        ("历练", 149, 55),
        ("城中漫游", 172, 114),
        ("历练", 412, 114),
        ("作战范式", 651, 114),
        ("195/240+", 985, 40),
        ("日常筹备", 135, 267),
        ("潜质探索", 135, 348),
        ("行装整顿", 135, 429),
    )
    # Estate exit, return-home, guide navigation and the final pre-tap check.
    replay = Replay(*([board(False)] * 5 + [city] * 4 + [menu] * 2 + [guide]))
    runner = replay.runner()
    monkeypatch.setattr("msa.pipeline.runtime.USER", tmp_path)

    def transition(active, settings, root):
        assert active.task == "battle" and active.round_number == 1
        assert combat_nav.training(active).scene == "training"
        active.round_cost = 30
        return "已核账", "60/240"

    monkeypatch.setattr(combat, "once", transition)
    assert (
        runner.run(
            ["estate", "battle"], battle=Practice(mode="basic"), intent="fight_single"
        )
        == "done"
    )
    assert replay.actions == [("tap", 1185, 42), ("tap", 1188, 47), ("tap", 304, 315)]


def test_no_extra_round_after_stop(monkeypatch):
    replay = Replay(stage())
    runner = replay.runner()

    def stop_if_completed(seconds):
        if runner.round_number:
            raise InterruptedError

    completed = []

    def once(active, settings, root):
        completed.append(active.round_number)
        active.round_cost = 30
        return "核账通过", "100/240"

    runner.wait = stop_if_completed
    monkeypatch.setattr(combat, "once", once)
    with pytest.raises(InterruptedError):
        runner.run(
            ["battle"], battle=Practice(mode="skills", rounds=2), intent="fight_single"
        )
    assert completed == [1]


def defeat_page():
    return panel(
        ("战斗失败", 638, 190),
        ("提示", 640, 247),
        ("角色阅历", 401, 518),
        ("动机", 560, 518),
        ("演绎", 717, 518),
        ("手法", 876, 518),
        ("复苏", 640, 663),
        ("60ms", 256, 702),
    )


def test_only_free_end_screen_can_leave():
    view = defeat_page()
    assert identify(view).key == "battle_defeat" and screens.defeat(view).point == (
        640,
        663,
    )
    for text in ["消耗晶体", "10", "确认", "购买", "取消", "使用道具"]:
        changed = defeat_page()
        changed.hits.append(hit(text, 640, 525))
        assert not screens.defeat(changed)
        replay = Replay(changed)
        with pytest.raises(Manual):
            combat_nav.stable_tap(replay.runner(), view, screens.defeat, "复苏")
        assert not replay.actions


def test_defeat_reconciles_does_not_reenter(monkeypatch, tmp_path):
    gate = stage()
    gate.unlocked_tier = 1
    city = panel(("菜单", 1188, 47, "menu"))
    replay = Replay(gate, gate, gate, defeat_page(), defeat_page(), city, gate, gate)

    def lose(*args):
        raise combat.Defeated("失败")

    monkeypatch.setattr(combat, "fight", lose)
    monkeypatch.setattr(combat_nav, "training", lambda runner: None)
    result, message = combat.run_battles(
        replay.runner(), Practice(mode="skills", rounds=3), tmp_path
    )
    assert result == "failed" and "未领奖" in message
    assert replay.actions == [("tap", 1038, 663), ("tap", 640, 663)]
    row = Ledger("test", None, tmp_path).latest("battle")
    assert (
        row["state"] == "failed"
        and row["defeated"]
        and not row.get("matched")
        and not row.get("claim")
    )


def test_insufficient_preflight_skips_travel(monkeypatch, tmp_path):
    guide = panel(
        ("待办事项", 150, 30),
        ("历练", 149, 55),
        ("城中漫游", 172, 114),
        ("历练", 412, 114),
        ("作战范式", 651, 114),
        ("20/240+", 985, 40),
        ("日常筹备", 135, 267),
        ("潜质探索", 135, 348),
        ("行装整顿", 135, 429),
    )
    replay = Replay(guide, guide, guide)
    result, reason = combat.run_battles(
        replay.runner(), Practice(mode="skills", reward="auto"), tmp_path
    )
    assert result == "limited" and "未前往" in reason and not replay.actions


def test_close_difficulty_only_if_reconfirmed():
    gate = stage()
    gate.hits.append(hit("退出", 1185, 42, "close"))
    city = panel(("菜单", 1188, 47, "menu"))
    for other in (gate, city):
        replay = Replay(gate, other, city)
        r = replay.runner()
        r.battle_tier = "一阶"
        if other is gate:
            combat_nav.close_difficulty(r)
            assert replay.actions == [("tap", 1185, 42)]
        else:
            with pytest.raises(Manual):
                combat_nav.close_difficulty(r)
            assert not replay.actions


def test_free_check_can_leave_a_verified_difficulty_without_entering():
    gate = stage()
    gate.hits.append(hit("退出", 1185, 42, "close"))
    home = panel(("菜单", 1188, 47, "menu"))
    replay = Replay(gate, gate, gate, home)
    runner = replay.runner()
    runner.task = "enter"
    assert runner.enter("mail")[0] == "done"
    assert replay.actions == [("tap", 1185, 42)]
    direct = Replay(gate)
    runner = direct.runner()
    runner.task = "enter"
    assert runner.enter("battle")[0] == "done"
    assert not direct.actions


@pytest.mark.parametrize("risk", ["confirmation", "wrong_close", "bad_price", "map"])
def test_daily_never_dismisses_an_unverified_entrance(risk):
    gate = stage()
    gate.hits.append(hit("退出", 1130 if risk == "wrong_close" else 1185, 42, "close"))
    if risk == "confirmation":
        gate.hits.append(hit("确认", 782, 544))
    if risk == "bad_price":
        gate.hits[5] = hit("消耗：60", 1039, 617)
    if risk == "map":
        gate = panel(
            ("燃烧实验", 876, 42),
            ("可获得奖励：", 853, 483),
            ("消耗精力：30", 1001, 607),
            ("快速移动", 1002, 663),
        )
    replay = Replay(gate, gate, gate)
    assert replay.runner().run(["mail"]) == "manual"
    assert not replay.actions


def _stub_daily_result(monkeypatch, run_daily):
    """Isolate handoff tests at the registered action, without production test hooks."""
    from msa.pipeline import build_default_registry
    from msa.pipeline.actions import set_next
    from msa.pipeline.routes import TASK_DONE_NODES

    def action(session, context, argv, params):
        task = session.current_task
        session.scratch[f"{task}.result"] = run_daily(task)
        set_next(context, argv.node_name, [TASK_DONE_NODES[task]])
        return True

    from copy import copy

    registry = copy(build_default_registry())
    registry.actions = {**registry.actions, "Daily_ReturnHome": action}
    monkeypatch.setattr("msa.pipeline.build_default_registry", lambda: registry)


def test_failed_check_keeps_manual_result_but_continues_other_dailies(monkeypatch):
    menu = panel(("城中大事", 532, 522, "events"))
    replay = Replay(*([menu] * 4))
    runner = replay.runner()
    events = []
    runner.emit = lambda k, **kw: events.append((k, kw))
    ran = []

    def run_daily(task):
        ran.append(task)
        if task == "mail":
            raise Manual("找不到邮箱")
        return "done", "已检查"

    _stub_daily_result(monkeypatch, run_daily)
    assert runner.run(["mail", "sign"]) == "manual"
    assert ran == ["mail", "sign"] and not replay.actions
    assert [
        (e["task"], e["status"])
        for k, e in events
        if k == "task" and e["status"] != "running"
    ] == [("enter", "done"), ("mail", "manual"), ("sign", "done")]


@pytest.mark.parametrize("submitted", [False, True])
def test_confirmed_battle_after_daily_requires_clean_handoff(monkeypatch, submitted):
    home = panel(("菜单", 1188, 47, "menu"))
    replay = Replay(*([home] * 4))
    runner = replay.runner()
    calls = []

    def run_daily(task):
        assert task == "estate"
        runner.claim_started = submitted
        raise Manual("未读到地产")

    def battle(r, settings, root):
        calls.append(settings)
        r.round_cost = 30
        return "已完成", "90/240"

    _stub_daily_result(monkeypatch, run_daily)
    monkeypatch.setattr(combat, "once", battle)
    settings = Practice(mode="basic", tier=2, rounds=1, cap=30)
    assert (
        runner.run(["estate", "battle"], battle=settings, intent="fight_single")
        == "manual"
    )
    assert calls == ([] if submitted else [settings])
    assert not replay.actions


@pytest.mark.parametrize("risk", ["submitted", "moved", "dialog", "foreign"])
def test_daily_recovery_requires_unchanged_safe_page(monkeypatch, risk):
    home = panel(("菜单", 1188, 47, "menu"))
    other = {
        "submitted": home,
        "moved": panel(("菜单", 1070, 40, "menu")),
        "dialog": offer(),
        "foreign": stage(),
    }[risk]
    # A single displaced frame now clears the candidate. Keep moving for
    # the entire observation window to test the persistent instability case.
    replay = Replay(home, home, other, *([home, other] * 2 if risk == "moved" else []))
    runner = replay.runner()
    ran = []

    def run_daily(task):
        ran.append(task)
        runner.claim_started = risk == "submitted"
        raise Manual("需要核对")

    _stub_daily_result(monkeypatch, run_daily)
    assert runner.run(["mail", "sign"]) == "manual"
    assert ran == ["mail"] and not replay.actions


def test_daily_handoff_waits_out_a_moving_menu_before_continuing(monkeypatch):
    home = panel(("菜单", 1188, 47, "menu"))
    moved = panel(("菜单", 1070, 40, "menu"))
    recovered = panel(("菜单", 1191, 47, "menu"))
    replay = Replay(home, home, moved, home, recovered)
    runner = replay.runner()
    ran = []

    def run_daily(task):
        ran.append(task)
        if task == "mail":
            raise Manual("需要核对")
        return "done", "已完成"

    _stub_daily_result(monkeypatch, run_daily)
    assert runner.run(["mail", "sign"]) == "manual"
    assert ran == ["mail", "sign"] and not replay.actions


def test_small_hud_requires_matching_fraction_never_fabricates_victory(monkeypatch):
    small = Image.new("RGB", (854, 480))
    im = Viewport.detect(small).image(small)
    assert not combat.small_goal(None, Image.new("RGB", screens.BASE), "", None)
    outputs = {32: "6/7", 28: ""}
    monkeypatch.setattr(combat, "line", lambda v, crop, box: outputs[crop.width])
    for bad in ("击败所有敌人：110", "击败所有敌人：07", "击败所有政人：67"):
        assert combat.small_goal(None, im, bad, None) is None
    assert combat.small_goal(None, im, "击败所有敌人：67", None).groups() == ("6", "7")
    for mismatch in ("", "67", "617", "0/7", "6/17", "6/7次"):
        outputs[32] = mismatch
        assert combat.small_goal(None, im, "击败所有敌人：67", None) is None
    for goal in ("7/7", "1/1", "0/10", "6/5", "6/0"):
        outputs[32] = goal
        text = "击败所有敌人：" + goal.replace("/", "")
        assert combat.small_goal(None, im, text, None) is None
    outputs[28] = "6/7"
    assert combat.small_goal(None, im, "击败所有敌人：67", None)


def test_fading_objective_requires_prior_total_full_title_and_numeric_slashes(
    monkeypatch,
):
    small = Image.new("RGB", (854, 480))
    im = Viewport.detect(small).image(small)
    outputs = ["7/7", "击败所有敌人：7/7"]

    def read(v, crop, box, *, threshold=0.85):
        if box[0]:
            assert threshold >= 0.95
            return outputs[0]
        return outputs[1]

    monkeypatch.setattr(combat, "line", read)
    text = "击败所有敌人：77"
    assert combat.fading_finish(None, im, text, 7)
    assert combat.fading_finish(None, im, "击败所有敌人：717", 7)
    assert not combat.fading_finish(None, im, "击败所有敌人：67", 7)
    assert not combat.fading_finish(None, im, "击败所有政人：77", 7)
    for total in (0, 1, 6, 10, 17):
        assert not combat.fading_finish(None, im, text, total)
    for bad in ("77", "6/7", "7/17", "717", ""):
        outputs[:] = [bad, "击败所有敌人：7/7"]
        assert not combat.fading_finish(None, im, text, 7)
        outputs[:] = ["7/7", "击败所有敌人：" + bad]
        assert not combat.fading_finish(None, im, text, 7)


def test_stable_meter_needs_slash_and_can_only_reconfirm_known_progress():
    small = Image.new("RGB", (854, 480))
    im = Viewport.detect(small).image(small)
    text = "击败所有敌人：67"
    assert not combat.same_meter(im, text, text, 6, 7)
    ImageDraw.Draw(im).line((233, 219, 228, 234), fill="white", width=2)
    assert combat.same_meter(im, text, text, 6, 7)
    assert not combat.same_meter(im, text, "击败所有敌人：07", 6, 7)
    assert not combat.same_meter(im, text, text, 5, 7)
    assert not combat.same_meter(im, text, text, 6, 8)
    assert not combat.same_meter(im, text, text, -1, 0)
    end = "击败所有敌人：77"
    assert not combat.same_meter(im, end, end, 7, 7)
    im.paste("black", (224, 219, 238, 226))
    assert not combat.same_meter(im, text, text, 6, 7)
    im.paste("white", (224, 219, 238, 236))
    assert not combat.same_meter(im, text, text, 6, 7)


@pytest.mark.parametrize("size", [screens.BASE, (960, 540)])
def test_android_five_digit_life_requires_matching_crops(monkeypatch, size):
    source = Image.new("RGB", size)
    im = Viewport.detect(source).image(source)
    values = {600: "12345/14500", 604: "12345/14500"}
    monkeypatch.setattr(combat, "line", lambda v, im, box: values.get(box[0], ""))
    assert combat.health_text(None, im, False) == "12345/14500"
    values.clear()
    values[600] = "4070/40701"
    assert not combat.health_text(None, im, False)


@pytest.mark.parametrize("name,boss", [("永恒与瞬息", "生与死"), ("告别与焚毁", "灰姑娘")])
def test_android_weekly_goal_matches_the_selected_stage(monkeypatch, name, boss):
    im = Image.new("RGB", screens.BASE)
    view = panel(("", 91, 50, "battle_exit"), ("", 1020, 540, "battle_attack"))
    monkeypatch.setattr(combat, "local_view", lambda *args: view)
    values = {96: f"击败“{boss}”", 582: "09:31.58", 600: "3257/4070"}
    monkeypatch.setattr(combat, "line", lambda v, im, box: values.get(box[0], ""))
    assert combat.scan(None, im, weekly=True, stage=name) == combat.Hud(
        0, 571, (1020, 540), "3257/4070", 1
    )
    other = "告别与焚毁" if name == "永恒与瞬息" else "永恒与瞬息"
    assert combat.scan(None, im, weekly=True, stage=other) is None


@pytest.mark.parametrize("wide,tight,expected", [
    ("5780/9028", "5780/9028", "5780/9028"),
    ("5780/90281", "5780/9028", "5780/90281"),
    ("5780/9028", "5780/9027", ""),
    ("5780/9027", "5780/9027", ""),
    ("", "", ""),
])
def test_android_health_rechecks_a_shared_right_border(monkeypatch, wide, tight, expected):
    image = Image.new("RGB", screens.BASE)
    values = {676: "5780/90281", 679: wide, 672: tight}
    monkeypatch.setattr(combat, "line", lambda _, im, box: values[box[2]])
    assert combat.health_text(None, image, False) == expected


def test_life_skips_impossible_values_and_recovers_from_scaled_border(monkeypatch):
    im = Image.new("RGB", screens.BASE)
    values = {600: "4070/4010", 604: "4070/4070"}
    monkeypatch.setattr(combat, "line", lambda v, im, box: values.get(box[0], ""))
    assert combat.health_text(None, im, False) == "4070/4070"
    small = Image.new("RGB", (960, 540))
    im = Viewport.detect(small).image(small)
    values.update({610: "4070/4080", 602: "4070/40701"})
    assert not combat.health_text(None, im, True)
    values[609] = "4070/4070"
    assert combat.health_text(None, im, True) == "4070/4070"
    values.clear()
    values[609] = "0/4070"
    assert combat.health_text(None, im, True) == "0/4070"


def test_alternate_hud_needs_all_markers_and_health(monkeypatch):
    # Compact synthetic masks, no game art. The alternate path still needs all
    # panels, a numeric life bar, an objective and a running battle clock.
    import numpy as np

    a = np.zeros((720, 1280, 3), dtype=np.uint8)
    for (x, y, side), cells in [
        ((91, 50, 8), [0, 24, 21, 24, 21, 17, 64, 40, 1, 21, 64, 39, 0, 0, 39, 11]),
        (
            (1143, 456, 16),
            [27, 55, 66, 27, 70, 0, 222, 69, 46, 26, 185, 46, 0, 71, 82, 0],
        ),
        (
            (1143, 611, 16),
            [2, 28, 62, 84, 7, 46, 157, 94, 6, 117, 57, 0, 56, 60, 55, 8],
        ),
        (
            (1020, 540, 20),
            [15, 0, 43, 108, 44, 23, 127, 49, 43, 152, 15, 0, 106, 43, 42, 18],
        ),
    ]:
        for k, n in enumerate(cells):
            for i in range(n):
                a[
                    y + (k // 4 - 2) * side + i // side,
                    x + (k % 4 - 2) * side + i % side,
                ] = (218, 196, 136) if x == 91 else (255, 255, 255)
    im = Image.fromarray(a)
    assert combat.alternate_controls(im)
    # A nonstandard character attack glyph with exit, shield and dash still counts.
    alt_arr = a.copy()
    alt_arr[500:580, 980:1060] = 0
    alt_arr[520:560, 1000:1040] = 255
    assert combat.alternate_controls(Image.fromarray(alt_arr))
    for x, y in [(91, 50), (1143, 456), (1143, 611), (1020, 540)]:
        masked = im.copy()
        masked.paste("black", (x - 40, y - 40, x + 40, y + 40))
        assert not combat.alternate_controls(masked)
    assert not combat.alternate_controls(Image.new("RGB", screens.BASE, "white"))
    monkeypatch.setattr(combat, "local_view", lambda *a: panel())
    values = {96: "击败所有敌人：0/10", 582: "01:31.58", 600: "3257/4070"}
    monkeypatch.setattr(combat, "line", lambda v, im, box: values.get(box[0], ""))
    assert combat.scan(None, im) == combat.Hud(0, 91, (1020, 540), "3257/4070")
    for key in list(values):
        text = values.pop(key)
        assert combat.scan(None, im) is None
        values[key] = text
    values.update(
        {
            96: "击败所有敌人：27",
            93: "击败所有敌人：2/7",
            582: "01:31.58100",
            598: "01:31.58",
        }
    )
    assert combat.scan(None, im) == combat.Hud(2, 91, (1020, 540), "3257/4070", 7)
    values[85] = "击败所有敌人：0/7"
    assert combat.scan(None, im).kills == 2
    del values[85]
    for bad in ("击败所有敌人：7/7", "击败所有敌人：2/1", "击败所有敌人：27", ""):
        values[93] = bad
        assert combat.scan(None, im) is None
    values[96] = "击败所有敌人：110"
    values[93] = "击败所有敌人：1/1"
    assert combat.scan(None, im) is None
    values.update({96: "击败所有敌人：0/77", 93: "击败所有敌人：0/7", 214: "0/7"})
    assert combat.scan(None, im).total == 7
    for bad in ["7/7", "0/77", "0/1", ""]:
        values[214] = bad
        assert combat.scan(None, im) is None


def test_transition_is_wait_only():
    from msa.vision import transition_card

    im = Image.new("RGB", screens.BASE)
    draw = ImageDraw.Draw(im)
    for x in (325, 380, 475, 607, 790):
        draw.line((x, 265, x, 455), fill="white")
    assert not transition_card(im)
    draw.line((872, 265, 872, 455), fill="white")
    assert transition_card(im)
    page = panel()
    page.transition = True
    assert identify(page).key == "world_loading" and identify(page).mode == "wait"


def test_reward_steering_follows_live_marker_and_recovers_from_overshoot(monkeypatch):
    home = panel(("菜单", 1188, 47, "menu"))
    right = panel(("菜单", 1188, 47, "menu"), ("12m", 883, 267))
    center = panel(("菜单", 1188, 47, "menu"), ("12m", 688, 275))
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 755, 378))
    points = iter([(1079, 257)] * 2 + [(883, 241)] * 2 + [(688, 249)] * 2)
    monkeypatch.setattr(combat_nav, "marker", lambda *args: next(points))
    replay = Replay(home, home, right, right, center, center, end, end, offer())
    combat_nav.follow(replay.runner())
    a, b, walk, tap = replay.actions
    assert 735 < b[3] < a[3] < 870
    assert walk[:3] == ("gesture", 225, 570) and walk[3] > 225
    assert tap == ("tap", 755, 378)
    turn = combat_nav.RewardTurn()
    initial = turn.adjust(1079, 257)
    assert -initial < turn.adjust(196, 264) < 0


def test_same_stage_reconciles_at_local_gate_without_map(tmp_path):
    gate = panel(("菜单", 1188, 47, "menu"), ("开启历练", 756, 379))
    difficulty = stage()
    difficulty.unlocked_tier = 1
    replay = Replay(gate, gate, difficulty, difficulty, difficulty)
    runner = replay.runner()
    runner.task = "battle"
    runner.battle_tier = "一阶"
    book = Ledger("test", runner.emit, tmp_path)
    row = book.save(
        {
            "id": "local",
            "kind": "battle",
            "task": screens.BATTLE,
            "options": {},
            "before": {"have": "149/240", "cost": 30},
        },
        "verified",
        "结算",
        receipt=True,
        claim="single",
    )
    assert combat.return_to_balance(runner, book, row, same_stage=True) == "119/240"
    assert book.latest("battle")["matched"]
    runner.repeat_stage = True
    assert "实战锻炼一阶" in combat_nav.locate(runner)
    assert replay.actions == [("tap", 756, 379)]


def test_repeat_never_teleports_when_gate_has_changed():
    replay = Replay(stage())
    runner = replay.runner()
    runner.battle_name = "凶手的执意"
    runner.repeat_stage = True
    with pytest.raises(Manual, match="未重新传送"):
        combat_nav.locate(runner)
    assert not replay.actions


def test_objective_trims_trailing_background_glyph_only_with_three_way_agreement(
    monkeypatch,
):
    from PIL import Image

    frame = Image.new("RGB", (1280, 720))
    reads = {
        (96, 213, 264, 243): "击败所有敌人：0/1价",
        (85, 205, 278, 250): "击败所有敌人：0/1A",
        (96, 213, 250, 243): "击败所有敌人：0/1",
    }
    monkeypatch.setattr(combat, "line", lambda _v, _img, box: reads.get(box, ""))
    assert combat.objective(object(), frame, 0, 1) == (0, 1)

    # Trailing digits in wider ROI must never be truncated.
    reads[(85, 205, 278, 250)] = "击败所有敌人：0/10A"
    assert combat.objective(object(), frame, 0, 1) is None


def test_local_stage_waits_for_home_after_victory_transition():
    blank = View((1280, 720), [])
    gate = panel(("菜单", 1188, 47, "menu"), ("开启历练", 756, 379))
    difficulty = stage()
    difficulty.unlocked_tier = 1
    replay = Replay(blank, blank, gate, gate, gate, difficulty)
    runner = replay.runner()
    runner.battle_name = screens.DRILL
    runner.repeat_stage = True
    assert "实战锻炼一阶" in combat_nav.locate(runner)
    assert replay.actions == [("tap", 756, 379)]


@pytest.mark.parametrize("prompt", [True, False])
def test_pc_missed_final_count_requires_two_fresh_field_frames(monkeypatch, prompt):
    menu = ("菜单", 1188, 47, "menu")
    labels = [("F", 682, 374), ("领取奖励", 733, 374)] if prompt else []
    field = replace(panel(menu, *labels), pc=True)
    blank = replace(panel(), pc=True, dark=True)
    # After a black frame the full-screen classifier is debounced again.
    replay = field_after_combat(monkeypatch, field, blank, field, field, field)
    replay.is_pc = True
    replay.combat_action = lambda move, duration: replay.actions.append(move.name)
    monkeypatch.setattr(combat_nav, "marker", lambda *_: (530, 160))
    runner = replay.runner()
    combat.fight(runner, Practice(mode="basic"))
    assert runner.last_state.key == "battle_finished"
    assert replay.actions == ["普攻"]
    assert next(replay.frames, None) is None
