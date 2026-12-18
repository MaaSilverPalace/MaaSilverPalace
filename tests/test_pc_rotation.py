"""PC-specific skill meters, roster numbers and end-of-fight transitions."""

from dataclasses import replace
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from msa import combat, party, pc, pc_ui
from msa import combat_hud as hud
from msa.combat_hud import CINDER, CYNTHIA, DETECTIVE, Controls
from msa.practice import Practice
from msa.rotation import BASIC, WAIT, Move, Rotation
from msa.vision import Hit, View


def frame(role, shift=0):
    a = np.zeros((720, 1280, 3), dtype=np.uint8)
    a[570:602, 1188 + shift : 1220 + shift] = 33
    for (y, x), fraction in np.ndenumerate(hud._PC_SKILLS[role][0]):
        for i in range(round(fraction * 16)):
            a[570 + y * 4 + i // 4, 1188 + shift + x * 4 + i % 4] = 255
    return a


def read(array):
    return hud.pc_controls(Image.fromarray(array))


def test_right_shifted_skill_under_fire_effects_excludes_dim_icons():
    a = frame(CINDER, shift=40)
    a[a == 255] = 201
    assert read(a).role == CINDER
    a[a == 201] = 129
    assert not read(a).role
    assert not read(np.full_like(a, 241)).role


def play(rotation, controls, t, seconds=140, **kwargs):
    move = rotation.choose(controls, t, seconds, **kwargs)
    if move != WAIT:
        rotation.sent(move, controls, t, seconds)
    return move


@pytest.mark.parametrize("shift", [0, 40])
def test_detective_reload_and_gravity_use_different_inputs(shift):
    a = frame(DETECTIVE, shift)
    a[641:648, 536:547] = 239
    d = read(a)
    assert d.role == DETECTIVE and d.rounds == 1 and d.reload_attack
    rotation = Rotation("party")
    assert play(rotation, d, 0) == BASIC
    heavy = play(rotation, d, 0.5)
    assert heavy.hold and heavy.name == "普攻长按"
    a[654:658, 535:729] = [220, 208, 244]
    assert not read(a).gravity_full
    a[654:658, 729:746] = [220, 208, 244]
    full = read(a)
    assert full.gravity_full and not full.reload_attack
    assert play(rotation, full, 3) == WAIT
    assert play(rotation, full, 3.4).name == "技能长按"
    a[640:649, 561:570] = 228
    assert read(a).rounds is None


def test_sugar_needs_a_full_cup_and_lit_mouse():
    a = frame(CYNTHIA)
    a[650:656, 817:821] = 234
    assert not read(a).attack_prompt
    a[651:657, 772:784] = [255, 182, 151]
    c = read(a)
    assert c.role == CYNTHIA and c.attack_prompt and c.fluff == 0
    r = Rotation("burst")
    assert play(r, c, 0) == BASIC
    assert play(r, c, 0.65).name == "普攻长按"
    a[657:664, 817:828] = 125
    assert not read(a).attack_prompt


def test_cynthia_followup_uses_meter_feedback_and_stops_on_interrupt():
    a = frame(CYNTHIA)
    c = read(a)
    r = Rotation("party")
    play(r, c, 0)
    assert play(r, c, 0.6).name == "技能"
    assert play(r, c, 1.9) == WAIT
    assert "第一次派生" in play(r, c, 2.4).reason
    a[654:658, 531:640] = [244, 170, 103]
    half = read(a)
    assert half.fluff == 1
    assert "第二次派生" in play(r, half, 4).reason
    a[654:658, 640:748] = [244, 170, 103]
    full = read(a)
    assert play(r, full, 5) == WAIT
    assert "强化技能" in play(r, full, 5.62).reason
    r.interrupt()
    assert play(r, half, 6) == BASIC
    assert not r.bounces


def test_pc_cinder_allows_lit_heavy_but_never_repeats_q_in_quench():
    a = frame(CINDER)
    a[613:647, 545:737] = [246, 149, 52]
    c = read(a)
    assert c.heat_full and not c.attack_prompt
    a[555:565, 1072:1083] = 245
    hot = read(a)
    assert hot.attack_prompt
    r = Rotation("party")
    ready = replace(c, ultimate=True)
    play(r, ready, 0)
    assert play(r, ready, 0.7).name == "绝技"
    assert play(r, hot, 3, 138) == WAIT
    assert play(r, hot, 3.5, 137, switch=2).name == "普攻长按"
    assert play(r, hot, 6, 135, switch=2) == BASIC
    for mode in ("basic", "skills"):
        r = Rotation(mode)
        play(r, hot, 0)
        assert not play(r, hot, 1).hold


def test_pc_wheel_recognizes_lead_and_rotates_past_unknown_roles(monkeypatch):
    a = np.zeros((720, 1280, 3), dtype=np.uint8)
    a[521:551, 117:147] = [220, 128, 50]
    a[525:535, 120:130] = 245
    assert not party.pc_reserves(Image.fromarray(a))
    for x, y in ((6, 3), (6, 6), (7, 8), (7, 10)):
        a[546 + y, 116 + x] = 195
    assert party.pc_reserves(Image.fromarray(a)) == (1,)
    team = party.Party(maximum=1000)
    device = pc.PCDevice.__new__(pc.PCDevice)
    device.channel = Mock()
    rotation = Rotation("party")
    for i, slot in enumerate((2, 3, 1, 2)):
        t = 12 * (i + 1)
        monkeypatch.setattr(party, "pc_reserves", lambda im, n=slot: (n,))
        assert not team.candidate(None, "900/1000", t - 0.4, pc=True)
        assert team.candidate(None, "900/1000", t, pc=True) == slot
        move = play(rotation, Controls(), t, switch=slot)
        assert move.slot == slot and move.point is None
        device.combat_action(move, 65)
        device.channel.hold.assert_called_with([ord(str(slot))], 65)
        team.sent(slot, t)
        assert team.next_slot == slot % 3 + 1
        team.observe("900/1000", t + 2)
    with pytest.raises(pc.DeviceError):
        device.combat_action(Move("切换角色", point=(1143, 157)), 65)


def test_no_input_when_pc_timer_fades_on_confirmed_last_kill(monkeypatch):
    now = [0.0]
    r = Mock(battle_name="实战锻炼", battle_tier="三阶")
    r.clock = lambda: now[0]
    r.wait = lambda n=0: now.__setitem__(0, now[0] + n)
    r.device.is_pc = True
    active = combat.Hud(9, 117, (640, 360), "4300/5375", 10)
    final = combat.Hud(10, total=10)
    scan = Mock(side_effect=[active, final, final])
    monkeypatch.setattr(combat, "scan", scan)
    combat.fight(r, Practice(mode="basic"))
    assert scan.call_count == 3
    assert r.report.call_args.args[0].key == "battle_finished"
    assert r.device.combat_action.call_count == 1


def test_f_key_requires_caption_and_keycap():
    image = Image.new("RGB", (1280, 720))
    view = View(image.size, [Hit("开启历练", (708, 367, 54, 15), 0.99)], pc=True)
    pc_ui.enrich(view, image)
    assert not any(h.text == "F" for h in view.hits)
    for x, y in (
        (2, 6),
        (2, 13),
        (8, 2),
        (15, 2),
        (20, 9),
        (9, 7),
        (9, 11),
        (9, 14),
        (14, 6),
        (13, 10),
    ):
        image.putpixel((619 + x, 365 + y), (210, 210, 210))
    pc_ui.enrich(view, image)
    assert sum(h.text == "F" for h in view.hits) == 1
    pc_ui.enrich(view, image)
    assert sum(h.text == "F" for h in view.hits) == 1
