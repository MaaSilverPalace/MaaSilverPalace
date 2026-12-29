"""Bound client replay. No desktop, game or actual keyboard events."""

from contextvars import copy_context
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from msa.adb import DeviceError, FocusLost
from msa.pc import PCDevice
from msa.pc_window import TARGET, Channel, Desktop, Window
from msa.rotation import Move
from msa.ui_stability import near, observation_epoch, reset_observations, stable_pair
from msa.viewport import StaleFrame

WINDOW = Window(15, 20, (100, 40), TARGET, True)


@pytest.fixture
def game():
    raw = PCDevice.__new__(PCDevice)
    raw.game = "client"
    raw.emit = Mock()
    raw.desktop = d = Desktop.__new__(Desktop)
    raw.channel = ch = Channel.__new__(Channel)
    state = SimpleNamespace(window=WINDOW, tick=lambda _: None, elapsed=0)
    d.u = u = Mock()
    u.GetAsyncKeyState.return_value = 0
    u.GetForegroundWindow.return_value = WINDOW.hwnd
    u.IsIconic.return_value = False
    u.GetAncestor.return_value = WINDOW.hwnd
    d.executable = Mock(return_value=raw.game)
    d.locate = lambda _: state.window
    d.read = lambda hwnd: state.window if hwnd == WINDOW.hwnd else replace(WINDOW, pid=86, hwnd=hwnd)

    def wait(seconds):
        if seconds:
            state.elapsed += seconds
            state.tick(seconds)

    ch.desktop, ch.window, ch.io = d, WINDOW, Mock()
    ch.wait = raw.wait = wait
    ch.image = lambda: ch.guard() or ch.window
    return raw, state, u


@pytest.mark.parametrize("case", ["minimize", "lost", "moved", "fullscreen"])
def test_resume_needs_two_stable_observations_of_same_client(game, case):
    raw, state, u = game
    moved = replace(WINDOW, origin=(-1920, 0), framed=case != "fullscreen")
    if case == "minimize":
        state.window = replace(WINDOW, size=(0, 0))
        u.IsIconic.return_value = True
    elif case == "lost":
        u.GetForegroundWindow.return_value = 22
    else:
        state.window = moved

    def settle(_):
        u.IsIconic.return_value = False
        u.GetForegroundWindow.return_value = WINDOW.hwnd
        state.window = moved if state.elapsed > .5 else replace(moved, origin=(-1900, 20))

    state.tick = settle
    assert raw.screenshot() == moved
    assert state.elapsed == 1.5
    updates = [c.kwargs.get("mode") for c in raw.emit.call_args_list if c.args == ("info",)]
    assert updates == (["全屏模式"] if case == "fullscreen" else [])
    assert not u.SetForegroundWindow.called and not u.ShowWindowAsync.called
    assert not raw.channel.io.mock_calls
    raw.tap(102, 115)
    pt = u.WindowFromPoint.call_args.args[0]
    assert (pt.x, pt.y) == (-1818, 115)


@pytest.mark.parametrize("assistant", [True, False])
def test_covered_control_forgets_first_pair_and_clicks_only_the_newest_point(game, monkeypatch, assistant):
    raw, state, u = game
    monkeypatch.setenv("MSA_PIPE", "1")
    monkeypatch.setenv("MSA_DESKTOP_PID", "86" if assistant else "95")
    u.GetAncestor.return_value = 44
    state.tick = lambda _: setattr(u.GetAncestor, "return_value", WINDOW.hwnd)
    samples = [(300, 120), (301, 120), (302, 120), (303, 120)]
    pair = stable_pair(lambda _: None, lambda i: raw.screenshot() and samples[i],
                       lambda a, b: near(a, b, 6) and raw.ensure_visible(*b), attempts=2)
    assert pair == tuple(samples[2:])
    assert not raw.channel.io.mock_calls
    raw.tap(*pair[1])
    raw.channel.io.post_click.assert_called_once_with(303, 120)
    assert sum(c.args == ("assistant_occluded",) for c in raw.emit.call_args_list) == assistant


def test_loss_while_capturing_the_second_frame_resets_a_pair(game):
    raw, state, u = game
    state.tick = lambda _: setattr(u.GetForegroundWindow, "return_value", WINDOW.hwnd)

    def read(i):
        if i == 1:
            u.GetForegroundWindow.return_value = 22
        raw.screenshot()
        return i

    assert stable_pair(lambda _: None, read, lambda a, b: True) == (1, 2)
    current = observation_epoch()
    copy_context().run(reset_observations)
    assert observation_epoch() == current


def test_minimize_during_frame_job_prioritizes_reacquiring_the_window(game):
    raw, state, u = game
    ch = raw.channel
    del ch.image

    def minimize():
        u.IsIconic.return_value = True
        return SimpleNamespace(succeeded=False)

    ch.io.post_screencap.return_value.wait.side_effect = minimize
    def restore(_):
        u.IsIconic.return_value = False
        ch.image = lambda: "fresh"

    state.tick = restore
    assert raw.screenshot() == "fresh"
    assert state.elapsed == 1


@pytest.mark.parametrize("cause", ["timeout", "f10", "replaced", "size", "client", "closed"])
def test_resume_is_bounded_and_stops_before_any_input(game, cause):
    raw, state, u = game
    u.GetForegroundWindow.return_value = 22

    def change(_):
        if cause != "timeout":
            u.GetForegroundWindow.return_value = WINDOW.hwnd
        if cause == "f10":
            u.GetAsyncKeyState.return_value = 1
        if cause == "replaced":
            state.window = replace(WINDOW, pid=37)
        if cause == "size":
            state.window = replace(WINDOW, size=(1280, 720))
        if cause == "client":
            raw.desktop.executable.return_value = "other"
        if cause == "closed":
            state.window = None

    state.tick = change
    with pytest.raises(DeviceError, match="F10" if cause == "f10" else None):
        raw.screenshot()
    assert not raw.channel.io.mock_calls
    assert state.elapsed == (60 if cause == "timeout" else 1 if cause == "client" else .5)


@pytest.mark.parametrize("attack", [False, True])
def test_combat_interrupt_releases_before_wait_and_does_not_replay(game, attack):
    raw, state, u = game
    io = raw.channel.io
    press = io.post_touch_down if attack else io.post_key_down
    release = io.post_touch_up if attack else io.post_key_up

    def change(seconds):
        if seconds < .1:
            u.GetForegroundWindow.return_value = 22
        else:
            release.assert_called_once()
            u.GetForegroundWindow.return_value = WINDOW.hwnd

    state.tick = change
    with pytest.raises(StaleFrame):
        raw.combat_action(Move("普攻长按" if attack else "技能长按"), 900)
    with pytest.raises(FocusLost):
        raw.tap(100, 100)
    assert raw.screenshot() == WINDOW
    assert not io.post_click.called
    press.assert_called_once()
    release.assert_called_once()


@pytest.mark.parametrize("motion", ["turn", "walk"])
def test_interrupted_motion_waits_but_never_finishes_the_old_step(game, motion):
    raw, state, u = game
    io = raw.channel.io
    before = observation_epoch()

    def move(seconds):
        if seconds < .1:
            state.window = replace(WINDOW, origin=(320, 80))
        elif motion == "walk":
            io.post_key_up.assert_called_once_with(ord("W"))

    state.tick = move
    getattr(raw, motion)(0, -110, 480)
    assert observation_epoch() != before
    with pytest.raises(FocusLost):
        raw.interact()
    assert raw.screenshot() == state.window
    if motion == "turn":
        io.post_relative_move.assert_called_once()
    else:
        io.post_key_down.assert_called_once_with(ord("W"))
    assert not u.SetForegroundWindow.called


def test_cover_between_verification_and_tap_cannot_replay_the_tap(game):
    raw, state, u = game
    assert raw.ensure_visible(100, 100)
    u.GetAncestor.return_value = 44
    with pytest.raises(FocusLost):
        raw.tap(100, 100)
    assert not raw.channel.io.post_click.called and not state.elapsed
