"""Battle strategies shared by the worker and PC probe before vision loads."""

DEFAULT_COMBAT_MODE = "adaptive"

MODE_LABELS = {
    DEFAULT_COMBAT_MODE: "角色适配",
    "party": "多角色轮换",
}
COMBAT_MODES = tuple(MODE_LABELS)
# An older queue explicitly limited to basic attacks must not gain skill inputs.
# This is a read-only compatibility value, never offered in the picker or CLI.
SAVED_MODES = (*COMBAT_MODES, "basic")


def saved_mode(value):
    """Migrate old solo tactics without enabling swaps or changing spending."""
    return DEFAULT_COMBAT_MODE if value in ("skills", "burst") else value
