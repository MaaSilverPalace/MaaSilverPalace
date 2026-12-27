"""No input is sent while collecting or discarding candidate observations."""

from dataclasses import replace

import pytest

from msa import jobs
from msa.flow import Manual
from msa.ui_stability import near, stable_pair
from tests.msa_replay import mail_menu
from tests.pipeline_daily_replay import _make_runner, hit, mail_view, pc_esc_menu_view


def test_gap_discards_old_point_and_waits_for_two_new_frames():
    samples = [(496, 544), None, (497, 544), (496, 545)]
    waits = []
    pair = stable_pair(waits.append, samples.__getitem__, lambda a, b: near(a, b, 5))
    assert pair == (samples[2], samples[3])
    assert waits == [.25] * 3


def test_animation_uses_latest_settled_pair_only():
    frames = [(100, 180), (100, 153), (102, 128), (103, 132)]
    pair = stable_pair(lambda _: None, frames.__getitem__, lambda a, b: near(a, b, 4))
    assert pair == (frames[2], frames[3])


def test_persistent_movement_is_bounded():
    reads = []

    def frame(index):
        reads.append(index)
        return index * 20, 544

    assert stable_pair(lambda _: None, frame, lambda a, b: near(a, b, 5)) is None
    assert reads == list(range(6))


def test_unsafe_change_stops_before_a_later_match():
    def check(a, b):
        if a != b:
            raise ValueError("changed")
        return True

    with pytest.raises(ValueError, match="changed"):
        stable_pair(lambda _: None, ["item", "currency", "currency"].__getitem__, check)


@pytest.mark.parametrize("pc", [False, True])
def test_incomplete_first_menu_frame_can_reacquire_a_unique_navigation_control(pc):
    def menu(dx):
        if not pc:
            return mail_menu(hit("邮箱", 1019 + dx, 188, icon="mail"))
        view = pc_esc_menu_view()
        view.hits[-1] = hit("邮箱", 944 + dx, 217, icon="mail")
        return view

    first = menu(0)
    first.hits.pop()
    last = menu(3)
    runner, device, _, _ = _make_runner(
        [menu(-3), replace(first, transition=True), menu(0), last], is_pc=pc
    )
    runner.task = "mail"
    assert runner.press(first, "mail", "邮箱") is last
    assert device.inputs == [last.single("mail").point] and device.captures == 4


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("risk", ["none", "price", "duplicate", "missing", "moving"])
def test_activity_button_gaps_and_conflicts_during_confirmation(pc, risk):
    def sample(x=None, cost="30", duplicate=False):
        view = mail_view(pc=pc)
        if x is not None:
            view.hits.append(hit("查看", x, 500))
        if duplicate:
            view.hits.append(hit("查看", x + 15, 500))
        view.hits.append(hit(cost, 410, 500))
        return view

    def read(page):
        return page.hits[-1].text, jobs.button(page, "查看", 500, 500)

    frames = [sample(500), sample(), sample(501), sample(504)]
    if risk == "price":
        frames[2] = sample(501, "60")
    elif risk == "duplicate":
        frames[1] = sample(500, duplicate=True)
    elif risk == "moving":
        frames = [sample(480), sample(515)] * 3
    elif risk == "missing":
        frames = [sample()]
    runner, device, _, _ = _make_runner(frames, is_pc=pc)
    if risk == "none":
        assert jobs.stable(runner, read) == ("30", (504, 500))
        assert device.captures == 4
    else:
        with pytest.raises(Manual):
            jobs.stable(runner, read)
        assert device.captures <= 6
    assert not device.inputs
