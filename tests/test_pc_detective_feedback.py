"""Real fight loop, 1080p PC captures and detector, with a scripted OCR clock."""

from dataclasses import replace
from functools import lru_cache
from unittest.mock import Mock

import pytest
from PIL import Image

from msa import combat
from msa.combat_hud import CINDER
from msa.flow import Manual
from msa.practice import Practice
from msa.viewport import BASE, PCFrame, ScreenDevice
from msa.vision import View
from tests.test_pc_detective_hud import detective
from tests.test_pc_rotation import frame

OCR = {
    (619, 108): "02:58.00", (34, 54): "Esc", (50, 167): "击败所有敌人：0/1",
    (1228, 385): "化解", (1205, 412): "闪避",
    (602, 665): "8047/9085", (604, 665): "8047|9085",
}


@lru_cache(maxsize=10)
def capture(value):
    if value == "cinder":
        pixels = frame(CINDER)
    else:
        pixels = detective(0, value if isinstance(value, int) else 4)
    if value == "missing":
        pixels[639:654, 531:616] = 130
    if value == "blank":
        pixels[540:, :] = 0
    if value != "end":
        for x in (625, 632, 646, 653, 665, 672):
            pixels[114:123, x:x + 2] = 255
    return Image.fromarray(pixels).resize((1920, 1080), Image.Resampling.LANCZOS)


def replay(monkeypatch, frames, *, mode="adaptive", weekly=False, latency=.35, interval=500):
    clock = 0.
    index = -1
    scans, actions, captures = {}, [], []
    raw = Mock(is_pc=True)
    runner = Mock(battle_name="告别与焚毁" if weekly else "狼王的狩猎", battle_tier="三阶")
    runner.clock = lambda: clock
    runner.device = ScreenDevice(raw)
    runner.vision.pc = True
    runner.vision.read.return_value = View(BASE, [], pc=True)
    live = combat.Hud(0, 178, (640, 360), "8047/9085", 1)
    frames = [*frames, "end", "end"]
    scan_hud = combat.scan

    def wait(seconds=0):
        nonlocal clock
        clock += seconds

    def screenshot():
        nonlocal index
        index += 1
        captures.append(clock)
        wait(.05)
        value = frames[index]
        return capture(4 if value in ("lost_hud", "rollback", "stale") else value)

    def scan(vision, image, **kwargs):
        assert kwargs["weekly"] == weekly
        scans[index] = isinstance(image, PCFrame)
        value = frames[index]
        if value == "end":
            return replace(live, kills=1)
        wait(.85 if value == "stale" else latency)
        if value == "lost_hud":
            return None
        if value == "rollback":
            return replace(live, seconds=196)
        # Keep the actual timer, objective, hotkeys and life checks.
        return scan_hud(vision, image, **kwargs)

    def send(move, ms):
        assert index in scans, "A meter-only preview cannot send input"
        actions.append((index, move.name, clock))
        wait(ms / 1000)

    runner.wait = wait
    raw.screenshot.side_effect = screenshot
    raw.combat_action.side_effect = send
    monkeypatch.setattr(combat, "scan", scan)
    ocr = {**OCR, (50, 167): "击败“灰姑娘”"} if weekly else OCR
    monkeypatch.setattr(combat, "line", lambda v, im, box, **kw: ocr.get(box[:2], ""))
    combat.fight(runner, Practice(mode=mode, interval_ms=interval))
    assert index == len(frames) - 1
    return actions, scans, captures


def test_only_a_fresh_checked_capture_can_advance_each_part_of_eeae(monkeypatch):
    # First the bullet is still in flight, then ammo changes, then the full HUD
    # confirms it. The short attack must refund both rounds before E3.
    actions, scans, _ = replay(monkeypatch, [5, 5, 5, 4, 4, 3, 3, 5, 5])
    assert [(i, name) for i, name, _ in actions] == [
        (1, "技能"), (4, "技能"), (6, "普攻"), (8, "技能"),
    ]
    assert not set(scans).intersection({2, 3, 5, 7})
    assert all(scans[i] for i in (4, 6, 8))


@pytest.mark.parametrize("role", [5, "cinder"])
def test_regular_verified_role_uses_crops_without_skipping_any_hud_checks(monkeypatch, role):
    def no_full_frame(self):
        pytest.fail("A clear local HUD should not resize the entire frame")

    monkeypatch.setattr(PCFrame, "full", no_full_frame)
    actions, scans, _ = replay(monkeypatch, [role, role])
    assert scans == {0: False, 1: True, 2: True, 3: False}
    assert all(i in scans for i, _, _ in actions)


def test_long_pause_after_first_shot_uses_latest_full_frame_and_stops(monkeypatch):
    # A suspended process can resume with a fresh HUD but an expired encounter.
    clock = 0.

    def wait(seconds=0):
        nonlocal clock
        clock += seconds

    raw = Mock(is_pc=True)
    raw.screenshot.side_effect = [capture(5), capture(5), capture(4)]
    raw.combat_action.side_effect = lambda move, ms: wait(20)
    runner = Mock(battle_name="狼王的狩猎", battle_tier="三阶")
    runner.clock = lambda: clock
    runner.wait = wait
    runner.device = ScreenDevice(raw)
    runner.vision.pc = True
    runner.vision.read.return_value = View(BASE, [], pc=True)
    monkeypatch.setattr(combat, "line", lambda v, im, box, **kw: OCR.get(box[:2], ""))

    with pytest.raises(Manual, match="战斗标志持续消失"):
        combat.fight(runner, Practice(mode="adaptive"))

    raw.combat_action.assert_called_once()
    assert raw.combat_action.call_args.args[0].name == "技能"
    runner.vision.read.assert_called_once()
    image = runner.vision.read.call_args.args[0]
    assert isinstance(image, Image.Image) and image.size == BASE
    assert image.tobytes() == capture(4).resize(BASE, Image.Resampling.LANCZOS).tobytes()


def test_fifth_attack_refund_arriving_after_point_nine_seconds_still_links(monkeypatch):
    # The short A has not landed yet. Stay at zero without firing a reload.
    frames = [2, 2, 1, 1, 0, 0] + [0] * 9 + [2, 2]
    actions, scans, captures = replay(monkeypatch, frames)
    assert [name for _, name, _ in actions] == ["技能", "技能", "普攻", "技能"]
    assert .9 < captures[-4] - actions[2][2] < 1.5
    assert not set(scans).intersection(range(6, len(frames) - 1))
    assert actions[-1][0] == len(frames) - 1


def test_partial_refund_gets_a_full_hud_scan_and_two_fresh_ammo_reads(monkeypatch):
    frames = [6, 6, 5, 5, 4, 4, 5, 6, 6]
    actions, scans, _ = replay(monkeypatch, frames)
    assert 6 in scans and 7 not in scans and 8 in scans
    assert [(i, name) for i, name, _ in actions] == [
        (1, "技能"), (3, "技能"), (5, "普攻"), (8, "技能"),
    ]


def test_red_flash_at_zero_needs_two_clear_recovery_frames(monkeypatch):
    frames = [2, 2, 1, 1, "blank", "blank", 0, 0, 2, 2]
    actions, scans, _ = replay(monkeypatch, frames)
    assert [(i, name) for i, name, _ in actions] == [
        (1, "技能"), (3, "技能"), (7, "普攻"), (9, "技能"),
    ]
    assert not set(scans).intersection({4, 5, 6})
    assert scans[7] and scans[9]


def test_blue_flash_before_late_refund_needs_two_new_readings(monkeypatch):
    # Wolf hunt 9/015. The icon disappeared at +0.82s with three rounds left.
    frames = [5, 5, 4, 4, 3, 3] + [3] * 8 + ["blank", 5, 5]
    actions, scans, captures = replay(monkeypatch, frames)
    assert .8 < captures[14] - actions[2][2] < 1.5
    assert [(i, name) for i, name, _ in actions] == [
        (1, "技能"), (3, "技能"), (5, "普攻"), (16, "技能"),
    ]
    assert 14 not in scans and 15 not in scans and scans[16]


@pytest.mark.parametrize("after", [["cinder"], ["blank"] * 18, ["rollback"]])
def test_lost_or_changed_fight_during_refund_does_not_send_e3(monkeypatch, after):
    actions, scans, _ = replay(monkeypatch, [5, 5, 4, 4, 3, 3, "blank", *after])
    assert [i for i, name, _ in actions if name == "技能"] == [1, 3]
    assert any(7 <= i < 7 + len(after) for i in scans)


def test_empty_pistol_flickers_on_spend_and_refill_and_discards_partial_pairs(monkeypatch):
    frames = [2, 2, 1, 1, 0, "blank", 0, 0, "blank", 0, 2, "blank", 2, 2]
    actions, scans, _ = replay(monkeypatch, frames)
    assert [(i, name) for i, name, _ in actions] == [
        (1, "技能"), (3, "技能"), (7, "普攻"), (13, "技能"),
    ]
    assert not set(scans).intersection({4, 5, 6, 8, 9, 10, 11, 12})


@pytest.mark.parametrize("after", [
    ["blank", 0], ["blank", "cinder", 0], ["blank"] * 12,
])
def test_unconfirmed_zero_or_new_role_never_finishes_the_link(monkeypatch, after):
    actions, scans, _ = replay(monkeypatch, [2, 2, 1, 1, *after])
    assert [i for i, name, _ in actions if name == "技能"] == [1, 3]
    if len(after) == 2:
        assert len(actions) == 2
    if len(after) == 3:
        assert 5 in scans
    if len(after) > 3:
        assert any(4 <= i < 16 for i in scans)


@pytest.mark.parametrize("check", [
    "stale", "lost_hud", "rollback", "cinder", "missing", "blank", 3, 5, "end",
])
def test_changed_or_unsafe_confirmation_never_sends_a_second_shot(monkeypatch, check):
    frames = [5, 5, 4]
    if check != "end":
        frames.append(check)
    actions, scans, _ = replay(monkeypatch, frames)
    assert 2 not in scans and 3 in scans
    assert [i for i, name, _ in actions if name == "技能"] == [1]
    if check in ("stale", "lost_hud", "rollback", "blank", "end"):
        assert len(actions) == 1


def test_late_confirmation_expires_even_if_the_scan_itself_is_fresh(monkeypatch):
    # The full frame takes 780 ms, but follows the first reading by 820 ms.
    actions, scans, _ = replay(monkeypatch, [5, 5, 4, 4], latency=.73)
    assert 2 not in scans and 3 in scans
    assert [name for _, name, _ in actions] == ["技能"]


def test_lost_ammo_reading_needs_two_new_frames_before_resuming(monkeypatch):
    actions, scans, _ = replay(monkeypatch, [5, 5, 4, "missing", 4, 4])
    assert [(i, name) for i, name, _ in actions] == [(1, "技能"), (5, "技能")]
    assert 5 in scans


def test_fast_preview_does_not_shorten_the_configured_input_interval(monkeypatch):
    actions, _, captures = replay(monkeypatch, [5, 5] + [4] * 9, latency=.02, interval=600)
    assert [name for _, name, _ in actions] == ["技能", "技能"]
    assert captures[2] - actions[0][2] < .6
    assert actions[1][2] - actions[0][2] >= .6 - 1e-6


def test_early_pair_is_discarded_if_fight_ends_before_next_input(monkeypatch):
    actions, _, _ = replay(monkeypatch, [5, 5, 4, 4], latency=.02, interval=600)
    assert [name for _, name, _ in actions] == ["技能"]


@pytest.mark.parametrize(("mode", "weekly"), [
    ("basic", False), ("party", True), ("adaptive", True),
])
def test_attack_only_and_weekly_fights_keep_a_scan_per_capture(monkeypatch, mode, weekly):
    actions, scans, captures = replay(monkeypatch, [5, 5, 4, 4], mode=mode, weekly=weekly)
    assert actions
    assert len(scans) == len(captures)
    assert not scans[0]
    assert all(cropped == weekly for i, cropped in scans.items() if i)


@pytest.mark.parametrize("mode", ["adaptive", "party"])
def test_both_strategies_require_full_verification_after_ammo_preview(monkeypatch, mode):
    actions, scans, captures = replay(monkeypatch, [5, 5, 4, 4], mode=mode)
    assert len(captures) == 6 and 2 not in scans and 3 in scans
    assert [(i, name) for i, name, _ in actions] == [(1, "技能"), (3, "技能")]
