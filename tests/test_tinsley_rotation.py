"""Constructed replays for Tinsley's short-press loop.

Continuous live frames are still required before opening her capabilities in
the registry; these tests drive the strategy through a temporary verified spec.
"""

from dataclasses import replace
from types import SimpleNamespace

from msa import roles
from msa.combat_hud import TINSLEY, Controls
from msa.roles import SKILL, ULTIMATE
from msa.rotation import BASIC, WAIT, Rotation


def enable_android(monkeypatch):
    spec = roles.RoleSpec(TINSLEY, "tinsley", .4, ((roles.ANDROID, roles.FULL),))
    monkeypatch.setitem(roles.BY_NAME, TINSLEY, spec)
    return spec


def play(rotation, controls, t, seconds=None, **kwargs):
    seconds = 180 - int(t) if seconds is None else seconds
    move = rotation.choose(controls, t, seconds, **kwargs)
    if move != WAIT:
        rotation.sent(move, controls, t, seconds)
    return move


def enter_gun(rotation, t=0.0):
    """Axe full -> two confirmation frames -> short skill switch -> first shot."""
    full = Controls(TINSLEY, form="axe", steel=3, heavy=True, skill=True)
    assert play(rotation, full, t) == BASIC
    assert play(rotation, full, t + .2) == WAIT
    assert play(rotation, full, t + .4).name == "技能"
    gun = replace(full, form="gun")
    first = play(rotation, gun, t + .6)
    assert first.name == "普攻"
    return gun, t + .6


def test_tinsley_empty_to_full_switch_burst_heavy_and_ultimate(monkeypatch):
    enable_android(monkeypatch)
    r = Rotation("skills")
    axe = lambda steel, heavy=False, **kw: Controls(
        TINSLEY, form="axe", steel=steel, heavy=heavy, skill=True, **kw
    )
    assert play(r, axe(0), 0) == BASIC
    assert play(r, axe(1), .3) == BASIC
    assert play(r, axe(2), .6) == BASIC
    assert play(r, axe(3, heavy=True), .9) == WAIT
    assert play(r, axe(3, heavy=True), 1.1).point == SKILL
    gun = lambda steel, heavy=False, **kw: replace(
        axe(steel, heavy), form="gun", **kw
    )
    first = play(r, gun(3, heavy=True), 1.3)
    assert first.name == "普攻" and not first.hold
    assert play(r, gun(2, heavy=True), 1.5).name == "普攻"
    assert play(r, gun(1, heavy=True), 1.7).name == "普攻"
    heavy = play(r, gun(0, heavy=True), 1.9)
    assert heavy.name == "普攻" and "重弹" in heavy.reason
    assert play(r, gun(0), 2.1) == WAIT
    # Stacks are unreadable: completing this burst is the candidate moment.
    assert play(r, gun(0, ultimate=True), 2.2) == WAIT
    ult = play(r, gun(0, ultimate=True), 2.4)
    assert ult.point == ULTIMATE and not ult.hold


def test_tinsley_ultimate_never_steals_a_usable_heavy_or_steel_shot(monkeypatch):
    enable_android(monkeypatch)
    r = Rotation("party")
    gun, t = enter_gun(r)
    ready = lambda steel, heavy, **kw: replace(
        gun, steel=steel, heavy=heavy, ultimate=True, stacks=12, target="甲", **kw
    )
    assert play(r, ready(2, True), t + .2).name == "普攻"
    assert play(r, ready(1, True), t + .4).name == "普攻"
    # Steel depleted, heavy remains: the confirmed heavy shot goes first.
    heavy = play(r, ready(0, True), t + .6)
    assert heavy.name == "普攻" and "重弹" in heavy.reason
    # The marker change confirms the heavy shot; the next frame is still
    # waiting for the shot feedback before the ultimate may fire.
    assert play(r, ready(0, False), t + .8) == WAIT
    # Readable low stacks still hold the ultimate after the burst is complete.
    low = replace(ready(0, False), stacks=0)
    assert play(r, low, t + 1.0).name != "绝技"
    # Stacks unreadable again: burst completion is the fallback moment.
    unknown = replace(ready(0, False), stacks=None)
    assert play(r, unknown, t + 1.2).point == ULTIMATE


def test_tinsley_stacks_need_two_frames_on_the_same_target(monkeypatch):
    enable_android(monkeypatch)
    r = Rotation("party")
    gun, t = enter_gun(r)
    base = replace(gun, steel=0, heavy=False, ultimate=True, stacks=11, target="甲")
    assert play(r, base, t + .2, kills=1) == WAIT  # shot feedback confirmed
    assert play(r, base, t + .4, kills=1).name != "绝技"
    # 11 stacks never authorize the ultimate.
    assert play(r, base, t + .6, kills=1).name != "绝技"
    high = replace(base, stacks=12)
    assert play(r, high, t + .8, kills=1).name != "绝技"
    assert play(r, high, t + 1.0, kills=1).point == ULTIMATE


def test_tinsley_target_and_wave_changes_discard_stack_record(monkeypatch):
    spec = enable_android(monkeypatch)
    tactics = roles.TinsleyTactics(spec)
    rot = SimpleNamespace(memo={}, kills=1)
    ready = Controls(
        TINSLEY, form="gun", steel=0, heavy=False, stacks=12, target="甲"
    )
    observe = lambda c, t: tactics.observe(rot, c, None, None, t, 100)
    allow = lambda c, t: tactics.allow_ultimate(rot, c, None, None, t, 100)
    observe(ready, 1)
    assert not allow(ready, 1)
    observe(ready, 2)
    assert allow(ready, 2)
    # Target switch discards the old record even though the number reads 12.
    other = replace(ready, target="乙")
    observe(other, 3)
    assert not allow(other, 3)
    observe(other, 4)
    assert allow(other, 4)
    # New wave discards it too, even when the target name is unchanged.
    rot.kills = 2
    observe(other, 5)
    assert not allow(other, 5)
    observe(other, 6)
    assert allow(other, 6)
    # Unreadable stacks fall back to burst completion only.
    unknown = replace(other, stacks=None)
    observe(unknown, 7)
    assert not allow(unknown, 7)
    rot.memo["t_burst_done"] = True
    assert allow(unknown, 7)
    # Unreadable or unspent ammo always vetoes, as does a pending shot.
    for ammo in (
        {"steel": 1, "heavy": False},
        {"steel": 0, "heavy": True},
        {"steel": None, "heavy": False},
    ):
        assert not allow(replace(other, **ammo), 8)
    rot.memo["t_shot_at"] = 9.0
    assert not allow(other, 9)


def test_tinsley_switch_timeout_blocks_rapid_skill_repeats(monkeypatch):
    enable_android(monkeypatch)
    r = Rotation("party")
    full = Controls(TINSLEY, form="axe", steel=3, heavy=True, skill=True)
    assert play(r, full, 0) == BASIC
    assert play(r, full, .2) == WAIT
    assert play(r, full, .4).name == "技能"
    # Pending window: wait, and never let a routine switch interrupt it.
    assert play(r, full, .6, switch=157) == WAIT
    assert play(r, full, 1.0, switch=157) == WAIT
    # Urgent switches still follow the party rule.
    assert play(r, full, 1.1, switch=157, urgent=True).name == "切换角色"

    r = Rotation("party")
    assert play(r, full, 0) == BASIC
    assert play(r, full, .2) == WAIT
    assert play(r, full, .4).name == "技能"
    assert play(r, full, 1.7) == WAIT  # time out the switch confirmation
    assert play(r, full, 1.9).name != "技能"
    assert play(r, full, 2.5).name != "技能"
    # Resource change clears the block; switching again needs two fresh frames.
    changed = replace(full, steel=2)
    assert play(r, changed, 2.7) == BASIC
    assert play(r, full, 2.9) == WAIT
    assert play(r, full, 3.1).point == SKILL


def test_tinsley_stuck_shot_markers_stop_chasing_until_they_move(monkeypatch):
    enable_android(monkeypatch)
    r = Rotation("skills")
    gun, t = enter_gun(r)
    # Marker unchanged: no second basic while inside the confirmation window.
    assert play(r, gun, t + .1) == WAIT
    assert play(r, gun, t + .3) == WAIT
    # Beyond the window: stop chasing and re-identify.
    stuck = play(r, gun, t + 1.3)
    assert stuck == WAIT and "停止追击" in r.last_wait
    assert play(r, gun, t + 1.5) == WAIT
    assert play(r, gun, t + 1.7) == WAIT
    # Once the marker changes, one new shot is allowed and then waits again.
    moved = replace(gun, steel=2)
    shot = play(r, moved, t + 1.9)
    assert shot.name == "普攻" and "钢弹" in shot.reason
    assert play(r, moved, t + 2.0) == WAIT


def test_unreadable_form_does_not_authorize_another_shot_or_switch(monkeypatch):
    enable_android(monkeypatch)
    r = Rotation("skills")
    gun, t = enter_gun(r)
    assert play(r, replace(gun, form=None), t + .1) == WAIT
    assert play(r, gun, t + .2) == WAIT
    assert play(r, replace(gun, steel=2), t + .3).name == "普攻"

    r = Rotation("skills")
    axe = replace(gun, form="axe")
    assert play(r, axe, 0) == BASIC
    assert play(r, axe, .2) == WAIT
    assert play(r, axe, .4).name == "技能"
    assert play(r, replace(axe, form=None), .5) == WAIT
    assert play(r, axe, .6) == WAIT
    assert play(r, axe, .8) == WAIT


def test_tinsley_basic_mode_only_short_basics_and_unknown_form_waits(monkeypatch):
    enable_android(monkeypatch)
    full = Controls(TINSLEY, form="axe", steel=3, heavy=True, skill=True, ultimate=True)
    r = Rotation("basic")
    for t in (0, .3, .6, .9, 1.2, 2):
        assert play(r, full, t) == BASIC
    r = Rotation("skills")
    assert play(r, full, 0) == BASIC
    unknown = replace(full, form=None)
    assert play(r, unknown, .3) == WAIT
    assert "形态" in r.last_wait


def test_tinsley_capabilities_closed_by_default():
    assert roles.tactics_for(
        Controls(TINSLEY, form="axe", steel=3, heavy=True, pc=False)
    ) is None
    assert roles.TACTICS[TINSLEY] is roles.TinsleyTactics
    spec = roles.RoleSpec(TINSLEY, "tinsley", .4, ((roles.PC, roles.FULL),))
    assert not spec.supports(roles.ANDROID, roles.RECOGNIZE)
    assert spec.supports(roles.PC, roles.SKILL_ACTION)
    assert roles.TinsleyTactics(spec).charge(
        Controls(TINSLEY, pc=True, attack_prompt=True, heat_full=True)
    ) is False
