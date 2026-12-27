"""Offline recognition of battle objectives, health, progress and transitions."""

import pytest
from PIL import Image, ImageDraw

from msa import combat, screens
from msa.states import identify
from msa.viewport import Viewport
from tests.combat_replay import panel


def test_small_hud_requires_matching_fraction_never_fabricates_victory(monkeypatch):
    small = Image.new("RGB", (854, 480))
    im = Viewport.detect(small).image(small)
    assert not combat.small_goal(None, Image.new("RGB", screens.BASE), "", None)
    outputs = {32: "6/7", 28: ""}
    monkeypatch.setattr(combat, "line", lambda v, crop, box: outputs[crop.width])
    for bad in ("击败所有敌人：110", "击败所有敌人：07", "击败所有政人：67"):
        assert combat.small_goal(None, im, bad, None) is None
    assert combat.small_goal(None, im, "击败所有敌人：67", None).groups() == ("6", "7")
    for mismatch in ("", "67", "617", "0/7", "6/17", "6/7次"):
        outputs[32] = mismatch
        assert combat.small_goal(None, im, "击败所有敌人：67", None) is None
    for goal in ("7/7", "1/1", "0/10", "6/5", "6/0"):
        outputs[32] = goal
        text = "击败所有敌人：" + goal.replace("/", "")
        assert combat.small_goal(None, im, text, None) is None
    outputs[28] = "6/7"
    assert combat.small_goal(None, im, "击败所有敌人：67", None)


def test_fading_objective_requires_prior_total_full_title_and_numeric_slashes(
    monkeypatch,
):
    small = Image.new("RGB", (854, 480))
    im = Viewport.detect(small).image(small)
    outputs = ["7/7", "击败所有敌人：7/7"]

    def read(v, crop, box, *, threshold=0.85):
        if box[0]:
            assert threshold >= 0.95
            return outputs[0]
        return outputs[1]

    monkeypatch.setattr(combat, "line", read)
    text = "击败所有敌人：77"
    assert combat.fading_finish(None, im, text, 7)
    assert combat.fading_finish(None, im, "击败所有敌人：717", 7)
    assert not combat.fading_finish(None, im, "击败所有敌人：67", 7)
    assert not combat.fading_finish(None, im, "击败所有政人：77", 7)
    for total in (0, 1, 6, 10, 17):
        assert not combat.fading_finish(None, im, text, total)
    for bad in ("77", "6/7", "7/17", "717", ""):
        outputs[:] = [bad, "击败所有敌人：7/7"]
        assert not combat.fading_finish(None, im, text, 7)
        outputs[:] = ["7/7", "击败所有敌人：" + bad]
        assert not combat.fading_finish(None, im, text, 7)


def test_stable_meter_needs_slash_and_can_only_reconfirm_known_progress():
    small = Image.new("RGB", (854, 480))
    im = Viewport.detect(small).image(small)
    text = "击败所有敌人：67"
    assert not combat.same_meter(im, text, text, 6, 7)
    ImageDraw.Draw(im).line((233, 219, 228, 234), fill="white", width=2)
    assert combat.same_meter(im, text, text, 6, 7)
    assert not combat.same_meter(im, text, "击败所有敌人：07", 6, 7)
    assert not combat.same_meter(im, text, text, 5, 7)
    assert not combat.same_meter(im, text, text, 6, 8)
    assert not combat.same_meter(im, text, text, -1, 0)
    end = "击败所有敌人：77"
    assert not combat.same_meter(im, end, end, 7, 7)
    im.paste("black", (224, 219, 238, 226))
    assert not combat.same_meter(im, text, text, 6, 7)
    im.paste("white", (224, 219, 238, 236))
    assert not combat.same_meter(im, text, text, 6, 7)


@pytest.mark.parametrize("size", [screens.BASE, (960, 540)])
def test_android_five_digit_life_requires_matching_crops(monkeypatch, size):
    source = Image.new("RGB", size)
    im = Viewport.detect(source).image(source)
    values = {600: "12345/14500", 604: "12345/14500"}
    monkeypatch.setattr(combat, "line", lambda v, im, box: values.get(box[0], ""))
    assert combat.health_text(None, im, False) == "12345/14500"
    values.clear()
    values[600] = "4070/40701"
    assert not combat.health_text(None, im, False)


@pytest.mark.parametrize("name,boss", [("永恒与瞬息", "生与死"), ("告别与焚毁", "灰姑娘")])
def test_android_weekly_goal_matches_the_selected_stage(monkeypatch, name, boss):
    im = Image.new("RGB", screens.BASE)
    view = panel(("", 91, 50, "battle_exit"), ("", 1020, 540, "battle_attack"))
    monkeypatch.setattr(combat, "local_view", lambda *args: view)
    values = {96: f"击败“{boss}”", 582: "09:31.58", 600: "3257/4070"}
    monkeypatch.setattr(combat, "line", lambda v, im, box: values.get(box[0], ""))
    assert combat.scan(None, im, weekly=True, stage=name) == combat.Hud(
        0, 571, (1020, 540), "3257/4070", 1
    )
    other = "告别与焚毁" if name == "永恒与瞬息" else "永恒与瞬息"
    assert combat.scan(None, im, weekly=True, stage=other) is None


@pytest.mark.parametrize("wide,tight,expected", [
    ("5780/9028", "5780/9028", "5780/9028"),
    ("5780/90281", "5780/9028", "5780/90281"),
    ("5780/9028", "5780/9027", ""),
    ("5780/9027", "5780/9027", ""),
    ("", "", ""),
])
def test_android_health_rechecks_a_shared_right_border(monkeypatch, wide, tight, expected):
    image = Image.new("RGB", screens.BASE)
    values = {676: "5780/90281", 679: wide, 672: tight}
    monkeypatch.setattr(combat, "line", lambda _, im, box: values[box[2]])
    assert combat.health_text(None, image, False) == expected


def test_life_skips_impossible_values_and_recovers_from_scaled_border(monkeypatch):
    im = Image.new("RGB", screens.BASE)
    values = {600: "4070/4010", 604: "4070/4070"}
    monkeypatch.setattr(combat, "line", lambda v, im, box: values.get(box[0], ""))
    assert combat.health_text(None, im, False) == "4070/4070"
    small = Image.new("RGB", (960, 540))
    im = Viewport.detect(small).image(small)
    values.update({610: "4070/4080", 602: "4070/40701"})
    assert not combat.health_text(None, im, True)
    values[609] = "4070/4070"
    assert combat.health_text(None, im, True) == "4070/4070"
    values.clear()
    values[609] = "0/4070"
    assert combat.health_text(None, im, True) == "0/4070"


def test_alternate_hud_needs_all_markers_and_health(monkeypatch):
    # Compact synthetic masks, no game art. The alternate path still needs all
    # panels, a numeric life bar, an objective and a running battle clock.
    import numpy as np

    a = np.zeros((720, 1280, 3), dtype=np.uint8)
    for (x, y, side), cells in [
        ((91, 50, 8), [0, 24, 21, 24, 21, 17, 64, 40, 1, 21, 64, 39, 0, 0, 39, 11]),
        (
            (1143, 456, 16),
            [27, 55, 66, 27, 70, 0, 222, 69, 46, 26, 185, 46, 0, 71, 82, 0],
        ),
        (
            (1143, 611, 16),
            [2, 28, 62, 84, 7, 46, 157, 94, 6, 117, 57, 0, 56, 60, 55, 8],
        ),
        (
            (1020, 540, 20),
            [15, 0, 43, 108, 44, 23, 127, 49, 43, 152, 15, 0, 106, 43, 42, 18],
        ),
    ]:
        for k, n in enumerate(cells):
            for i in range(n):
                a[
                    y + (k // 4 - 2) * side + i // side,
                    x + (k % 4 - 2) * side + i % side,
                ] = (218, 196, 136) if x == 91 else (255, 255, 255)
    im = Image.fromarray(a)
    assert combat.alternate_controls(im)
    # A nonstandard character attack glyph with exit, shield and dash still counts.
    alt_arr = a.copy()
    alt_arr[500:580, 980:1060] = 0
    alt_arr[520:560, 1000:1040] = 255
    assert combat.alternate_controls(Image.fromarray(alt_arr))
    for x, y in [(91, 50), (1143, 456), (1143, 611), (1020, 540)]:
        masked = im.copy()
        masked.paste("black", (x - 40, y - 40, x + 40, y + 40))
        assert not combat.alternate_controls(masked)
    assert not combat.alternate_controls(Image.new("RGB", screens.BASE, "white"))
    monkeypatch.setattr(combat, "local_view", lambda *a: panel())
    values = {96: "击败所有敌人：0/10", 582: "01:31.58", 600: "3257/4070"}
    monkeypatch.setattr(combat, "line", lambda v, im, box: values.get(box[0], ""))
    assert combat.scan(None, im) == combat.Hud(0, 91, (1020, 540), "3257/4070")
    for key in list(values):
        text = values.pop(key)
        assert combat.scan(None, im) is None
        values[key] = text
    values.update(
        {
            96: "击败所有敌人：27",
            93: "击败所有敌人：2/7",
            582: "01:31.58100",
            598: "01:31.58",
        }
    )
    assert combat.scan(None, im) == combat.Hud(2, 91, (1020, 540), "3257/4070", 7)
    values[85] = "击败所有敌人：0/7"
    assert combat.scan(None, im).kills == 2
    del values[85]
    for bad in ("击败所有敌人：7/7", "击败所有敌人：2/1", "击败所有敌人：27", ""):
        values[93] = bad
        assert combat.scan(None, im) is None
    values[96] = "击败所有敌人：110"
    values[93] = "击败所有敌人：1/1"
    assert combat.scan(None, im) is None
    values.update({96: "击败所有敌人：0/77", 93: "击败所有敌人：0/7", 214: "0/7"})
    assert combat.scan(None, im).total == 7
    for bad in ["7/7", "0/77", "0/1", ""]:
        values[214] = bad
        assert combat.scan(None, im) is None


def test_transition_is_wait_only():
    from msa.vision import transition_card

    im = Image.new("RGB", screens.BASE)
    draw = ImageDraw.Draw(im)
    for x in (325, 380, 475, 607, 790):
        draw.line((x, 265, x, 455), fill="white")
    assert not transition_card(im)
    draw.line((872, 265, 872, 455), fill="white")
    assert transition_card(im)
    page = panel()
    page.transition = True
    assert identify(page).key == "world_loading" and identify(page).mode == "wait"


def test_objective_trims_trailing_background_glyph_only_with_three_way_agreement(
    monkeypatch,
):
    from PIL import Image

    frame = Image.new("RGB", (1280, 720))
    reads = {
        (96, 213, 264, 243): "击败所有敌人：0/1价",
        (85, 205, 278, 250): "击败所有敌人：0/1A",
        (96, 213, 250, 243): "击败所有敌人：0/1",
    }
    monkeypatch.setattr(combat, "line", lambda _v, _img, box: reads.get(box, ""))
    assert combat.objective(object(), frame, 0, 1) == (0, 1)

    # Trailing digits in wider ROI must never be truncated.
    reads[(85, 205, 278, 250)] = "击败所有敌人：0/10A"
    assert combat.objective(object(), frame, 0, 1) is None
