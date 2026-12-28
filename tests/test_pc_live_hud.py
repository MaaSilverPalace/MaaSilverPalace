"""PC combat HUD replay without a client or an OCR engine."""

from dataclasses import replace
from unittest.mock import Mock

import pytest
from PIL import Image

from msa import combat, pc_hud, screens
from tests.test_pc_layout import page

CLOCK = (619, 108)
ESC = (34, 54)
GOAL = (50, 167)
PARRY, DODGE = (1228, 385), (1205, 412)
HP, SECOND_HP = (602, 665), (604, 665)
TIMER_AREA = (622, 112, 676, 125)
ACTIVE = combat.Hud(2, 174, (640, 360), "8238/8657", 10)


@pytest.fixture
def arena(monkeypatch):
    image = Image.new("RGB", screens.BASE, "black")
    for x in (625, 632, 646, 653, 665, 672):
        image.paste("white", (x, 114, x + 2, 123))
    vision = Mock()
    vision.read.return_value = page()
    rows = {
        CLOCK: "02:54.74", ESC: "Esc", GOAL: "击败所有敌人：2/10",
        PARRY: "化解", DODGE: "闪避", HP: "8238/8657", SECOND_HP: "8238|8657",
    }

    def line(_, frame, box, **kwargs):
        assert frame is image
        return rows.get(box[:2], "")

    monkeypatch.setattr(combat, "line", line)
    return vision, image, rows


def full_scan(vision, image, expected=10, **kwargs):
    cache = {}
    hud = pc_hud.scan(vision, image, expected, view_out=cache, **kwargs)
    vision.read.assert_called_once_with(image)
    assert cache["view"] is vision.read.return_value
    return hud


def test_live_scan_handles_shifted_controls_and_split_objective_without_full_read(arena):
    vision, image, rows = arena
    cache = {}
    assert pc_hud.scan(vision, image, 0, view_out=cache) == ACTIVE
    rows[(1188, 385)] = rows.pop(PARRY)
    rows[(1165, 412)] = rows.pop(DODGE)
    rows.pop(ESC)
    rows[(32, 54)] = "ESC"
    rows.pop(GOAL)
    rows[(51, 169)], rows[(143, 169)] = "击败所有敌人：", "3/10"
    rows[CLOCK] = "02:53.64"
    assert pc_hud.scan(vision, image, 10, view_out=cache) == replace(ACTIVE, kills=3, seconds=173)
    vision.read.assert_not_called()
    assert not cache


@pytest.mark.parametrize("view", [
    replace(page(), dark=True), replace(page(), transition=True),
    page(("确认", 642, 445)), page(("领取奖励", 713, 510)),
])
def test_dimmed_timer_rechecks_the_scene_even_if_all_captions_are_readable(arena, view):
    vision, image, _ = arena
    image.paste("white", (0, 0, *image.size))
    image.paste((190, 190, 190), TIMER_AREA)
    vision.read.return_value = view
    assert pc_hud._live_hud(vision, image, 10) is None
    assert full_scan(vision, image) is None


@pytest.mark.parametrize("glare", [(649, 118, 650, 119), (646, 114, 653, 123), TIMER_AREA])
def test_timer_glare_cannot_hide_a_confirmation_dialog_from_live_scan(arena, glare):
    vision, image, _ = arena
    image.paste((190, 190, 190), TIMER_AREA)
    image.paste("white", glare)
    vision.read.return_value = page(("确认", 642, 445))
    # All mocked local readings remain valid behind the dialog.
    assert full_scan(vision, image) is None


@pytest.mark.parametrize("key,reading", [
    (CLOCK, "00:00.00"), (CLOCK, "05:01.50"), (CLOCK, ""),
    (GOAL, ""), (GOAL, "击败所有敌人：2/9"), (GOAL, "击败所有敌人：11/10"),
    (SECOND_HP, ""), (SECOND_HP, "8237/8657"), (DODGE, ""),
])
def test_missing_or_conflicting_data_cannot_reuse_a_previous_hud(arena, key, reading):
    vision, image, rows = arena
    assert pc_hud.scan(vision, image, 10, view_out={}) == ACTIVE
    rows[key] = reading
    assert full_scan(vision, image) is None


def test_missing_exit_key_rechecks_full_scene_then_resumes_local_scans(arena):
    vision, image, rows = arena
    rows.pop(ESC)
    vision.read.return_value = page(("取消", 508, 462))
    assert full_scan(vision, image) is None
    rows[ESC] = "esc"
    assert pc_hud.scan(vision, image, 10, view_out={}) == ACTIVE
    vision.read.assert_called_once_with(image)


def test_slow_hud_fallback_does_not_reread_crops_or_keep_them_across_captures(arena, monkeypatch):
    vision, image, rows = arena
    line = Mock(wraps=combat.line)
    monkeypatch.setattr(combat, "line", line)
    rows[SECOND_HP] = "8237/8657"
    assert full_scan(vision, image) is None
    boxes = [call.args[2][:2] for call in line.call_args_list]
    for box in (CLOCK, GOAL, PARRY, DODGE, HP, SECOND_HP):
        assert boxes.count(box) == 1
    # A new scan may even receive a recycled image buffer.
    rows[SECOND_HP], rows[CLOCK] = "8238/8657", "02:53.64"
    assert pc_hud.scan(vision, image, 10, view_out={}) == replace(ACTIVE, seconds=173)


def test_missing_parry_can_recover_from_complete_full_screen_hotkeys(arena):
    vision, image, rows = arena
    rows.pop(PARRY)
    vision.read.return_value = page(
        ("E", 920, 645), ("Q", 983, 645), ("击败所有敌人：3/10", 152, 183),
        ("02:50.74", 640, 117), ("8150/8657", 640, 668),
    )
    assert full_scan(vision, image) == replace(ACTIVE, kills=3, seconds=170, hp="8150/8657")


@pytest.mark.parametrize("expected,timer,result", [
    (10, "00:13.40", replace(ACTIVE, kills=10, seconds=13)),
    (10, "", combat.Hud(10, total=10)), (0, "", None), (9, "", None),
])
def test_finished_objective_requires_full_read_and_matching_known_total_after_fade(
    arena, expected, timer, result,
):
    vision, image, rows = arena
    rows[GOAL], rows[CLOCK] = "击败所有敌人：10/10", timer
    assert full_scan(vision, image, expected) == result


@pytest.mark.parametrize("goal,timer,result", [
    ("击败“灰姑娘”", "09:55.77", combat.Hud(0, 595, (640, 360), "8238/8657", 1)),
    ("击败“生与死”", "09:55.77", None), ("击败所有敌人：0/1", "02:54.74", None),
])
def test_weekly_always_checks_boss_and_weekly_clock(arena, goal, timer, result):
    vision, image, rows = arena
    rows[GOAL], rows[CLOCK] = goal, timer
    assert full_scan(vision, image, 0, weekly=True, stage="告别与焚毁") == result
    vision.read.reset_mock()
    cache = {}
    assert pc_hud.scan(vision, image, 1, weekly=True, stage="告别与焚毁", view_out=cache) == result
    assert vision.read.call_count == int(result is None)
    assert bool(cache) == (result is None)


@pytest.mark.parametrize("missing", [CLOCK, ESC, PARRY, SECOND_HP])
def test_weekly_only_skips_full_scan_with_complete_live_controls(arena, missing):
    vision, image, rows = arena
    rows[GOAL], rows[CLOCK] = "击败“生与死”", "09:55.77"
    rows.pop(missing)
    full_scan(vision, image, 1, weekly=True, stage="永恒与瞬息")


def test_caller_without_scene_cache_still_reads_full_frame(arena):
    vision, image, _ = arena
    vision.read.return_value = page(("确认", 642, 445))
    assert pc_hud.scan(vision, image, 10) is None
    vision.read.assert_called_once_with(image)


@pytest.mark.parametrize("bad", ["", "first", "suffix", "fraction", "total", "complete"])
def test_skill_tint_only_recovers_an_existing_live_objective(arena, bad):
    vision, image, rows = arena
    count = "1/1" if bad == "complete" else "0/1"
    rows[GOAL] = "请微所有敌人：" + count
    rows[51, 168] = "请双所有敌人：" + ("0/7" if bad == "first" else count)
    rows[79, 168] = "所有敌人：" + ("" if bad == "suffix" else count)
    rows[144, 171] = "0/7" if bad == "fraction" else count
    assert pc_hud._objective(vision, image) is None
    result = pc_hud._live_hud(vision, image, 2 if bad == "total" else 1)
    assert result == (None if bad else replace(ACTIVE, kills=0, total=1))
