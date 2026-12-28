"""PC boss health is evidence of ongoing progress, never a victory detector."""
import numpy as np
import pytest
from PIL import Image

from msa import pc_hud
from msa.combat_progress import FightProgress
from msa.flow import Manual
from msa.practice import Practice


def test_default_allows_a_full_arena_and_preserves_explicit_timeouts():
    request = {"mode": "adaptive", "presses": 8, "hold_ms": 65, "interval_ms": 500}
    assert Practice.parse(request).seconds == 300
    for limit in (60, 90, 120, 150, 300, 600):
        assert Practice.parse({**request, "seconds": limit}).seconds == limit


def boss(width):
    screen = np.zeros((720, 1280, 3), dtype=np.uint8)
    screen[[48, 56], 448:832] = 165
    screen[50:55, 448:448 + width] = 220
    return screen


def test_health_bar_needs_borders_and_one_continuous_fill():
    a = boss(244)
    assert pc_hud.boss_health_width(Image.fromarray(a)) == 244
    for image in (boss(0), np.full_like(a, 255), np.zeros_like(a)):
        assert pc_hud.boss_health_width(Image.fromarray(image)) is None
    a[50:55, 510:530] = 0
    assert pc_hud.boss_health_width(Image.fromarray(a)) is None
    a = boss(180)
    a[56] = 0
    assert pc_hud.boss_health_width(Image.fromarray(a)) is None


def test_declining_boss_bar_keeps_verified_battle_active_with_zero_kills():
    p = FightProgress(0, pc=True, weekly=False)
    p.kills = 0
    for t, width in [(1, 384), (1.3, 382), (55, 221), (55.5, 219),
                     (93, 104), (93.6, 101)]:
        p.observe_boss(width, t)
    p.check_stall(105, 1, "adaptive")
    assert p.last_change == 93.6 and p.kills == 0 and p.finish_total is None
    # A heal, repeated damage down to the same level and minor jitter
    # must not refresh the stall clock.
    for t, width in [(139, 210), (139.3, 209), (180, 102), (180.6, 100)]:
        p.observe_boss(width, t)
    with pytest.raises(Manual, match="停在"):
        p.check_stall(194, 1, "adaptive")


@pytest.mark.parametrize("bad", ["blank", "cut", "stale", "flash", "jitter"])
def test_one_low_reading_cannot_extend_the_stall_window(bad):
    p = FightProgress(0, pc=True, weekly=False)
    p.kills = 0
    p.observe_boss(350, .1)
    p.observe_boss(350, .4)
    p.observe_boss(250, 98)
    if bad == "blank":
        p.observe_boss(None, 98.1)
    elif bad == "cut":
        p.interrupt()
    p.observe_boss({"jitter": 346, "flash": 350}.get(bad, 250), 100 if bad == "stale" else 98.5)
    with pytest.raises(Manual, match="停在"):
        p.check_stall(101, 1, "adaptive")
