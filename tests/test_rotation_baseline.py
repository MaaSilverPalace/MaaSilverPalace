"""Characterization replay for role decisions.

Each scenario is a synthetic sequence of observations. The golden file records
every decision the rotation made before role tactics were split apart, so a
refactor can be checked for unintended behaviour changes. Targeted changes to
one role's clips update only those clips in the golden file.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

from msa.combat_hud import CINDER, CYNTHIA, DETECTIVE, Controls
from msa.rotation import WAIT, Rotation

GOLDEN = Path(__file__).with_name("fixtures") / "rotation_baseline.json"


@dataclass(frozen=True)
class Step:
    controls: Controls
    now: float
    seconds: int | None = None
    switch: int | None = None
    urgent: bool = False
    reset: bool = False


def encode(move):
    point = f"{move.point[0]},{move.point[1]}" if move.point else ""
    slot = "" if move.slot is None else str(move.slot)
    return f"{move.name}|{move.reason}|{point}|{int(move.hold)}|{slot}"


def replay(mode, steps):
    rotation = Rotation(mode)
    result = []
    for step in steps:
        if step.reset:
            rotation.interrupt()
        seconds = 180 - int(step.now) if step.seconds is None else step.seconds
        move = rotation.choose(step.controls, step.now, seconds, step.switch, step.urgent)
        if move != WAIT:
            rotation.sent(move, step.controls, step.now, seconds)
        result.append(encode(move))
    return result


def S(c, t, seconds=None, switch=None, urgent=False, reset=False):
    return Step(c, t, seconds, switch, urgent, reset)


def scenarios():
    d = lambda **kw: Controls(DETECTIVE, **kw)
    c = lambda **kw: Controls(CINDER, **kw)
    y = lambda **kw: Controls(CYNTHIA, **kw)
    out = []

    # Detective: three-shot combo, reload, gravity hold and cooldown.
    out.append((
        "detective_android_adaptive",
        "adaptive",
        [
            S(d(skill=True, rounds=6), 0),
            S(d(skill=True, rounds=5), .5),
            S(d(skill=True, rounds=4), 1),
            S(d(skill=True, rounds=3), 1.5),
            S(d(skill=True, rounds=3), 2),
            S(d(skill=True, rounds=0), 3),
            S(d(skill=True, rounds=None), 4),
            S(d(skill=True, rounds=6), 5),
            S(d(skill=True, rounds=6), 5.5),
            S(d(skill=True, rounds=6), 6.2),
        ],
    ))
    out.append((
        "detective_android_party_charge_switch",
        "party",
        [
            S(d(skill=True, rounds=3), 0),
            S(d(skill=True, rounds=2, gravity_full=True), .5),
            S(d(skill=True, rounds=2, gravity_full=True), .9),
            S(d(skill=True, rounds=2, gravity_full=True), 3),
            S(d(skill=True, rounds=2, gravity_full=True), 5, switch=157),
            S(d(skill=True, rounds=2, gravity_full=True), 5.5),
            S(d(skill=True, rounds=2, gravity_full=True), 8, switch=157),
            S(d(skill=True, rounds=2, gravity_full=True), 8.5, switch=237, urgent=True),
        ],
    ))
    out.append((
        "detective_pc_party",
        "party",
        [
            S(d(skill=True, rounds=3, pc=True), 0),
            S(d(skill=True, rounds=1, pc=True, reload_attack=True), .5),
            S(d(skill=True, rounds=1, pc=True, reload_attack=True), 1),
            S(d(skill=True, rounds=1, pc=True, reload_attack=True), 3.2),
            S(d(skill=True, rounds=2, pc=True, gravity_full=True), 4),
            S(d(skill=True, rounds=2, pc=True, gravity_full=True), 4.4),
            S(d(skill=True, rounds=2, pc=True, gravity_full=True), 7),
            S(d(skill=True, rounds=2, pc=True, gravity_full=True), 7.5, switch=2),
            S(d(skill=True, rounds=2, pc=True, gravity_full=True), 9, switch=2),
        ],
    ))

    # Cinder: sweep, heat charge, ultimate protection and PC quench.
    out.append((
        "cinder_android_party",
        "party",
        [
            S(c(skill=True), 0),
            S(c(skill=True), .5),
            S(c(skill=True, fuel_ready=True), 1),
            S(c(skill=True), 1.6),
            S(c(skill=True, heat_full=True), 2.2),
            S(c(skill=True, heat_full=True, attack_prompt=True), 3),
            S(c(skill=True, heat_full=True, attack_prompt=True), 3.5),
            S(c(skill=True, ultimate=True), 5),
            S(c(skill=True, ultimate=True), 5.5),
            S(c(skill=True, ultimate=False), 8),
            S(c(skill=True, ultimate=False), 9),
            S(c(skill=True, ultimate=True), 10),
            S(c(skill=True, ultimate=True), 40, seconds=163, switch=157),
            S(c(skill=True, ultimate=True), 41, seconds=162, switch=157),
            S(c(skill=True, ultimate=True), 42, seconds=161),
            S(c(skill=True, ultimate=True), 43, seconds=160, switch=237, urgent=True),
        ],
    ))
    out.append((
        "cinder_pc_quench",
        "party",
        [
            S(c(skill=True, pc=True, ultimate=True), 0),
            S(c(skill=True, pc=True, ultimate=True, heat_full=True, attack_prompt=True), .7),
            S(c(skill=True, pc=True, heat_full=True, attack_prompt=True), 3),
            S(c(skill=True, pc=True, heat_full=True, attack_prompt=True), 3.5),
            S(c(skill=True, pc=True, heat_full=True, attack_prompt=True), 6, switch=2),
            S(c(skill=True, pc=True, ultimate=True, heat_full=True, attack_prompt=True), 20, seconds=170),
        ],
    ))

    # Cynthia: sugar prompt, quench-free charge and PC bounce follow-ups.
    out.append((
        "cynthia_android_adaptive",
        "adaptive",
        [
            S(y(skill=True), 0),
            S(y(skill=True), .5),
            S(y(skill=True, attack_prompt=True), 1),
            S(y(skill=True, attack_prompt=True), 1.5),
            S(y(skill=True, attack_prompt=True), 3),
            S(y(skill=True, attack_prompt=True), 5.5),
            S(y(skill=True, attack_prompt=True), 8),
            S(y(skill=True, attack_prompt=True), 9),
            S(y(skill=True, attack_prompt=True), 10),
            S(y(skill=True, attack_prompt=True), 11),
        ],
    ))
    out.append((
        "cynthia_pc_bounces",
        "party",
        [
            S(y(skill=True, pc=True), 0),
            S(y(skill=True, pc=True), .6),
            S(y(skill=True, pc=True), 1.9),
            S(y(skill=True, pc=True), 2.4),
            S(y(skill=True, pc=True, fluff=1), 4),
            S(y(skill=True, pc=True, fluff=2), 5),
            S(y(skill=True, pc=True, fluff=2), 5.62),
            S(y(skill=True, pc=True, fluff=2), 6.5),
        ],
    ))
    out.append((
        "cynthia_pc_prompt_switch",
        "party",
        [
            S(y(skill=True, pc=True, attack_prompt=True), 0),
            S(y(skill=True, pc=True, attack_prompt=True), .65),
            S(y(skill=True, pc=True, attack_prompt=True, fluff=2), 1),
            S(y(skill=True, pc=True, attack_prompt=True, fluff=2), 3),
            S(y(skill=True, pc=True, attack_prompt=True, fluff=2), 4, switch=2, urgent=True),
        ],
    ))

    # Ultimate opener, follow-up and dim/lit latching for all roles.
    for role in (DETECTIVE, CINDER, CYNTHIA):
        for pc in (False, True):
            out.append((
                f"ultimate_{role}_{'pc' if pc else 'android'}",
                "adaptive",
                [
                    S(Controls(role, ultimate=False, pc=pc), 0),
                    S(Controls(role, ultimate=True, skill=True, rounds=3,
                               gravity_full=True, fuel_ready=True, heat_full=True,
                               attack_prompt=True, fluff=2, pc=pc), 1),
                    S(Controls(role, ultimate=True, skill=True, rounds=3,
                               gravity_full=True, fuel_ready=True, heat_full=True,
                               attack_prompt=True, fluff=2, pc=pc), 1.15),
                    S(Controls(role, ultimate=True, skill=True, rounds=3,
                               gravity_full=True, fuel_ready=True, heat_full=True,
                               attack_prompt=True, fluff=2, pc=pc), 1.4),
                    S(Controls(role, ultimate=True, skill=True, rounds=3,
                               gravity_full=True, fuel_ready=True, heat_full=True,
                               attack_prompt=True, fluff=2, pc=pc), 3.6),
                    S(Controls(role, ultimate=True, skill=True, rounds=3,
                               gravity_full=True, fuel_ready=True, heat_full=True,
                               attack_prompt=True, fluff=2, pc=pc), 3.9),
                    S(Controls(role, ultimate=True, skill=True, rounds=3,
                               gravity_full=True, fuel_ready=True, heat_full=True,
                               attack_prompt=True, fluff=2, pc=pc), 6.3),
                    S(Controls(role, ultimate=True, skill=True, rounds=3,
                               gravity_full=True, fuel_ready=True, heat_full=True,
                               attack_prompt=True, fluff=2, pc=pc), 8.7),
                    S(Controls(role, ultimate=False, pc=pc), 10),
                    S(Controls(role, ultimate=False, pc=pc), 11),
                    S(Controls(role, ultimate=True, pc=pc), 12),
                    S(Controls(role, ultimate=True, pc=pc), 12.5),
                    S(Controls(role, ultimate=True, pc=pc), 16),
                ],
            ))

    # Party switches, unknown roles, occlusions and mode permissions.
    out.append((
        "party_switches_android",
        "party",
        [
            S(Controls(), 0, switch=157),
            S(Controls(), .5, switch=157),
            S(d(skill=True, rounds=5), 1),
            S(d(skill=True, rounds=5), 1.5, switch=157),
            S(d(skill=True, rounds=5), 2, switch=237, urgent=True),
            S(Controls(DETECTIVE, skill=True, rounds=5), 2.5, switch=157),
            S(Controls(CINDER, skill=True), 3),
            S(Controls(CINDER, skill=True), 3.5, switch=157),
            S(Controls(), 4),
            S(Controls(), 4.5, switch=157),
            S(Controls(), 5, switch=157, urgent=True),
            S(Controls("未知角色", skill=True, rounds=3), 6),
            S(Controls("未知角色", skill=True, rounds=3), 6.5, switch=157),
        ],
    ))
    out.append((
        "party_switches_pc_unknown_roles",
        "party",
        [
            S(Controls(pc=True), 0, switch=2),
            S(Controls(pc=True), .5, switch=2),
            S(Controls(pc=True), 1, switch=2, urgent=True),
            S(Controls(CYNTHIA, skill=True, pc=True), 2, switch=3),
            S(Controls(CYNTHIA, skill=True, pc=True), 2.5, switch=3),
            S(Controls("未知角色", skill=True, pc=True), 3, switch=4),
            S(Controls("未知角色", skill=True, pc=True), 3.5, switch=4),
            S(Controls(pc=True), 4, switch=1, urgent=True),
        ],
    ))
    for mode in ("basic", "adaptive", "party"):
        out.append((
            f"modes_{mode}",
            mode,
            [
                S(d(skill=True, gravity_full=True, rounds=2, ultimate=True), 0, switch=157, urgent=True),
                S(d(skill=True, gravity_full=True, rounds=2, ultimate=True), .5, switch=157, urgent=True),
                S(d(skill=True, gravity_full=True, rounds=2, ultimate=True), 1.5, switch=157, urgent=True),
                S(c(skill=True, fuel_ready=True, heat_full=True, attack_prompt=True, ultimate=True), 3, switch=237),
                S(c(skill=True, fuel_ready=True, heat_full=True, attack_prompt=True, ultimate=True), 3.5, switch=237),
                S(y(skill=True, attack_prompt=True, ultimate=True), 5, switch=157),
                S(y(skill=True, attack_prompt=True, ultimate=True), 5.5, switch=157),
                S(y(skill=True, attack_prompt=True, ultimate=True, pc=True), 7),
                S(y(skill=True, attack_prompt=True, ultimate=True, pc=True, fluff=2), 7.5),
                S(Controls(), 8),
                S(Controls(), 9),
            ],
        ))

    # Same role across an occlusion must not inherit a combo.
    out.append((
        "occlusion_same_role_reset",
        "adaptive",
        [
            S(d(skill=True, rounds=5), 0),
            S(d(skill=True, rounds=4), .5),
            S(Controls(), 1),
            S(Controls(), 1.2),
            S(d(skill=True, rounds=4), 1.5),
            S(d(skill=True, rounds=4), 2),
        ],
    ))
    return out


def test_rotation_matches_baseline():
    if not GOLDEN.exists():
        return
    expected = json.loads(GOLDEN.read_text("utf-8"))
    actual = {name: replay(mode, steps) for name, mode, steps in scenarios()}
    assert set(actual) == set(expected)
    for name, decisions in expected.items():
        assert actual[name] == decisions, name


if __name__ == "__main__":
    data = {name: replay(mode, steps) for name, mode, steps in scenarios()}
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"wrote {len(data)} scenarios to {GOLDEN}")
    sys.exit(0)
