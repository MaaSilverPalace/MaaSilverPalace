"""PC-specific skill meters, roster numbers and end-of-fight transitions."""

from dataclasses import replace
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image, ImageDraw

from msa import combat, party, pc, pc_hud, pc_ui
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
    assert play(rotation, d, 0) == WAIT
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
    assert play(r, c, 0) == WAIT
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


@pytest.mark.parametrize("shift,dx,dy", [(0, -3, 0), (40, 3, 1), (40, -2, -1)])
def test_cynthia_jump_identifies_a_shifting_icon_only_with_the_cup_and_bar(shift, dx, dy):
    a = frame(CYNTHIA, shift)
    x = 1188 + shift
    glyph = a[570:602, x:x+32].copy()
    a[570:602, x:x+32] = 0
    a[570+dy:602+dy, x+dx:x+dx+32] = glyph
    orange = (180, 88, 71)
    a[650:660, 521:531] = a[650:660, 748:758] = orange
    assert not read(a).role
    a[634:650, 769:791] = orange
    assert read(a).role == CYNTHIA
    a[570+dy:602+dy, x+dx:x+dx+32] = 90
    assert not read(a).role


def test_cynthia_full_flash_preserves_identity_only_with_cup_and_bright_skill():
    a = frame(CYNTHIA, 40)
    # A bright wash fills the negative space around E during the flash.
    glyph = a[570:602, 1228:1260]
    glyph[glyph == 33] = 220
    a[650:660, 521:531] = a[650:660, 748:758] = (253, 230, 193)
    a[654:658, 531:748] = (252, 184, 119)
    assert not read(a).role
    a[634:650, 769:791] = (180, 88, 71)
    assert read(a).role == CYNTHIA and read(a).fluff == 2
    a[654:658, 631:748] = 20
    assert not read(a).role
    a[654:658, 631:748] = (252, 184, 119)
    glyph[:] = 100
    assert not read(a).role


def test_cynthia_quarter_growth_without_fabricating_a_full_or_disjoint_meter():
    a = frame(CYNTHIA)
    charge = (244, 170, 103)
    a[654:658, 531:585] = charge
    quarter = read(a)
    assert quarter.fluff == .5
    a[654:658, 639:693] = charge
    assert read(a).fluff is None
    a[654:658, 585:639] = charge
    three_quarters = read(a)
    assert three_quarters.fluff == 1.5
    r = Rotation("adaptive")
    assert play(r, quarter, 0) == WAIT
    assert play(r, quarter, .3).name == "技能"
    assert "第一次派生" in play(r, quarter, 2.1).reason
    assert play(r, quarter, 3.6) == WAIT
    assert "第二次派生" in play(r, three_quarters, 3.9).reason


def test_pc_cynthia_uses_ready_ultimate_on_ground_and_avoids_airborne_q():
    lit = Controls(CYNTHIA, pc=True, skill=True, fluff=0, ultimate=True)
    ready = replace(lit, ultimate=False)
    r = Rotation("adaptive")
    assert play(r, lit, 0) == WAIT
    assert play(r, lit, .3).name == "绝技"
    r = Rotation("adaptive")
    assert play(r, ready, 0) == WAIT
    assert play(r, ready, .3).name == "技能"
    assert play(r, lit, 1.3) == WAIT
    assert "第一次派生" in play(r, lit, 2.1).reason
    assert play(r, lit, 3.7) == WAIT
    assert play(r, lit, 4.6) == WAIT
    assert play(r, lit, 5.4).name == "绝技"


def test_pc_cynthia_rechecks_delayed_second_bounce_before_ultimate():
    r = Rotation("adaptive")
    ready = Controls(CYNTHIA, pc=True, skill=True, fluff=0, ultimate=False)
    assert play(r, ready, 0) == WAIT
    assert play(r, ready, .3).name == "技能"
    lit = replace(ready, ultimate=True)
    assert "第一次派生" in play(r, lit, 2.1).reason
    lit = replace(lit, fluff=1)
    assert "第二次派生" in play(r, lit, 3.7).reason
    assert play(r, lit, 6.14) == WAIT
    lit = replace(lit, fluff=1.5)
    assert play(r, lit, 6.64) == WAIT
    assert play(r, lit, 7.01).name == "绝技"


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
    basic = Rotation("basic")
    assert play(basic, hot, 0) == play(basic, hot, 1) == BASIC


def test_adaptive_pc_cinder_sweep_rechecks_fuel_and_skill_after_animation():
    r = Rotation("adaptive")
    empty = frame(CINDER)
    ready = empty.copy()
    ready[649:656, 564:610] = [246, 149, 52]
    faded = ready.copy()
    faded[faded == 255] = 129
    shifted = frame(CINDER, shift=40)
    shifted[650:657, 566:612] = [246, 149, 52]
    assert not read(faded).role
    frames = (empty, ready, empty, ready, faded, ready, shifted)
    moves = [play(r, read(a), i * .5) for i, a in enumerate(frames)]
    assert [i for i, move in enumerate(moves) if move.name == "技能"] == [6]
    assert not any(move.hold for move in moves)


@pytest.mark.parametrize("mode", ["adaptive", "party"])
def test_adaptive_pc_cinder_full_heat_skips_sweep_and_rearms_only_after_heat_spent(mode):
    r = Rotation(mode)
    a = frame(CINDER)
    a[613:655, 545:737] = [246, 149, 52]
    full = replace(read(a), ultimate=True)
    assert full.fuel_ready and full.heat_full and not full.attack_prompt
    assert play(r, full, 0) == WAIT
    assert play(r, full, .5).name == "绝技"
    a[555:565, 1072:1083] = 245
    lit = read(a)
    a[555:565, 1072:1083] = 0
    a[557:567, 1075:1086] = 245
    moved = read(a)
    assert play(r, lit, 2, 139) == WAIT
    assert play(r, full, 2.5, 139) == BASIC
    assert play(r, lit, 3, 138) == WAIT
    assert play(r, moved, 3.5, 138, switch=2).name == "普攻长按"
    # A blinking prompt is not evidence that the previous attack spent heat.
    for i, c in enumerate((full, full, lit, moved)):
        assert play(r, c, 5 + i * .5, 136) == BASIC
    cold = read(frame(CINDER))
    assert play(r, cold, 7, 135) == play(r, cold, 7.5, 135) == BASIC
    assert play(r, lit, 8, 134) == WAIT
    assert play(r, moved, 8.5, 134).name == "普攻长按"
    emergency = play(r, moved, 10, 133, switch=2, urgent=True)
    if mode == "party":
        assert emergency.name == "切换角色" and emergency.slot == 2
    else:
        assert emergency == BASIC


def test_adaptive_fight_uses_current_character_and_configured_durations(monkeypatch):
    now = [0.]
    runner = Mock(battle_name="狼王的狩猎", battle_tier="三阶")
    runner.clock = lambda: now[0]
    runner.wait = lambda seconds=0: now.__setitem__(0, now[0] + seconds)
    runner.device.is_pc = True
    active = combat.Hud(0, 174, (640, 360), "8200/9028", 1)
    finished = combat.Hud(1, 170, (640, 360), "8200/9028", 1)
    # The rotation must recompute from the current character even at equal HP.
    hot = Controls(CINDER, pc=True, skill=True, heat_full=True, attack_prompt=True)
    full = Controls(DETECTIVE, pc=True, skill=True, gravity_full=True, rounds=4)
    unknown = Controls(pc=True)
    frames = [hot, hot, full, full, unknown, unknown]
    monkeypatch.setattr(hud, "pc_controls", Mock(side_effect=frames))
    monkeypatch.setattr(combat, "scan", Mock(side_effect=[active] * len(frames) + [finished, finished]))
    settings = Practice(mode="adaptive", burst_ms=900, hold_ms=80)
    combat.fight(runner, settings)
    assert [(move.name, ms) for (move, ms), _ in runner.device.combat_action.call_args_list] == [
        ("普攻长按", 900), ("技能长按", 900), ("普攻", 80),
    ]


@pytest.mark.parametrize("mode", ["adaptive", "basic"])
def test_unrecognized_pc_frames_keep_their_platform_during_fallback(mode):
    active = combat.Hud(0, 174, (640, 360), "8200/9028", 1)
    image = Image.new("RGB", (1280, 720))
    trace = []
    rotation = Rotation(mode, trace=trace)
    moves = []
    for t in (0., .5):
        sample = combat._CombatFrame(t, t, image, active, None, None)
        controls = combat._battle_controls(sample, mode, pc=True)
        moves.append(play(rotation, controls, t))
    assert moves == [WAIT if mode == "adaptive" else BASIC, BASIC]
    assert [entry["platform"] for entry in trace] == ["pc", "pc"]


@pytest.mark.parametrize("step, fallback", [(.2, WAIT), (1, BASIC)])
@pytest.mark.parametrize("ready, hold", [
    (Controls(DETECTIVE, pc=True, skill=True, gravity_full=True), "技能长按"),
    (Controls(CINDER, pc=True, heat_full=True, attack_prompt=True), "普攻长按"),
])
def test_live_pc_role_flicker_falls_back_then_recovers_on_a_fresh_pair(ready, hold, step, fallback):
    # bat26 082–089: the timer kept counting down through alternating role reads.
    rotation = Rotation("adaptive")
    missing = Controls(pc=True)
    moves = [
        play(rotation, replace(c, health=(8400 - i, 9085)), i * step, 164 - int(i * step), kills=0)
        for i, c in enumerate([missing, ready] * 4 + [ready])
    ]
    assert moves[:8] == [WAIT] * 4 + [fallback, WAIT] * 2
    assert moves[8].name == hold


def test_pc_flicker_must_not_bridge_an_interruption_or_two_different_roles():
    rotation = Rotation("adaptive")
    blank = Controls(pc=True, health=(8400, 9085))
    sword = replace(blank, role=CINDER, heat_full=True, attack_prompt=True)
    pistol = replace(blank, role=DETECTIVE, skill=True, gravity_full=True)
    for i, c in enumerate([blank, sword, blank, sword, blank, sword, blank, pistol, blank]):
        if i == 4:
            rotation.interrupt()
        assert play(rotation, c, i, 164 - i, kills=0) == WAIT


def test_adaptive_fight_lost_role_rechecks_then_uses_only_left_click_until_recovered(monkeypatch):
    # Run real icon matching and PC key dispatch. Only the arena HUD and the
    # device channel are simulated. A bright effect is not a ready E glyph.
    now = [0.]
    runner = Mock(battle_name="逃犯的计谋", battle_tier="三阶")
    runner.clock = lambda: now[0]
    runner.wait = lambda seconds=0: now.__setitem__(0, now[0] + seconds)
    runner.device.is_pc = True
    device = pc.PCDevice.__new__(pc.PCDevice)
    device.channel = Mock()
    received = []
    device.channel.attack.side_effect = lambda ms: received.append((current[0], "left", ms))
    device.channel.hold.side_effect = lambda keys, ms: received.append((current[0], keys, ms))
    runner.device.combat_action.side_effect = device.combat_action
    active = combat.Hud(0, 174, (640, 360), "8200/9028", 1)
    finished = replace(active, kills=1)
    dark = np.zeros((720, 1280, 3), dtype=np.uint8)
    flash = dark.copy()
    flash[570:602, 1188:1260] = 255
    # Isolated ready icons cannot bridge a lost reading. Two consecutive
    # observations in different supported HUD layouts can restore a skill.
    frames = [dark, flash, frame(CYNTHIA), dark, flash, dark, frame(CYNTHIA), frame(CYNTHIA, 40)]
    current = [-1]

    def capture(**kwargs):
        current[0] += 1
        return Image.fromarray(frames[current[0]] if current[0] < len(frames) else dark)

    runner.device.screenshot.side_effect = capture
    monkeypatch.setattr(combat, "scan", Mock(side_effect=[active] * len(frames) + [finished, finished]))
    combat.fight(runner, Practice(mode="adaptive", hold_ms=65, burst_ms=650))
    assert received == [(1, "left", 65), (4, "left", 65), (5, "left", 65), (7, [ord("E")], 65)]


@pytest.mark.parametrize("gap", [
    "animation", "layout", "window", "window-layout", "layout-window", "rollback", "other_hp", "requested", "down",
])
def test_pc_rotation_timer_survives_only_a_same_fighter_animation(monkeypatch, gap):
    hp = "8393/9085"
    first = combat.Hud(0, 172, (1149, 601), hp, 2)
    progress = combat.FightProgress(0, pc=True, weekly=False)
    progress.observe(first, 8)
    team = party.Party(maximum=9085, next_slot=2, seen=(2,))
    runner = Mock(battle_name="骑士的决斗", battle_tier="三阶")
    inputs = combat.FightInputs(runner, Practice(mode="party"), progress, Rotation("party"), team)
    inputs.active_since = 1
    for i, event in enumerate(gap.split("-")):
        if event in ("layout", "window"):
            progress.window_resumed(12 + i * .1, layout_only=event == "layout")
    if gap == "rollback":
        progress.rollback = True
    if gap in {"requested", "down"}:
        setattr(team, gap, 7)
    now = 13.25
    restored = replace(first, hp="8500/9120" if gap == "other_hp" else hp, seconds=167)
    for t in (13, now):
        shot = combat._CombatFrame(t, t, None, restored, None, None)
        assert combat._confirm_battle_hud(inputs.runner, progress, inputs, shot) == (t == now)
    assert inputs.ready(restored, now)
    monkeypatch.setattr(party, "pc_reserves", lambda _: (2,))
    elapsed = now - inputs.active_since
    assert inputs.party.candidate(None, restored.hp, elapsed, pc=True) is None
    assert inputs.party.candidate(None, restored.hp, elapsed + .2, pc=True) == (
        2 if gap in ("animation", "layout") else None
    )


@pytest.mark.parametrize("width", [1280, 1680, 1720])
def test_pc_cut_in_discards_frame_pairs_without_masking_a_real_pause(width):
    from msa.ui_stability import (
        observation_epoch,
        reset_observations,
        window_interrupted_since,
    )
    from msa.viewport import ScreenDevice

    blank = Image.new("RGB", (width, 720))
    field = blank.copy()
    ImageDraw.Draw(field).rectangle((55, 180, 128, 512), fill="white")
    device = ScreenDevice(Mock(is_pc=True))
    device.raw.screenshot.side_effect = [field, blank, field]
    device.screenshot()
    before = observation_epoch()
    device.screenshot()
    assert (observation_epoch() != before) == (width > 1280)
    assert not window_interrupted_since(before)
    reset_observations()
    device.screenshot()
    assert window_interrupted_since(before)


def test_pc_ammo_preview_preserves_the_combo_but_not_old_reserves(monkeypatch):
    runner = Mock(battle_total=2)
    runner.clock.return_value = 10.9
    progress = combat.FightProgress(0, pc=True, weekly=False)
    team = party.Party(maximum=9085, seen=(1,), reactor_seen=True)
    rotation = Rotation("party")
    inputs = combat.FightInputs(runner, Practice(mode="party"), progress, rotation, team)
    inputs.active_since = 0
    ready = Controls(DETECTIVE, skill=True, rounds=6, pc=True, gravity=20)
    assert play(rotation, ready, 10) == WAIT
    assert play(rotation, ready, 10.6).name == "技能"
    monkeypatch.setattr(pc_hud, "visible_timer", lambda _: True)
    monkeypatch.setattr(hud, "pc_controls", lambda _: replace(ready, rounds=5))
    assert combat._capture_battle_frame(runner, progress, inputs) is None
    assert rotation.feedback.first == 10.9 and not team.reactor_seen
    monkeypatch.setattr(party, "pc_reserves", lambda _: (1,))
    assert team.candidate(None, "2000/9085", 11.3, pc=True) is None
    assert team.candidate(None, "2000/9085", 11.9, pc=True) == 1


def test_pc_wheel_discards_candidates_during_a_health_recheck(monkeypatch):
    team = party.Party()
    hp = "8393/9085"
    monkeypatch.setattr(party, "pc_reserves", lambda _: (1, 2, 4))
    assert team.observe(hp, 10.7) == "ready"
    assert team.candidate(None, hp, 10.7, pc=True, reactor=True) is None
    assert team.observe("8393/9120", 11.3) == "wait"
    assert not team.reactor_seen
    assert team.observe(hp, 11.9) == "ready"
    assert team.candidate(None, hp, 11.9, pc=True) is None
    assert team.observe(hp, 12.5) == "ready"
    assert team.candidate(None, hp, 12.5, pc=True) == 1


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


def test_pc_reserve_key_can_shift_a_pixel_but_strokes_must_move_together():
    a = np.zeros((720, 1280, 3), dtype=np.uint8)
    a[521:551, 117:147] = [220, 128, 50]
    a[525:535, 120:130] = 245
    team = party.Party(maximum=9085)
    for i, offsets in enumerate(((0, 0, 0, 0), (0, 0, 1, 1), (1, 1, 1, 1), (0, 0, 0, 0))):
        a[546:560, 116:132] = 0
        for (x, y), dx in zip(((6, 3), (6, 6), (7, 8), (7, 10)), offsets):
            a[546 + y, 116 + x + dx] = 195
        image = Image.fromarray(a)
        assert party.pc_reserves(image) == (() if i == 1 else (1,))
        assert team.candidate(image, "8393/9085", 12 + i * .3, pc=True) == (1 if i == 3 else None)


@pytest.mark.parametrize("dx", [0, 1])
def test_pc_fourth_member_needs_a_living_portrait_and_a_stable_keycap(dx):
    a = np.zeros((720, 1280, 3), dtype=np.uint8)
    for x, y in ((7, 3), (7, 5), (8, 6), (5, 9), (8, 10)):
        a[599 + y, 182 + x + dx] = 198
    # No portrait, then a defeated portrait, then a lit dark-haired reserve.
    assert not party.pc_reserves(Image.fromarray(a))
    a[573:595, 183:213] = 216
    assert not party.pc_reserves(Image.fromarray(a))
    a[573:591, 183:213] = [60, 75, 87]
    image = Image.fromarray(a)
    assert party.pc_reserves(image) == (4,)
    team = party.Party(maximum=7969, seen=(3, 4))
    team.sent(3, 1)
    assert team.next_slot == 4
    team.observe("7500/7969", 3)
    assert team.candidate(image, "7500/7969", 13, pc=True) is None
    assert team.candidate(image, "7500/7969", 13.4, pc=True) == 4
    move = play(Rotation("party"), Controls(), 13.4, switch=4)
    assert move.slot == 4 and move.point is None
    device = pc.PCDevice.__new__(pc.PCDevice)
    device.channel = Mock()
    device.combat_action(move, 65)
    device.channel.hold.assert_called_once_with([ord("4")], 65)
    team.sent(4, 13.4)
    assert team.next_slot == 1
    with pytest.raises(pc.DeviceError):
        device.combat_action(replace(move, slot=5), 65)
    # An active portrait covering the keycap does not authorize a swap.
    a[602:604, 185 + dx:193 + dx] = 200
    assert not party.pc_reserves(Image.fromarray(a))


def test_pc_long_interruption_rechecks_two_live_frames_before_basic_attack(monkeypatch):
    now = [0.0]
    r = Mock(battle_name="凶手的执意", battle_tier="四阶")
    r.clock = lambda: now[0]
    r.wait = lambda n=0: now.__setitem__(0, now[0] + n)
    r.device.is_pc = True
    r.vision.read.return_value = View((1280, 720), [Hit("Esc", (36, 53, 20, 14))], pc=True)
    active = combat.Hud(0, 174, (640, 360), "8238/8657", 1)
    restored = replace(active, seconds=163, hp="7400/8657")
    finished = combat.Hud(1, total=1)
    frames = [active] + [None] * 133 + [restored, restored, finished, finished]
    seen = []

    def scan(*args, **kw):
        seen.append(r.device.combat_action.call_count)
        return frames.pop(0)

    data = {
        (50, 167): "击败所有敌人：0/1",
        (619, 108): "02:43.72",
        (602, 665, 677, 675): "7400/8657",
        (604, 665, 679, 676): "7400|8657",
    }
    monkeypatch.setattr(combat, "scan", scan)
    monkeypatch.setattr(combat, "line", lambda v, im, box, **kw: data.get(box, data.get(box[:2], "")))
    counts = combat.fight(r, Practice(mode="basic"))
    assert not frames and counts["普攻"] == 2
    assert seen[0] == 0 and set(seen[1:-2]) == {1} and seen[-2:] == [2, 2]
    assert any("本局已发送普攻 1 次" in c.args[0] for c in r.log.call_args_list)
    assert any("本局已恢复" in c.args[0] for c in r.log.call_args_list)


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


@pytest.mark.parametrize("dx,dy,ink,paper", [(0, 0, 210, 16), (1, 1, 30, 216), (-1, -1, 158, 51)])
def test_gate_key_uses_only_the_letter_with_a_moving_marker(dx, dy, ink, paper):
    image = Image.new("RGB", (1280, 720))
    draw = ImageDraw.Draw(image)
    draw.rectangle((625, 369, 635, 381), fill=(paper,) * 3)
    x, y = 628 + dx, 371 + dy
    draw.line((x, y, x, y + 9), fill=(ink,) * 3)
    draw.line((x, y, x + 5, y), fill=(ink,) * 3)
    draw.line((x, y + 4, x + 4, y + 4), fill=(ink,) * 3)
    draw.line((636, 371, 644, 379), fill="white")
    view = View(image.size, [Hit("开启历练", (701, 367, 60, 15), .85)], pc=True)
    pc_ui.enrich(view, image)
    assert pc_hud.prompt(view, "开启历练")
    view.hits.append(Hit("G", (623, 366, 15, 18), .98))
    assert not pc_hud.prompt(view, "开启历练")


def test_f_key_requires_caption_and_letter():
    image = Image.new("RGB", (1280, 720))
    view = View(image.size, [Hit("开启历练", (708, 367, 54, 15), 0.99)], pc=True)
    draw = ImageDraw.Draw(image)
    draw.rectangle((621, 367, 639, 384), outline="white")
    pc_ui.enrich(view, image)
    assert not any(h.text == "F" for h in view.hits)
    draw.line((628, 371, 628, 380), fill="white")
    draw.line((628, 371, 633, 371), fill="white")
    draw.line((628, 375, 632, 375), fill="white")
    for _ in range(2):
        pc_ui.enrich(view, image)
        assert sum(h.text == "F" for h in view.hits) == 1
    # Weak OCR guesses in the scene and on the real keycap after a weekly run.
    guesses = [view.hits[0], Hit("F", (557, 381, 16, 18), .587), Hit("F", (624, 369, 12, 10), .85)]
    view = View(image.size, guesses, pc=True)
    assert not pc_hud.prompt(view, "开启历练")
    pc_ui.enrich(view, image)
    assert pc_hud.prompt(view, "开启历练")
    pc_ui.enrich(view, image)
    assert sum(h.text == "F" and h.score >= .88 for h in view.hits) == 1
