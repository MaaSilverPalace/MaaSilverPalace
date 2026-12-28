"""Battle strategies shared by the worker and PC probe before vision loads."""

DEFAULT_COMBAT_MODE = "adaptive"

# Daily and single-stage requests need a skill-capable strategy.
_SINGLE_LABELS = {
    "skills": "技能轮换",
    "burst": "角色蓄力",
    "party": "多角色轮换",
    DEFAULT_COMBAT_MODE: "角色适配",
}
MODE_LABELS = {"basic": "实战普攻", **_SINGLE_LABELS}
COMBAT_MODES = tuple(MODE_LABELS)
SINGLE_MODES = tuple(_SINGLE_LABELS)
