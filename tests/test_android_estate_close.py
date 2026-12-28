"""Android translucent close-button replays. No player screenshot is required."""

from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from msa import entry, estate, screens
from msa.flow import Manual
from msa.vision import ASSETS, View, Vision, as_bgr, icon_edges
from tests.gift_replay import GUEST, bag
from tests.pipeline_daily_replay import _make_runner, estate_board, hit, pc_estate_board


def read_board(x=1185, *, score=.953, problem="", gift=False):
    # The map showed through the outer arms of the gold cross. The full
    # template scored .836, while the centre scored .953 on a normalized frame.
    if gift:
        board = bag(GUEST, selected=problem == "selected")
        board.hits[:] = [h for h in board.hits if h.icon != "close"]
        if problem == "mixed":
            board.hits.append(hit("赠送", 1107, 663))
    else:
        board = pc_estate_board() if problem == "pc" else estate_board()
    if problem == "overlay":
        board.hits.append(hit("是否购买", 640, 350))
    if problem == "wallet":
        board.hits.pop(3)
    reader = Vision.__new__(Vision)
    reader.templates = {"close": [1163, 19, 1208, 65, 1280, 720]}
    icon = Image.open(ASSETS / "templates" / "close.png").convert("RGB")
    core = icon.crop((12, 12, 33, 34))
    reader.edges = {"close": icon_edges(icon)}
    reader._patterns = {"estate_close_core.png": as_bgr(core)}
    frame = Image.new("RGB", screens.BASE, "#805734")
    if problem == "centre_only":
        frame.paste(core, (x - 10, 31))
    else:
        if problem in {"daylight", "obscured"}:
            # Diagonal roof edges behind the translucent button give a
            # .784 outline on this template (.788 on MuMu in daylight).
            roof = Image.new("RGB", icon.size, "#704339")
            lines = ImageDraw.Draw(roof)
            for start in range(-45, 46, 8):
                lines.line((start, 45, start + 45, 0), fill="#dec4ba", width=3)
            icon = Image.blend(roof, icon, .75 if problem == "daylight" else .65)
        frame.paste(icon, (x - 22, 19))
    calls = []

    def recognize(kind, params, data):
        calls.append(params.template[0])
        if params.template == ["close.png"]:
            match = SimpleNamespace(box=(x - 22, 19, 45, 46), score=.98)
            return [match, match] if problem == "multiple_full" else []
        assert params.template == ["estate_close_core.png"]
        match = SimpleNamespace(box=(x - 10, 31, 21, 22), score=score)
        return [match, match] if problem == "multiple_cores" else [match]

    reader.recognize = recognize
    reader._match_templates(board, frame, as_bgr(frame), tuple)
    if problem in {"multiple_full", "wallet", "overlay", "pc", "mixed", "selected"}:
        assert "estate_close_core.png" not in calls
    return board


def test_idle_gift_bag_rechecks_the_cross_after_a_gap():
    # MuMu replay. The moving backdrop lowered the full score to .926,
    # while the central match stayed at .980 with the outline intact.
    first = read_board(gift=True, score=.980)
    home = View(screens.BASE, [hit("菜单", 1188, 47, icon="menu")])
    runner, device, *_ = _make_runner([
        read_board(gift=True, score=.86),
        read_board(1186, gift=True), read_board(1188, gift=True), home,
    ])
    assert entry.unwind(runner, first) is home
    assert device.inputs == [(1188, 42)]


@pytest.mark.parametrize("problem", [
    "multiple_full", "multiple_cores", "overlay", "centre_only", "selected", "mixed",
])
def test_no_recovered_exit_on_ambiguous_or_selected_gift(problem):
    assert not read_board(gift=True, problem=problem).find("close")


def test_estate_exit_rechecks_the_recovered_cross_after_animation_and_uses_latest_centre():
    first = read_board()
    assert first.single("close").template_match
    loading = View(screens.BASE, [], transition=True)
    city = View(screens.BASE, [hit("菜单", 1188, 47, icon="menu")])
    frames = [loading, read_board(1176), read_board(1186), read_board(1190), city]
    runner, device, _, _ = _make_runner(frames)
    runner.task = "estate"
    estate.leave(runner, first)
    assert device.inputs == [(1190, 42)]


@pytest.mark.parametrize("problem", [
    "multiple_full", "multiple_cores", "wallet", "overlay", "centre_only", "pc",
])
def test_estate_close_requires_the_board_and_a_unique_full_outline(problem):
    assert not read_board(problem=problem).find("close")


def test_daylight_estate_rechecks_outline_without_relaxing_the_gift_bag():
    first = read_board(problem="daylight", score=.934)
    assert not read_board(problem="daylight", gift=True).find("close")
    assert not read_board(problem="obscured").find("close")
    home = View(screens.BASE, [hit("菜单", 1188, 47, icon="menu")])
    runner, device, _, _ = _make_runner([
        read_board(problem="obscured"), read_board(problem="daylight", score=.912),
        read_board(1187, problem="daylight", score=.935), home,
    ])
    runner.task = "estate"
    estate.leave(runner, first)
    assert device.inputs == [(1187, 42)]


def test_weak_misplaced_or_moving_close_never_triggers_a_tap():
    assert not read_board(score=.89).find("close")
    assert not read_board(1160).find("close")
    runner, device, _, _ = _make_runner([read_board(x) for x in (1195, 1175) * 3])
    runner.task = "estate"
    with pytest.raises(Manual):
        estate.leave(runner, read_board(1175))
    assert not device.inputs
