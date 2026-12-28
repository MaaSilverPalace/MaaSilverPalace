"""Reward marker detection, steering and camera recovery on Android and PC."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from PIL import Image

from msa import combat_nav, screens
from msa.flow import Manual
from tests.combat_replay import Replay, offer, panel


def test_prize_edges_handle_half_pixel_offsets_and_glow(tmp_path, monkeypatch):
    import numpy as np

    from msa import vision

    monkeypatch.setattr(vision, "USER", tmp_path)
    folder = tmp_path / "templates"
    folder.mkdir()
    # A high-contrast synthetic calibration. No account images are needed.
    pattern = np.random.default_rng(42).choice([40, 220], (26, 35)).astype("float32")
    Image.fromarray(pattern.astype("uint8")).save(folder / "battle_prize.png")
    shifted = sum(np.roll(pattern, (i, j), (0, 1)) for i in (0, 1) for j in (0, -1)) / 4
    live = Image.fromarray((shifted * 0.6 + 95).astype("uint8"))
    frame = Image.new("RGB", screens.BASE)
    frame.paste(live, (715, 106))
    reader = SimpleNamespace()
    assert combat_nav.prize_edges(reader, frame, 715, 106, 35, 26)
    assert not combat_nav.prize_edges(reader, frame, 280, 530, 35, 26)
    assert not combat_nav.prize_edges(reader, frame, 710, 106, 35, 26)


def test_reward_glare_recheck_is_unique_and_uses_original_image(monkeypatch):
    frame = Image.new("RGB", screens.BASE)
    a = SimpleNamespace(box=(715, 106, 35, 26), score=0.59)
    b = SimpleNamespace(box=(280, 530, 35, 26), score=0.96)
    reader = SimpleNamespace(templates={"battle_prize": True})
    seen = []

    def verify(vision, image, *box):
        assert image is frame
        seen.append(box)
        return box == a.box

    monkeypatch.setattr(combat_nav, "prize_edges", verify)
    results = iter([[], [a, b], [a, b]])
    reader.recognize = lambda *args: next(results)
    assert combat_nav.marker(reader, frame) == (732, 119)
    assert seen == [a.box, b.box]
    assert combat_nav.marker(reader, frame) is None


@pytest.mark.parametrize("x", [279, 1001])
def test_reward_near_corner_needs_a_pair_then_reacquires(monkeypatch, x):
    home = panel(("菜单", 1188, 47, "menu"))
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    markers = iter([(x, 194), None, (x, 194), (x, 194), (196, 264), (196, 264)])
    monkeypatch.setattr(combat_nav, "marker", lambda *a: next(markers))
    replay = Replay(*([home] * 6), end, end, offer())
    combat_nav.follow(replay.runner())
    first, second, tap = replay.actions
    assert first[:3] == second[:3] == ("gesture", 735, 309)
    assert (first[3] - 735) * (x - 640) > 0
    assert 0 < 735 - second[3] < abs(first[3] - 735)
    assert tap == ("tap", 757, 379)


@pytest.mark.parametrize("sign", [1, -1])
def test_side_pin_small_drift_rechecks_before_one_correction(monkeypatch, sign):
    home = panel(("菜单", 1188, 47, "menu"))
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    # First three positions from the failed 英雄的道路 run. The rest simulate recovery.
    path = [(919, 158), (1051, 229), (1049, 227), (1049, 227), (704, 155)]
    pins = iter((640 + sign * (x - 640), y) for x, y in path for _ in range(2))
    monkeypatch.setattr(combat_nav, "marker", lambda *args: next(pins))
    replay = Replay(*([home] * 10), end, end, offer())
    combat_nav.follow(replay.runner())
    assert [sign * (a[3] - 735) for a in replay.actions[:3]] == [64, 61, 79]
    assert replay.actions[3][:3] == ("gesture", 225, 570)
    assert replay.actions[4:] == [("tap", 757, 379)]


def test_turn_distinguishes_camera_movement_from_a_frozen_pin():
    import numpy as np

    rng = np.random.default_rng(42)
    scene = rng.integers(0, 200, (90, 160), dtype=np.uint8)
    def frame(a):
        return Image.fromarray(a).resize((1280, 720), Image.Resampling.NEAREST)

    for moved in (True, False):
        turn = combat_nav.RewardTurn()
        assert turn.adjust(1051, 229, image=frame(scene)) > 0
        after = frame(np.roll(scene, 12, axis=1) if moved else scene + 20)
        assert turn.adjust(1051, 229, image=after) is None
        assert bool(turn.adjust(1051, 229, image=after)) == moved
        if moved:
            assert turn.adjust(1051, 229, image=frame(scene)) is None
            assert turn.adjust(1051, 229, image=frame(scene)) == 0


def test_stuck_corner_marker_cannot_trigger_repeated_camera_swipes(monkeypatch):
    home = panel(("菜单", 1188, 47, "menu"))
    monkeypatch.setattr(combat_nav, "marker", lambda *a: (279, 194))
    replay = Replay(*([home] * 8))
    with pytest.raises(Manual, match="不会重开"):
        combat_nav.follow(replay.runner())
    assert len(replay.actions) == 1
    assert replay.actions[0][:3] == ("gesture", 735, 309)
    assert replay.actions[0][3] < 735


@pytest.mark.parametrize("digits", [(None, None), ("4m", "14m"), ("30m", "1m"), ("2m", "12m")])
def test_reward_pin_drives_each_step_without_meter_ocr(monkeypatch, digits):
    def field(text, x, y):
        rows = [("菜单", 1188, 47, "menu")]
        if text:
            rows.append((text, x, y + 26))
        return panel(*rows)

    # A side pin moves up as the camera turns. Even two inconsistent OCR
    # readings below the same pin must have no effect on steering or timing.
    points = [(176, 356), (177, 300), (229, 228), (501, 160), (530, 135)]
    pins = iter(pt for pt in points for _ in digits)
    frames = [field(text, x, y) for x, y in points for text in digits]
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    monkeypatch.setattr(combat_nav, "marker", lambda *a: next(pins))
    monkeypatch.setattr(combat_nav, "line", lambda *a, **k: pytest.fail("Unexpected distance OCR"))
    replay = Replay(*frames, end, end, offer())
    combat_nav.follow(replay.runner())
    assert [a[3] - 735 for a in replay.actions[:3]] == [-107, -122, -124]
    assert replay.actions[3:] == [
        ("gesture", 225, 570, 201, 460, 780),
        ("gesture", 225, 570, 206, 460, 480),
        ("tap", 757, 379),
    ]


def test_reward_pin_stops_for_a_frozen_view_even_if_digits_change(monkeypatch):
    monkeypatch.setattr(combat_nav, "marker", lambda *a: (618, 170))
    frames = [
        panel(("菜单", 1188, 47, "menu"), (f"{n}m", 618, 196))
        for n in (14, 14, 11, 11, 8, 8)
    ]
    replay = Replay(*frames)
    with pytest.raises(Manual, match="奖励标记.*连续未移动.*不会重开"):
        combat_nav.follow(replay.runner())
    assert replay.actions == [("gesture", 225, 570, 221, 460, 780)] * 2


def _reward_world(terrain):
    image = Image.new("RGB", (1280, 720))
    image.paste(Image.fromarray(terrain), (139, 65))
    return image


def test_android_top_pin_uses_minimap_motion_until_reward_prompt(monkeypatch):
    import numpy as np

    # The HUD pin reaches the upper arc, vanishes, then returns almost unchanged.
    points = [(618, 154), (621, 135), (622, 119), (623, 115), (623, 115),
              (633, 115), (633, 115), None, (631, 115)]
    ground = np.random.default_rng(15).integers(30, 175, (104, 104), dtype=np.uint8)
    home = panel(("菜单", 1188, 47, "menu"))
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    frames, pins = [], []
    for i, point in enumerate(points):
        frame = _reward_world(np.roll(ground, (i * 2, -i), axis=(0, 1)))
        frames.extend([frame, frame])
        pins.extend([point, point])
    markers = iter(pins)
    monkeypatch.setattr(combat_nav, "marker", lambda *_: next(markers))
    arrived = Image.new("RGB", (1280, 720))
    replay = Replay(*frames, arrived, arrived)
    replay.read = lambda image: end if image is arrived else home
    assert combat_nav.follow_to_reward(replay.runner()) == ("arrived", 757, 379)
    assert len(replay.actions) == len(points) - 1
    assert all(a[:3] == ("gesture", 225, 570) for a in replay.actions)


@pytest.mark.parametrize("walks", [True, False])
def test_pc_rear_pin_turns_do_not_spend_steps_and_short_steps_recheck_map(monkeypatch, walks):
    import numpy as np

    # 英雄四阶: five turns, then 15 steps with the last few pins almost fixed.
    points = [(1009, 467), (1108, 334), (1082, 263), (1021, 208), (854, 142),
              (621, 143), (615, 154), (604, 151), (584, 139), (572, 124),
              (567, 121), (564, 121), (561, 121)] + [(560, 121)] * 7
    terrain = np.random.default_rng(36).integers(20, 200, (92, 92), dtype=np.uint8)
    home = replace(panel(("菜单", 1188, 47, "menu")), pc=True)
    end = replace(panel(("菜单", 1188, 47, "menu"), ("F", 682, 374),
                        ("领取奖励", 733, 374)), pc=True)
    frames = []
    for i in range(len(points)):
        image = Image.new("RGB", (1280, 720))
        displacement = 2 * (max(0, i - 5) // 2) if walks else 0
        image.paste(Image.fromarray(np.roll(terrain, -displacement, axis=0)), (81, 49))
        frames.extend([image, image])
    markers = iter(point for point in points for _ in range(2))
    monkeypatch.setattr(combat_nav, "marker", lambda *_: next(markers))
    replay = Replay(*frames, end, end)
    replay.is_pc = True
    replay.read = lambda image: end if image is end else home
    replay.turn = lambda *args: replay.actions.append(("turn", *args))
    replay.walk = lambda *args: replay.actions.append(("walk", *args))
    if walks:
        assert combat_nav.follow_to_reward(replay.runner()) == ("arrived", 733, 374)
    else:
        with pytest.raises(Manual, match="连续未移动"):
            combat_nav.follow_to_reward(replay.runner())
    assert [a[0] for a in replay.actions] == ["turn"] * 5 + ["walk"] * (15 if walks else 7)


def test_android_minimap_rejects_brightness_arrow_single_patch_and_rotation():
    import numpy as np

    ground = np.random.default_rng(16).integers(25, 170, (104, 104), dtype=np.uint8)
    before = combat_nav._reward_minimap(_reward_world(ground))
    moved = np.roll(ground, (2, -1), axis=(0, 1))
    assert combat_nav._minimap_shift(before, moved.astype(np.float32) + 25) == (-1, 2)
    changed = ground.copy()
    changed[:40, :40] = moved[:40, :40]
    changed[40:64, 40:64] = 255
    for after in (changed, ground + 25, np.rot90(ground), np.zeros_like(ground)):
        assert combat_nav._minimap_shift(before, combat_nav._reward_minimap(_reward_world(after))) is None


def test_android_top_pin_does_not_count_tilt_as_walking(monkeypatch):
    import numpy as np

    home = panel(("菜单", 1188, 47, "menu"))
    monkeypatch.setattr(combat_nav, "marker", lambda *_: (633, 115))
    terrain = np.random.default_rng(17).integers(0, 200, (104, 104), dtype=np.uint8)
    first = _reward_world(terrain)
    after_tilt = _reward_world(np.roll(terrain, 2, axis=0))
    replay = Replay(*([first] * 4 + [after_tilt] * 2))
    replay.read = lambda _: home
    with pytest.raises(Manual, match="连续未移动"):
        combat_nav.follow_to_reward(replay.runner())
    assert [a[:3] for a in replay.actions] == [("gesture", 225, 570), ("gesture", 714, 219)]


def test_reward_pin_disappearance_resets_pair_and_never_drives_from_text(monkeypatch):
    field = panel(("菜单", 1188, 47, "menu"), ("12m", 643, 180))
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    pins = iter([(643, 154), None, (643, 154), (711, 150), None])
    monkeypatch.setattr(combat_nav, "marker", lambda *a: next(pins))
    replay = Replay(*([field] * 5), end, end, offer())
    combat_nav.follow(replay.runner())
    assert replay.actions == [("tap", 757, 379)]


def test_reward_pin_rechecks_after_camera_and_reverse_before_interacting(monkeypatch):
    field = panel(("菜单", 1188, 47, "menu"))
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    pins = iter([(640, 116)] * 4 + [(640, 547)] * 2 + [None])
    monkeypatch.setattr(combat_nav, "marker", lambda *a: next(pins))
    replay = Replay(*([field] * 6), end, field, end, end, offer())
    combat_nav.follow(replay.runner())
    assert replay.actions == [
        ("gesture", 225, 570, 225, 460, 480),
        ("gesture", 714, 219, 713, 478, 480),
        ("gesture", 225, 570, 225, 678, 360),
        ("tap", 757, 379),
    ]


def test_reward_pin_pc_steers_by_shoulder_and_uses_interact_once(monkeypatch):
    field = replace(panel(("菜单", 1188, 47, "menu")), pc=True)
    end = replace(panel(("菜单", 1188, 47, "menu"), ("F", 682, 374), ("领取奖励", 733, 374)), pc=True)
    pins = iter([(276, 199)] * 2 + [(535, 175)] * 2 + [(498, 130)] * 2)
    monkeypatch.setattr(combat_nav, "marker", lambda *a: next(pins))
    replay = Replay(*([field] * 6), end, end, offer())
    replay.is_pc = True
    replay.turn = lambda *args: replay.actions.append(("turn", *args))
    replay.walk = lambda *args: replay.actions.append(("walk", *args))
    replay.interact = lambda: replay.actions.append(("F",))
    combat_nav.follow(replay.runner())
    assert replay.actions == [
        ("turn", -4200, 0, 400),
        ("walk", 0, -110, 430),
        ("walk", -6, -110, 230),
        ("F",),
    ]


def test_pc_turn_tracks_pin_around_the_top_arc_then_slows_down(monkeypatch):
    field = replace(panel(("菜单", 1188, 47, "menu")), pc=True)
    end = replace(panel(("菜单", 1188, 47, "menu"), ("F", 682, 374), ("领取奖励", 733, 374)), pc=True)
    # PC positions from the rooftop: projected error grows until the camera
    # passes the edge of the map, then the pin starts moving inwards again.
    points = [(705, 120), (808, 132), (887, 151), (933, 166), (956, 174),
              (969, 180), (980, 186), (1009, 202), (997, 194), (938, 168),
              (825, 149), (701, 161), (602, 165), (596, 119)]
    pins = iter(p for p in points for _ in range(2))
    monkeypatch.setattr(combat_nav, "marker", lambda *a: next(pins))
    replay = Replay(*([field] * (2 * len(points))), end, end, offer())
    replay.is_pc = True
    replay.turn = lambda *args: replay.actions.append(("turn", *args))
    replay.walk = lambda *args: replay.actions.append(("walk", *args))
    replay.interact = lambda: replay.actions.append(("F",))
    combat_nav.follow(replay.runner())
    # The upper arc (y <= 160) uses smaller corrections. Only the side
    # segment calls for full turns before the marker returns towards centre.
    assert replay.actions[3:10] == [("turn", 4200, 0, 400)] * 7
    for action in replay.actions[:3] + replay.actions[10:12]:
        assert action[0] == "turn" and 0 < action[1] <= 3200 and action[2:] == (0, 400)
    assert [a[0] for a in replay.actions[12:]] == ["walk", "walk", "F"]


def test_wide_rear_pin_allows_progress_beyond_twelve_turns(monkeypatch):
    import numpy as np

    # A full-screen 21:9 trace continued moving after the twelfth pan.
    points = [(627, 118), (689, 119), (753, 122), (807, 126), (848, 130),
              (884, 135), (916, 140), (944, 145), (968, 150), (987, 154),
              (1050, 171), (1040, 168), (967, 150), (852, 137), (691, 155), (602, 158)]
    pins = iter(p for p in points for _ in range(2))
    monkeypatch.setattr(combat_nav, "marker", lambda *_: next(pins))
    scene = Image.new("RGB", (1280, 720))
    scene.info["msa_field_bgr"] = np.zeros((720, 1720, 3), dtype=np.uint8)
    home = replace(panel(("菜单", 1188, 47, "menu")), pc=True)
    end = replace(panel(("菜单", 1188, 47, "menu"), ("F", 682, 374), ("领取奖励", 733, 374)), pc=True)
    replay = Replay(*([scene] * (2 * len(points))), end, end)
    replay.read = lambda frame: end if frame is end else home
    replay.is_pc = True
    replay.turn = lambda *args: replay.actions.append(("turn", *args))
    replay.walk = lambda *args: replay.actions.append(("walk", *args))
    assert combat_nav.follow_to_reward(replay.runner()) == ("arrived", 733, 374)
    assert [action[0] for action in replay.actions] == ["turn"] * 15 + ["walk"]
    assert replay.actions[0][1] < 3200 and replay.actions[1][1] == 4200
    assert replay.actions[-2][1] < 3200


def test_reward_marker_never_steers_through_menu_gate_or_popup(monkeypatch):
    monkeypatch.setattr(combat_nav, "marker", lambda *a: (279, 194))
    for other in [
        ("邮件", 78, 248, "mail"),
        ("开启历练", 756, 379),
        ("确认购买", 740, 544),
    ]:
        view = panel(("菜单", 1188, 47, "menu"), other)
        assert combat_nav.waypoint(None, None, view) is None


def test_reward_steering_follows_live_marker_and_recovers_from_overshoot(monkeypatch):
    home = panel(("菜单", 1188, 47, "menu"))
    right = panel(("菜单", 1188, 47, "menu"), ("12m", 883, 267))
    center = panel(("菜单", 1188, 47, "menu"), ("12m", 688, 275))
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 755, 378))
    points = iter([(1079, 257)] * 2 + [(883, 241)] * 2 + [(688, 249)] * 2)
    monkeypatch.setattr(combat_nav, "marker", lambda *args: next(points))
    replay = Replay(home, home, right, right, center, center, end, end, offer())
    combat_nav.follow(replay.runner())
    a, b, walk, tap = replay.actions
    assert 735 < b[3] < a[3] < 870
    assert walk[:3] == ("gesture", 225, 570) and walk[3] > 225
    assert tap == ("tap", 755, 378)
    turn = combat_nav.RewardTurn()
    initial = turn.adjust(1079, 257)
    assert -initial < turn.adjust(196, 264) < 0
