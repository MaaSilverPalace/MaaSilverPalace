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
        for mode in ("basic", "skills", "burst", "party"):
            rotation = Rotation(mode)
            frame = replace(ready, pc=pc)
            for t in (0, .5, 1, 1.5, 2.5, 4, 6, 6.5):
                assert act(rotation, frame, t, switch=2 if pc else 157) == BASIC
    # Switching characters still works as the generic party rule.
    rotation = Rotation("party")
    assert act(rotation, Controls(TINSLEY, pc=True), 0, switch=2) == BASIC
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
    assert trace[1]["mode"] == "burst"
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
