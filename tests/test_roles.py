"""Role registry, capability gating and per-frame decision trace."""

from dataclasses import replace

import pytest

from msa import combat_hud, roles
from msa.combat_hud import CINDER, CYNTHIA, DETECTIVE, TINSLEY, Controls
from msa.rotation import BASIC, WAIT, History, Rotation


def act(rotation, controls, t, seconds=170, **kwargs):
    move = rotation.choose(controls, t, seconds, **kwargs)
    if move != WAIT:
        rotation.sent(move, controls, t, seconds)
    return move


def test_registry_drives_history_and_support_list():
    assert roles.history_names() == (DETECTIVE, CINDER, CYNTHIA, TINSLEY)
    assert roles.supported_names(False) == (DETECTIVE, CINDER, CYNTHIA)
    assert roles.supported_names(True) == (DETECTIVE, CINDER, CYNTHIA)
    assert set(combat_hud._SHAPES) <= set(roles.history_names())
    assert set(combat_hud._PC_SKILLS) <= set(roles.history_names())
    assert set(roles.history_names()) == set(Rotation("party").history)


def test_unverified_role_never_uses_another_roles_resources():
    ready = Controls(
        TINSLEY,
        skill=True,
        ultimate=True,
        rounds=3,
        gravity_full=True,
        fuel_ready=True,
        heat_full=True,
        attack_prompt=True,
        reload_attack=True,
        fluff=2,
    )
    for pc in (False, True):
        for mode in ("basic", "adaptive", "party"):
            rotation = Rotation(mode)
            frame = replace(ready, pc=pc)
            for t in (0, .5, 1, 1.5, 2.5, 4, 6, 6.5):
                expected = WAIT if t == 0 and mode != "basic" else BASIC
                assert act(rotation, frame, t, switch=2 if pc else 157) == expected
    # Switching characters still works as the generic party rule.
    rotation = Rotation("party")
    assert act(rotation, Controls(TINSLEY, pc=True), 0, switch=2) == WAIT
    assert act(rotation, Controls(TINSLEY, pc=True), 1, switch=2) == BASIC
    rotation = Rotation("party")
    assert act(rotation, Controls(pc=True), 1, switch=2).name == "切换角色"


def test_registry_capabilities_can_close_exclusive_actions():
    # A platform with only recognition verified keeps basic attacks only.
    spec = roles.RoleSpec("测试角色", "test", 1.0, ((roles.ANDROID, frozenset({roles.RECOGNIZE})),))
    tactics = roles.Tactics(spec)
    controls = Controls("测试角色", skill=True, ultimate=True, attack_prompt=True)
    assert not tactics.enabled(controls, roles.SKILL_ACTION)
    assert not tactics.enabled(controls, roles.ULTIMATE_ACTION)
    assert not tactics.charge(controls)
    assert tactics.short_skill(None, controls, None, 0) is None
    assert not tactics.entry_ready(None, controls, History(), 0, 170)
    assert not spec.supports(roles.PC, roles.RECOGNIZE)


@pytest.mark.parametrize("frame", [
    Controls(DETECTIVE, pc=True, reload_attack=True),
    Controls(CYNTHIA, pc=True, skill=True, fluff=2),
])
def test_pc_recognition_alone_cannot_trigger_reload_or_enhanced_skill(monkeypatch, frame):
    spec = replace(roles.spec(frame.role), capabilities=((roles.PC, frozenset({roles.RECOGNIZE})),))
    monkeypatch.setitem(roles.BY_NAME, frame.role, spec)
    rotation = Rotation("adaptive")
    assert act(rotation, frame, 0) == WAIT
    assert act(rotation, frame, .3) == BASIC


def test_trace_records_resources_action_wait_reason_and_sent():
    trace = []
    rotation = Rotation("burst", trace=trace)
    detective = Controls(DETECTIVE, skill=True, rounds=6)
    assert act(rotation, detective, 0) == WAIT
    assert act(rotation, replace(detective, rounds=5), .5).name == "技能"
    assert act(rotation, replace(detective, rounds=3), 1)
    assert trace[0]["action"] == "等待"
    assert trace[0]["reason"]
    assert trace[0]["sent"] is False
    assert trace[1]["action"] == "技能"
    assert trace[1]["sent"] is True
    assert trace[1]["role"] == DETECTIVE
    assert trace[1]["platform"] == roles.ANDROID
    assert trace[1]["mode"] == "adaptive"  # Old burst settings migrate before dispatch.
    assert trace[1]["seconds"] == 170
    assert trace[1]["resources"]["rounds"] == 5
    # The third frame continues the chain (or waits for ammo evidence after
    # the targeted readback change); in either case it is recorded.
    assert trace[2]["elapsed"] == 1
    assert trace[2]["action"] in ("技能", "等待", "普攻")


@pytest.mark.parametrize("pc", [False, True])
def test_trace_marks_platform_and_switch(pc):
    trace = []
    rotation = Rotation("party", trace=trace)
    assert act(rotation, Controls(pc=pc), 0, switch=2 if pc else 157, urgent=True).name == "切换角色"
    assert trace[0]["platform"] == (roles.PC if pc else roles.ANDROID)
    assert trace[0]["urgent"] is True
    assert trace[0]["sent"] is True
    assert trace[0]["slot"] == (2 if pc else None)


def test_detective_single_round_does_not_stall_and_yields_to_switch():
    rotation = Rotation("party")
    detective = Controls(DETECTIVE, skill=True, rounds=1)
    assert act(rotation, detective, 0) == WAIT
    assert act(rotation, detective, .5).name == "技能"
    # With 1 round left, do not wait 1.5s for a follow-up skill; allow switch/basic.
    assert act(rotation, detective, .9, switch=157).name == "切换角色"


def test_detective_stalled_ammo_backs_off_to_allow_basic_and_switch():
    rotation = Rotation("party")
    detective = Controls(DETECTIVE, skill=True, rounds=4)
    assert act(rotation, detective, 0) == WAIT
    assert act(rotation, detective, .5).name == "技能"
    # First stall falls back to basic, allowing one retry.
    assert act(rotation, detective, 2.1).name == "普攻"
    assert act(rotation, detective, 2.5).name == "技能"
    # Second consecutive stall with unchanged ammo backs off for 2.5s.
    assert act(rotation, detective, 4.1).name == "普攻"
    assert act(rotation, detective, 4.5).name == "普攻"
    assert act(rotation, detective, 4.9, switch=157).name == "切换角色"
    # Once rounds change after returning, short skill resumes.
    assert act(rotation, replace(detective, rounds=3), 5.3) == WAIT
    assert act(rotation, replace(detective, rounds=3), 5.8).name == "技能"
