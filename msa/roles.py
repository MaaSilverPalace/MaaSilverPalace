"""Single role registry and per-role tactics.

Generic frame validity, mode permissions, emergency switching and input sending
stay in :mod:`msa.rotation`. Each role only decides its own moves from this
frame's resources, the previous move and the feedback seen since then.
"""

from __future__ import annotations

from .pc_tactics import AdaptiveCinder, AdaptiveDetective, AmmoFeedback, CastCheck
from .role_tactics import (
    ANDROID,
    BASIC,
    CHARGE,
    CINDER,
    CYNTHIA,
    DETECTIVE,
    FULL,
    PC,
    RECOGNIZE,
    SKILL,
    SKILL_ACTION,
    TINSLEY,
    ULTIMATE,
    ULTIMATE_ACTION,
    WAIT,
    CinderTactics,
    CynthiaTactics,
    DetectiveTactics,
    Move,
    RoleSpec,
    Tactics,
    TinsleyTactics,
    platform,
)

__all__ = [
    "ANDROID", "BASIC", "BY_NAME", "CHARGE", "CINDER", "CYNTHIA", "DETECTIVE", "FULL",
    "PC", "PC_ADAPTIVE", "RECOGNIZE", "ROLES", "SKILL", "SKILL_ACTION", "TACTICS",
    "TINSLEY", "ULTIMATE", "ULTIMATE_ACTION", "WAIT",
    "AdaptiveCinder", "AdaptiveDetective", "AmmoFeedback", "CastCheck", "CinderTactics",
    "CynthiaTactics", "DetectiveTactics", "Move", "RoleSpec", "Tactics", "TinsleyTactics",
    "history_names", "platform", "recognized", "spec", "supported_names", "tactics_for",
]

# Order is the support list shown at the start of a fight. A role without
# verified samples on a platform is never recognized there, so its exclusive
# moves stay closed instead of reusing another role's resource readings.
ROLES = (
    RoleSpec(DETECTIVE, "detective", .4, ((ANDROID, FULL), (PC, FULL))),
    RoleSpec(CINDER, "cinder", 1.1, ((ANDROID, FULL), (PC, FULL))),
    RoleSpec(CYNTHIA, "cynthia", 2.3, ((ANDROID, FULL), (PC, FULL))),
    # Tinsley is registered up front; icons, readings and timing still need
    # verified continuous frames on each platform before capabilities open.
    RoleSpec(TINSLEY, "tinsley", .4, ()),
)
BY_NAME = {spec.name: spec for spec in ROLES}


def spec(role: str) -> RoleSpec | None:
    return BY_NAME.get(role)


def recognized(role: str, pc: bool) -> bool:
    found = BY_NAME.get(role)
    return bool(found and found.supports(platform(pc), RECOGNIZE))


def supported_names(pc: bool) -> tuple[str, ...]:
    pl = platform(pc)
    return tuple(item.name for item in ROLES if item.supports(pl, RECOGNIZE))


def history_names() -> tuple[str, ...]:
    return tuple(item.name for item in ROLES)


TACTICS = {
    DETECTIVE: DetectiveTactics,
    CINDER: CinderTactics,
    CYNTHIA: CynthiaTactics,
    TINSLEY: TinsleyTactics,
}


PC_ADAPTIVE = {DETECTIVE: AdaptiveDetective, CINDER: AdaptiveCinder}


def tactics_for(c, mode=None):
    """Return this platform's strategy, or None when the role is unknown there."""
    role = spec(c.role)
    if role is None or not role.supports(platform(c.pc), RECOGNIZE):
        return None
    factory = TACTICS.get(role.name)
    if mode == "adaptive":
        if not factory or not any(role.supports(platform(c.pc), action)
                                  for action in (SKILL_ACTION, ULTIMATE_ACTION, CHARGE)):
            return None
        if c.pc:
            factory = PC_ADAPTIVE.get(role.name, factory)
    return factory(role) if factory else Tactics(role)
