"""Offline battle settings, input safety, recovery and party switching."""

from dataclasses import asdict, replace

import pytest
from PIL import Image, ImageDraw

from msa import combat, screens
from msa.combat_hud import CINDER, CYNTHIA, DETECTIVE, Controls
from msa.flow import Manual, TaskOptions, plan
from msa.party import Party, reserves
from msa.practice import Practice
from msa.states import identify
from tests.combat_replay import Replay, hit, panel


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
