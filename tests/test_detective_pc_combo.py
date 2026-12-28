"""PC detective rotation replay. Only accepted inputs advance the combo."""

from dataclasses import replace

import pytest

from msa import roles
from msa.combat_hud import CINDER, DETECTIVE, Controls
from msa.rotation import BASIC, WAIT, Rotation


def play(rot, t, rounds, *, full=False, q=False, role=DETECTIVE, **options):
    c = Controls(
        role, skill=True, ultimate=q, rounds=rounds, gravity_full=full,
        reload_attack=rounds in (0, 1) and not full, pc=True,
    )
    seconds = 180 - int(t)
    move = rot.choose(c, t, seconds, **options)
    if move != WAIT:
        rot.sent(move, c, t, seconds)
    assert move.hold == (move.name in ("技能长按", "普攻长按"))
    return move.name


def confirmed(rot, t, rounds, **options):
    assert play(rot, t, rounds, **options) == "等待"
    return play(rot, t + .2, rounds, **options)


def through_link(rot, start):
    assert confirmed(rot, 0, start) == "技能"
    assert confirmed(rot, .5, start - 1) == "技能"
    assert confirmed(rot, 1, start - 2) == "普攻"


@pytest.mark.parametrize(("last_frame", "expected"), [
    ((10.703, 4), "技能"),  # Wolf hunt: first spend at +1.125s, confirmed at +1.750s.
    ((10.953, 4), "普攻"),  # The confirming frame was too late.
    ((10.703, 3), "普攻"),  # A second round disappeared before confirmation.
])
def test_wolf_hunt_pc_readback_after_ultimate(last_frame, expected):
    rot = Rotation("adaptive")
    frames = [(8.406, 5), (8.953, 5), (9.547, 5), (10.078, 4), last_frame]
    moves = [play(rot, t, rounds) for t, rounds in frames]
    assert moves == ["等待", "技能", "等待", "等待", expected]


def test_two_round_opener_waits_for_real_refund_then_taps_after_third_shot():
    rot = Rotation("adaptive")
    through_link(rot, 2)
    # Missed HUD frames reset confirmation even if the first reading was right.
    for t, rounds in [(1.4, 0), (1.6, 2), (1.8, None)]:
        assert play(rot, t, rounds) == "等待"
    assert confirmed(rot, 2, 2) == "技能"
    assert confirmed(rot, 2.5, 1) == "普攻"
    assert play(rot, 3.1, 1) == "等待"  # the follow-up is still landing
    assert confirmed(rot, 3.15, 3) == "技能"
    assert confirmed(rot, 3.6, 2) == "技能"
    assert confirmed(rot, 4.1, 1, full=True) == "技能长按"


@pytest.mark.parametrize("start", [3, 5])
def test_spare_rounds_chain_into_next_eeae_then_beam_before_ready_q(start):
    rot = Rotation("adaptive")
    through_link(rot, start)
    assert confirmed(rot, 1.5, start) == "技能"
    # Two rounds suffice for the next EE. Q lights up mid-string.
    assert confirmed(rot, 2, start - 1) == "技能"
    assert confirmed(rot, 2.5, start - 2, q=True) == "技能"
    assert confirmed(rot, 3, start - 3, q=True) == "普攻"
    assert confirmed(rot, 3.5, start - 1, q=True) == "技能"
    assert confirmed(rot, 4, start - 2, full=True, q=True) == "技能长按"
    assert play(rot, 5.2, start - 2, q=True) == "绝技"


def test_full_gravity_on_entry_preempts_both_opener_and_q():
    rot = Rotation("adaptive")
    assert confirmed(rot, 0, 5, full=True, q=True) == "技能长按"
    assert play(rot, 1.2, 5, q=True) == "绝技"


@pytest.mark.parametrize("mode", ["adaptive", "party"])
def test_wolf_full_gravity_during_refund_finishes_third_shot_before_holding(mode):
    # Wolf III: 4 -> 3 -> 2 -> 4. A hold at the first full meter
    # consumed the third round instead of the gravity bar.
    r = Rotation(mode)
    through_link(r, 4)
    assert confirmed(r, 1.9, 4, full=True) == "技能"
    assert play(r, 2.3, 4, full=True) == "等待"
    assert confirmed(r, 2.6, 3, full=True) == "技能长按"
    assert play(r, 4.7, 3, full=True) != "技能长按"


@pytest.mark.parametrize("mode", ["adaptive", "party"])
def test_wolf_partial_refund_never_replaces_two_full_reads(mode):
    rot = Rotation(mode)
    through_link(rot, 6)
    # Wolf III showed 4 → 5 at +0.907s. Seeing 5 again after a single
    # reading of 6 discards the pair, without dropping the entire chain.
    for t, ammo in ((2.107, 5), (2.2, 6), (2.3, 5), (2.4, 6)):
        assert play(rot, t, ammo, full=True, q=True) == "等待"
    assert play(rot, 2.6, 6, full=True, q=True) == "技能"
    assert play(rot, 2.8, 6, full=True) == "等待"
    assert confirmed(rot, 3.1, 5, full=True) == "技能长按"


@pytest.mark.parametrize("shot", [1, 2])
@pytest.mark.parametrize("drop", [0, 2])
def test_full_gravity_never_skips_unconfirmed_ammo_spend(shot, drop):
    rot = Rotation("adaptive")
    assert confirmed(rot, 0, 6) == "技能"
    if shot == 2:
        assert confirmed(rot, .5, 5) == "技能"
    before = 7 - shot
    assert play(rot, 1, before, full=True) == "等待"
    assert play(rot, 1.2, before - drop, full=True) in ("等待", "普攻")


def test_stale_ammo_pair_can_restart_only_inside_original_window():
    rot = Rotation("adaptive")
    assert confirmed(rot, 0, 6) == "技能"
    assert play(rot, .5, 5) == "等待"
    assert play(rot, 1.32, 5) == "等待"
    assert play(rot, 1.51, 5) == "技能"
    assert play(rot, 1.7, 4) == "等待"
    assert play(rot, 3.1, 4) == "普攻"


@pytest.mark.parametrize(("start", "impact", "next_move"), [
    (30, 60, "技能"), (90, 100, "技能长按"),
])
def test_third_shot_checks_impact_before_restart_or_beam(start, impact, next_move):
    rot = Rotation("adaptive")
    through_link(rot, 5)
    refund = Controls(DETECTIVE, pc=True, rounds=5, skill=True, gravity=start)
    assert rot.feedback.preview(refund, 2.12)
    shot = rot.choose(refund, 2.65, 178)
    assert shot == roles.AdaptiveDetective.THIRD
    rot.sent(shot, refund, 2.65, 178)
    # In the first two E3 samples the shot had spent ammo by +0.24 s.
    # The gauge still belonged to E2 until nearly +0.95 s.
    spent = replace(refund, rounds=4)
    for age in (.24, .34, .49, .67, .80):
        assert rot.feedback.preview(spent, 2.65 + age)
        assert rot.feedback.first is None
    landed = replace(spent, gravity=impact, gravity_full=impact == 100)
    assert rot.feedback.preview(landed, 3.59)
    move = rot.choose(landed, 4.04, 176)
    if landed.gravity_full:
        assert move == WAIT
        move = rot.choose(landed, 4.62, 176)
    assert move.name == next_move


def test_dim_empty_pistol_permits_recovery_but_no_skill():
    rot = Rotation("adaptive")
    assert confirmed(rot, 0, 2) == "技能"
    assert confirmed(rot, .5, 1) == "技能"
    empty = Controls(DETECTIVE, pc=True, rounds=0, reload_attack=True)
    assert rot.feedback.preview(empty, 1)
    attack = rot.choose(empty, 1.5, 178)
    assert attack == roles.AdaptiveDetective.LINK
    rot.sent(attack, empty, 1.5, 178)
    assert rot.feedback.preview(empty, 2.35)
    assert rot.feedback.first is None
    assert confirmed(rot, 2.5, 2) == "技能"
    rot.interrupt()
    assert rot.choose(empty, 4, 176) == WAIT
    assert rot.choose(empty, 4.4, 176).name == "普攻长按"


def test_opener_rechecks_changed_ammo_and_reloads_only_once():
    rot = Rotation("adaptive")
    assert play(rot, 0, 0) == "等待"
    assert confirmed(rot, .2, 1) == "普攻长按"
    assert play(rot, 1.2, 1) != "普攻长按"
    assert play(rot, 1.5, 4) == "等待"
    assert confirmed(rot, 1.7, 3) == "技能"


def test_second_shot_requires_confirmed_single_round_spend():
    rot = Rotation("adaptive")
    assert confirmed(rot, 0, 4) == "技能"
    for t, rounds in [(.4, 4), (.6, 3), (.8, None)]:
        assert play(rot, t, rounds) == "等待"
    assert confirmed(rot, 1, 3) == "技能"
    # A two-round drop cannot establish E2 and must not arm the E3 link.
    assert play(rot, 1.5, 1) in ("普攻", "等待")
    assert play(rot, 1.7, 3) in ("普攻", "等待")
    assert play(rot, 1.9, 3) in ("普攻", "等待")


@pytest.mark.parametrize("feedback", [None, 2, 3, 5])
def test_missing_unchanged_or_wrong_refund_never_authorizes_third_shot(feedback):
    rot = Rotation("adaptive")
    through_link(rot, 4)
    for t in (1.4, 1.6, 1.8):
        assert play(rot, t, feedback) in ("等待", "普攻")
    # An overdue refund must not revive a missed link.
    if feedback in (None, 2):
        assert play(rot, 2.9, 4) == "普攻"


@pytest.mark.parametrize("role", [CINDER, ""])
def test_role_change_or_lost_identity_discards_pending_refund(role):
    rot = Rotation("adaptive")
    through_link(rot, 3)
    assert play(rot, 1.3, None, role=role) == ("普攻" if role else "等待")
    for t in (1.5, 1.7):
        assert play(rot, t, 3) in ("等待", "普攻")


def test_only_party_can_interrupt_for_an_emergency_swap():
    rot = Rotation("adaptive")
    through_link(rot, 3)
    assert confirmed(rot, 1.5, 3, switch=2, urgent=True) == "技能"
    party = Rotation("party")
    assert confirmed(party, 0, 3) == "技能"
    assert play(party, .5, 2, switch=2, urgent=True) == "切换角色"


@pytest.mark.parametrize("mode", ["adaptive", "party"])
def test_repeating_ammo_loop_yields_to_a_verified_reserve_only_between_combos(mode):
    rot = Rotation(mode)
    rounds = 6
    moves = []
    for i in range(50):
        # By 11 s the reserve portrait has been confirmed. E stays available
        # throughout, and each linked attack returns the two spent rounds.
        t = i * .5
        before = rot.chain
        move = play(rot, t, rounds, switch=2 if t >= 11 else None)
        if move == "技能":
            rounds -= 1
        elif move == "普攻":
            rounds = min(6, rounds + 2)
        if move != "等待":
            moves.append(move)
        if move == "切换角色":
            assert not before and rot.previous_role is None and rot.feedback is None
            break
    assert moves[:4] == ["技能", "技能", "普攻", "技能"]
    if mode == "party":
        assert moves[-1] == "切换角色"
    else:
        assert "切换角色" not in moves
        assert moves.count("技能") >= 10


@pytest.mark.parametrize("mode", ["adaptive", "party", "skills", "burst"])
def test_both_strategies_and_migrated_solo_settings_use_the_same_verified_combo(mode):
    rot = Rotation(mode)
    assert rot.mode == ("party" if mode == "party" else "adaptive")
    through_link(rot, 6)
    assert confirmed(rot, 1.5, 6) == "技能"


@pytest.mark.parametrize("role", ["", "未知角色", DETECTIVE, CINDER])
def test_adaptive_unknown_or_recognition_only_uses_short_attacks(monkeypatch, role):
    if spec := roles.spec(role):
        limited = replace(spec, capabilities=((roles.PC, frozenset({roles.RECOGNIZE})),))
        monkeypatch.setitem(roles.BY_NAME, role, limited)
    rot = Rotation("adaptive")
    ready = Controls(
        role, pc=True, skill=True, ultimate=True, rounds=4, gravity_full=True,
        fuel_ready=True, heat_full=True, attack_prompt=True,
    )
    low = replace(ready, rounds=1, gravity_full=False, reload_attack=True, heat_full=False)
    for i, c in enumerate((ready, ready, low, low, ready, ready)):
        move = rot.choose(c, i * .5, 180, switch=2, urgent=True)
        assert move == (WAIT if i == 0 else BASIC)
        if move != WAIT:
            rot.sent(move, c, i * .5, 180)


def test_old_attack_only_settings_never_upgrade_to_a_skill_or_hold():
    rot = Rotation("basic")
    for i, n in enumerate((0, 0, 4, 4, 5, 5)):
        assert play(rot, i * .5, n, full=True, q=True, switch=2, urgent=True) == "普攻"
