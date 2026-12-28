"""Replay Cinderella's enhanced E independently of the normal flame gauge."""

from dataclasses import replace

import pytest

from msa import roles
from msa.combat_hud import CINDER, CYNTHIA, Controls
from msa.rotation import SKILL, WAIT, Rotation


PC = Controls(CINDER, pc=True, skill=True)


def play(rot, t, smoke=None, *, c=PC, seconds=None, **fields):
    frame = replace(c, smoke_ready=smoke, **fields)
    seconds = 180 - int(t) if seconds is None else seconds
    move = rot.choose(frame, t, seconds)
    if move != WAIT:
        rot.sent(move, frame, t, seconds)
    if move.name == "技能":
        assert move.point == SKILL and not move.hold
    return move.name


def quench(mode="adaptive", c=PC):
    rot = Rotation(mode)
    assert play(rot, 0, c=c, ultimate=True) == "等待"
    assert play(rot, .5, c=c, ultimate=True) == "绝技"
    return rot


def test_quench_requires_two_ready_frames_not_fuel_or_a_flicker():
    rot = quench()
    frames = (None, None, True, None, True, False, True, True)
    moves = [play(rot, 2 + i * .5, smoke, fuel_ready=True, ultimate=True)
             for i, smoke in enumerate(frames)]
    assert all(move in ("普攻", "等待") for move in moves[:-1])
    assert moves[-1] == "技能"


def test_a_pre_cast_reading_cannot_confirm_the_first_quench_frame():
    rot = Rotation("adaptive")
    assert play(rot, 0, True, ultimate=True) == "等待"
    assert play(rot, .5, True, ultimate=True) == "绝技"
    assert play(rot, 2, True) != "技能"
    assert play(rot, 2.5, True) == "技能"


def test_wolf_hunt_quench_survives_cut_in_and_does_not_repeat_before_meter_fades():
    # PC tier III wolf trial. Animation hid the HUD, then the bar stayed
    # bright for one more frame after the accepted E before the glyph dimmed.
    rot = Rotation("adaptive")
    assert play(rot, 14.6, ultimate=True, seconds=164) == "等待"
    assert play(rot, 15.25, ultimate=True, seconds=163) == "绝技"
    assert play(rot, 15.766, seconds=163) == "等待"
    rot.interrupt()
    moves = [play(rot, t, True, fuel_ready=True, seconds=s)
             for t, s in ((19.203, 162), (19.844, 162), (20.485, 161))]
    assert moves == ["等待", "技能", "等待"]
    assert play(rot, 21.094, c=Controls(), seconds=160) == "等待"
    assert play(rot, 21.766, c=Controls(), seconds=160) == "普攻"


def test_ready_sword_and_prompt_take_priority_over_smoke():
    rot = quench()
    hot = replace(PC, heat_full=True, attack_prompt=True)
    assert play(rot, 2, True, c=hot) == "等待"
    assert play(rot, 2.5, True, c=hot) == "普攻长按"
    assert play(rot, 4, True) == "技能"


def test_one_sweep_until_two_confirmed_spent_frames_even_after_interruption():
    rot = quench()
    assert play(rot, 2, True) != "技能"
    assert play(rot, 2.5, True) == "技能"
    rot.interrupt()
    # An obscured gauge is unknown. It cannot bridge the two spent readings.
    frames = (True, True, False, None, False, True, True, False, False, True, True)
    moves = [play(rot, 5 + i * .5, smoke) for i, smoke in enumerate(frames)]
    assert [i for i, move in enumerate(moves) if move == "技能"] == [10]


def test_new_ultimate_rearms_smoke_without_a_visible_spent_frame():
    rot = quench()
    assert play(rot, 2, True, ultimate=False) != "技能"
    assert play(rot, 2.5, True, ultimate=False) == "技能"
    assert play(rot, 15, ultimate=True) == "等待"
    assert play(rot, 15.5, ultimate=True) == "绝技"
    assert play(rot, 17, True) != "技能"
    assert play(rot, 17.5, True) == "技能"


def test_smoke_only_applies_inside_the_in_game_quench_window():
    rot = Rotation("adaptive")
    for t in (0, .5, 1):
        assert play(rot, t, True, fuel_ready=True) != "技能"
    rot = quench()
    # The cut-in pauses the battle countdown even though wall time advances.
    assert play(rot, 15, True, seconds=169) != "技能"
    assert play(rot, 15.5, True, seconds=168) == "技能"
    rot = quench()
    for t in (13, 13.5, 14):
        assert play(rot, t, True) != "技能"


def test_leaving_the_field_cancels_the_previous_quench():
    rot = quench()
    assert play(rot, 2, True) != "技能"
    for t in (2.5, 3):
        play(rot, t, c=Controls(CYNTHIA, pc=True))
    for t in (3.5, 4, 4.5):
        assert play(rot, t, True) != "技能"


@pytest.mark.parametrize("mode", ["adaptive", "party"])
@pytest.mark.parametrize("pc", [False, True])
def test_both_strategies_only_use_the_verified_pc_smoke_meter(mode, pc):
    c = replace(PC, pc=pc)
    rot = quench(mode, c)
    moves = [play(rot, t, True, c=c) for t in (2, 2.5, 3)]
    assert [i for i, move in enumerate(moves) if move == "技能"] == ([1] if pc else [])


def test_permission_to_cast_q_does_not_authorize_enhanced_e(monkeypatch):
    allowed = frozenset({roles.RECOGNIZE, roles.ULTIMATE_ACTION, roles.CHARGE})
    spec = replace(roles.spec(CINDER), capabilities=((roles.PC, allowed),))
    monkeypatch.setitem(roles.BY_NAME, CINDER, spec)
    rot = quench()
    for t in (2, 2.5, 3):
        assert play(rot, t, True) != "技能"
