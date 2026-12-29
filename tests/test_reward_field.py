"""Offline Android reward handoff when the menu icon is unreadable."""

from dataclasses import replace

import pytest

from msa import combat, combat_nav
from msa.dungeons import GROUP_BY_NAME
from msa.flow import Manual
from msa.practice import Practice
from tests.combat_replay import (
    Replay,
    defeat_page,
    field_after_combat,
    hit,
    offer,
    panel,
)

PROMPT = ("领取奖励", 757, 379)


def _orbit(x=208, *, center=True, background=None):
    from PIL import Image, ImageDraw

    im = background.convert("RGB") if background else Image.new("RGB", (1280, 720), (29, 41, 66))
    draw = ImageDraw.Draw(im)
    draw.ellipse((x-22, 283, x+22, 297), outline=(204, 218, 252), width=2)
    if center:
        draw.ellipse((x-4, 286, x+4, 294), fill=(246, 247, 255))
    return im


def test_pc_left_glow_requires_a_clear_world_and_a_distinct_center():
    from msa.combat_reward_view import pc_reward_glow
    from tests.test_pc_gate_arrival import world

    assert pc_reward_glow(_orbit(), world()) == (208, 290)
    assert not pc_reward_glow(_orbit().crop((0, 0, 1024, 576)), world())
    assert not pc_reward_glow(_orbit(center=False), world())
    assert not pc_reward_glow(_orbit(530, background=_orbit()), world())
    assert not pc_reward_glow(_orbit(), replace(world(), transition=True))
    for label in ("F", "领取奖励", "对话", "开启历练", "确认购买", "消耗精力：30"):
        assert not pc_reward_glow(_orbit(), world((label, 733, 375)))


def test_clear_pc_field_on_bright_plaza_checks_all_three_corners():
    from msa.combat_reward_view import clear_pc_field
    from tests.test_pc_layout import page

    field = page(("Alt", 1225, 68), ("Enter", 84, 687), ("Ctrl", 1229, 662))
    assert clear_pc_field(field)
    for i in range(3):
        assert not clear_pc_field(replace(field, hits=field.hits[:i] + field.hits[i+1:]))
    for label in ("购买", "F", "领取奖励", "开启历练"):
        assert not clear_pc_field(replace(field, hits=[*field.hits, hit(label, 730, 375)]))


def test_distant_pc_orbit_with_sky_glare_and_a_brief_gap(monkeypatch):
    from PIL import ImageDraw

    def field(x):
        im = _orbit(x)
        ImageDraw.Draw(im).rectangle((355, 144, 368, 151), fill=(204, 218, 252))
        return im

    frames = [field(x) for x in (634, 638)] + [_orbit(center=False)]
    assert not _glow_route(monkeypatch, frames)
    frames += [field(x) for x in (638, 637, 639, 638)]
    assert _glow_route(monkeypatch, frames) == [("turn", 824, 0, 400)]


def _glow_route(monkeypatch, frames, markers=None, *, won=True, interrupt=None):
    from tests.test_pc_gate_arrival import world

    end = world(("F", 633, 374), ("领取奖励", 732, 374))
    replay = Replay(*frames, end, end)
    replay.is_pc = True
    replay.turn = lambda *args: replay.actions.append(("turn", *args))
    replay.walk = lambda *args: replay.actions.append(("walk", *args))
    replay.read = lambda im: im if im is end else world()
    if interrupt is not None:
        from msa.ui_stability import reset_observations

        def capture():
            index, frame = next(sequence)
            if index == interrupt:
                reset_observations()
            return frame

        sequence = enumerate(replay.frames)
        replay.screenshot = capture
    pins = iter(markers or [None] * len(frames))
    monkeypatch.setattr(combat_nav, "marker", lambda *_: next(pins))
    runner = replay.runner()
    runner.reward_search = combat_nav.RewardSearch()
    runner.reward_search.verified_win = won
    assert combat_nav.follow_to_reward(runner) == ("arrived", 732, 374)
    return replay.actions


@pytest.mark.parametrize("case", ["verified", "no_win", "missing", "flicker", "single_pin"])
def test_pc_frozen_glow_allows_only_one_camera_move(monkeypatch, case):
    points = [208, 207, None, 209, 207, 208, 210] + [208] * 5
    if case == "flicker":
        points = [189, 230] * 6
    frames = [_orbit(x) if x else _orbit(center=False) for x in points]
    markers = [None] * len(frames)
    if case == "single_pin":
        markers[5] = (510, 250)
    if case == "verified":
        # One hit interrupted by a missing frame cannot trigger a step.
        markers.extend([(450, 241), None, (541, 242), (548, 240)])
        frames.extend([_orbit()] * 4)
    expected = []
    if case in ("verified", "missing", "single_pin"):
        expected.append(("turn", -2100, 0, 400))
    if case == "verified":
        expected.append(("walk", 2, -110, 430))
    assert _glow_route(monkeypatch, frames, markers, won=case != "no_win") == expected


@pytest.mark.parametrize("x,turn", [(208, -2100), (838, 2100)])
@pytest.mark.parametrize("feedback", ["ok", "opposite", "flat", "lost", "interrupted"])
def test_pc_orbit_only_steers_on_verified_pan_feedback(monkeypatch, x, turn, feedback):
    before, after = _scenery()
    if feedback == "flat":
        after = before
    target = (x + (40 if turn > 0 else -40)) if feedback == "opposite" else 540
    frames = [_orbit(x, background=before)] * 4
    frames.extend([_orbit(target, background=after, center=feedback != "lost")] * 6)
    actions = _glow_route(monkeypatch, frames, interrupt=4 if feedback == "interrupted" else None)
    expected = [("turn", turn, 0, 400)]
    if feedback == "ok":
        expected.append(("walk", 0, -110, 230))
    assert actions == expected


def test_pc_pin_lost_in_glare_needs_new_orbit_evidence(monkeypatch):
    marker = [(535, 211)] * 2
    steps = [("walk", 0, -110, 430)]
    for visible, count in ((False, 5), (True, 3), (True, 4)):
        frames = [_orbit(535)] * 2 + [_orbit(535, center=visible)] * count
        expected = steps + ([("walk", 0, -110, 230)] if visible and count == 4 else [])
        assert _glow_route(monkeypatch, frames, marker + [None] * count) == expected


@pytest.mark.parametrize("feedback", ["pan", "still", "opposite", "both_faint", "few_pixels", "missing"])
def test_pc_reflected_orbit_needs_two_compass_edges_for_a_small_pan(monkeypatch, feedback):
    from PIL import ImageDraw

    from msa.combat_reward_view import _pc_compass, _pc_pan_direction, pc_reward_glow
    from tests.test_pc_gate_arrival import world

    before, after = _orbit(632), _orbit(583)
    # A small reflection about 55 px below the actual orbit must not make it vertical.
    ImageDraw.Draw(after).rectangle((580, 343, 586, 347), fill=(204, 218, 252))
    assert pc_reward_glow(after, world()) == (583, 290)
    first, last = (after, before) if feedback == "opposite" else (before, after)
    if feedback != "still":
        pixels = 4 if feedback == "few_pixels" else 8
        for i in range(pixels):
            v = 42 if pixels == 4 else 24
            first.putpixel((136 + i, 95), (29 + v, 41 + v, 66 + v))
        if feedback != "missing":
            v = 24 if feedback == "both_faint" else 56
            for i in range(8):
                last.putpixel((127, 104 + i), (29 + v, 41 + v, 66 + v))
    assert not _pc_pan_direction(_pc_compass(before), _pc_compass(after))
    actions = _glow_route(monkeypatch, [before] * 4 + [after] * 4)
    expected = [("turn", 776, 0, 400)]
    if feedback == "pan":
        expected.append(("walk", 0, -110, 230))
    assert actions == expected


def test_pc_centered_orbit_requires_progress_for_each_extra_step(monkeypatch):
    from PIL import ImageChops

    before, _ = _scenery()
    walked = ImageChops.offset(before, 3, 1)
    frames = [_orbit(540, background=before)] * 4 + [_orbit(537, background=walked)] * 6
    assert _glow_route(monkeypatch, frames) == [("walk", 0, -110, 230)] * 2
    assert not _glow_route(monkeypatch, frames[:6], interrupt=3)
    assert not _glow_route(monkeypatch, frames, won=False)


def test_pc_pause_discards_partial_real_pin_too(monkeypatch):
    frames = [_orbit()] * 2
    assert not _glow_route(monkeypatch, frames, [(530, 240), (531, 241)], interrupt=1)


def test_pc_no_pin_only_searches_after_win_and_camera_motion(monkeypatch):
    a, b = _scenery()
    frames = [a] * 6 + [b] * 2
    pan = ("turn", 7600, 0, 400)
    assert not _glow_route(monkeypatch, frames, won=False)
    assert _glow_route(monkeypatch, frames) == [pan, pan]
    assert _glow_route(monkeypatch, [a] * 4 + [_orbit(540, background=b)] * 4) == [
        pan, ("walk", 0, -110, 230)]


def test_pc_window_pause_discards_authorization_to_retry_interaction():
    from msa.ui_stability import reset_observations
    from tests.test_pc_gate_arrival import world

    arrived = world(("F", 633, 374), ("领取奖励", 732, 374))
    replay = Replay(*([arrived] * 10), offer())
    replay.is_pc = True
    replay.interact = lambda: replay.actions.append(("F",))

    def capture():
        index, frame = next(sequence)
        if index == 3:
            reset_observations()
        return frame

    sequence = enumerate(replay.frames)
    replay.screenshot = capture
    combat_nav.follow(replay.runner())
    assert replay.actions == [("F",)]


def test_unknown_field_pin_confirms_fight_then_requires_new_pair_to_walk(monkeypatch):
    field = panel()
    assert field.scene == "unknown"
    arrived = panel(PROMPT)
    monkeypatch.setattr(combat_nav, "marker", lambda *_: (640, 160))
    replay = field_after_combat(
        monkeypatch, field, field, field, field, arrived, arrived
    )
    runner = replay.runner()
    combat.fight(runner, Practice(mode="basic"))
    assert runner.last_state.key == "battle_finished"
    assert replay.actions == [("press", 1020, 540, 65)]
    assert combat_nav.follow_to_reward(runner) == ("arrived", 757, 379)
    assert runner.last_state.key == "battle_arrived"
    assert replay.actions[1:] == [("gesture", 225, 570, 225, 460, 780)]


def test_unknown_field_prompt_takes_priority_over_pin_and_opens_offer(monkeypatch):
    arrived = panel(PROMPT)
    monkeypatch.setattr(combat_nav, "marker", lambda *_: (265, 170))
    replay = field_after_combat(
        monkeypatch, arrived, arrived, arrived, arrived, offer()
    )
    runner = replay.runner()
    combat.fight(runner, Practice(mode="basic"))
    assert runner.last_state.key == "battle_finished"
    combat_nav.follow(runner)
    assert runner.last_state.key == "battle_claim"
    assert replay.actions == [("press", 1020, 540, 65), ("tap", 757, 379)]


def test_unknown_field_sweeps_then_approaches_without_menu(monkeypatch):
    field = panel()
    end = panel(PROMPT)
    pins = iter([None] * 3 + [(640, 170)] * 2)
    monkeypatch.setattr(combat_nav, "marker", lambda *_: next(pins))
    replay = Replay(*([field] * 5), end, end)
    assert combat_nav.follow_to_reward(replay.runner()) == ("arrived", 757, 379)
    assert replay.actions == [
        ("gesture", 735, 309, 837, 309, 402),
        ("gesture", 225, 570, 225, 460, 780),
    ]


def test_separate_turn_and_travel_limits_after_overshoot(monkeypatch):
    path = [(790 - 16 * i, 115) for i in range(10)]
    path += [(726, 544), (205, 252), (174, 316), (180, 294), (220, 237)]
    path += [(702, y) for y in (187, 173, 147, 128, 121, 115)]
    pins = iter(p for p in path for _ in range(2))
    monkeypatch.setattr(combat_nav, "marker", lambda *_: next(pins))
    end = panel(PROMPT)
    replay = Replay(*([panel()] * (2 * len(path))), end, end)
    assert combat_nav.follow_to_reward(replay.runner()) == ("arrived", 757, 379)
    assert sum(a[1] == 225 for a in replay.actions) == 17
    assert sum(a[1] == 735 for a in replay.actions) == 4
    assert replay.actions[-1][-1] == 320


def _scenery():
    import numpy as np
    from PIL import Image

    scene = np.random.default_rng(6).integers(0, 210, (90, 160), dtype=np.uint8)
    return [
        Image.fromarray(np.roll(scene, dx, axis=1)).resize((1280, 720), Image.Resampling.NEAREST)
        for dx in (0, 12)
    ]


@pytest.mark.parametrize("moved", [True, False])
def test_upper_arc_pin_rechecks_camera_motion_before_one_more_turn(moved):
    before, shifted = _scenery()
    after = shifted if moved else before
    turn = combat_nav.RewardTurn()
    assert turn.adjust(828, 133, image=before) == 43
    assert turn.adjust(845, 137, image=before) == 31
    assert turn.adjust(840, 136, image=after) is None
    assert turn.adjust(840, 136, image=after) == (40 if moved else 0)


@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize("moved", [True, False])
def test_diagonal_arc_rechecks_before_steering_then_walks(monkeypatch, sign, moved):
    # First four points are the Android 16:22 trace. Only the recovery is simulated.
    before, shifted = _scenery()
    after = shifted if moved else before
    path = [(850, 138), (939, 165), (961, 174), (958, 173), (959, 172), (781, 150)]
    pins = iter((640 + sign * (x - 640 + dx), y + dx) for x, y in path for dx in (1, 0))
    monkeypatch.setattr(combat_nav, "marker", lambda *_: next(pins))
    end = panel(PROMPT)
    replay = Replay(*([before] * 6), *([after] * 6), end, end)
    replay.read = lambda img: end if img is end else panel()
    if moved:
        assert combat_nav.follow_to_reward(replay.runner()) == ("arrived", 757, 379)
        assert replay.actions[-1][:3] == ("gesture", 225, 570)
        turns = replay.actions[:-1]
    else:
        with pytest.raises(Manual, match="已停止移动"):
            combat_nav.follow_to_reward(replay.runner())
        turns = replay.actions
    assert all(a[:3] == ("gesture", 735, 309) for a in turns)
    assert [sign * (a[3] - 735) for a in turns] == [48, 45, 31] + ([40] if moved else [])


def test_stationary_interior_pin_cannot_steer_on_background_motion_alone():
    before, after = _scenery()
    turn = combat_nav.RewardTurn()
    assert turn.adjust(958, 295, image=before) > 0
    assert turn.adjust(958, 295, image=after) is None
    assert turn.adjust(958, 295, image=after) == 0


def test_interior_drift_after_two_turns_is_not_a_clamped_pin():
    turn = combat_nav.RewardTurn()
    assert turn.adjust(900, 280) > 0
    assert turn.adjust(1002, 295) > 0
    assert turn.adjust(1000, 293) is None
    assert turn.adjust(1000, 293) == 0


def test_pc_shoulder_aim_does_not_shift_hud_ellipse_or_speed_up_top_pin():
    before, after = _scenery()
    turn = combat_nav.RewardTurn()
    shift = turn.adjust(705, 120, image=before, aim=535)
    assert 0 < turn.pc_amount(705, 120, shift) <= 3200
    assert turn.adjust(706, 120, image=after, aim=535) is None
    assert turn.adjust(705, 120, image=after, aim=535) > 0


@pytest.mark.parametrize("sign", [-1, 1])
def test_pc_side_pin_uses_screen_centre_for_confirmed_drift(sign):
    # PC escapee, normalized from 1080p, with the same trajectory mirrored.
    turn = combat_nav.RewardTurn()

    def adjust(x, y):
        return turn.adjust(640 + sign * (640 - x), y, aim=535, tolerance=3)

    assert adjust(258, 210) * sign > 0
    assert adjust(239, 224) * sign > 0
    assert adjust(242, 222) is None
    correction = adjust(242, 222)
    assert correction * sign > 0
    assert turn.pc_amount(640 + sign * 398, 222, correction) <= 3200
    assert adjust(242, 222) is None
    assert adjust(242, 222) == 0


def test_pc_left_edge_without_drift_never_repeats_the_turn():
    turn = combat_nav.RewardTurn()
    assert turn.adjust(258, 210, aim=535, tolerance=3) < 0
    assert turn.adjust(239, 224, aim=535, tolerance=3) < 0
    assert turn.adjust(239, 224, aim=535, tolerance=3) is None
    assert turn.adjust(239, 224, aim=535, tolerance=3) == 0


@pytest.mark.parametrize("second_pan", [True, False])
def test_pc_rooftop_side_pin_needs_fresh_scenery_for_each_pan(second_pan):
    before, after = _scenery()
    turn = combat_nav.RewardTurn()

    def adjust(x, y, image):
        return turn.adjust(x, y, image=image, aim=535, tolerance=3, max_turns=12)

    assert adjust(1091, 277, before) > 0
    assert adjust(1093, 279, after) is None
    shift = adjust(1093, 279, after)
    assert shift and turn.pc_amount(1093, 279, shift) == 4200
    last = before if second_pan else after
    assert adjust(1091, 276, last) is None
    assert bool(adjust(1091, 276, last)) == second_pan
    if second_pan:
        assert adjust(1092, 277, after) is None
        assert adjust(1092, 277, after) == 0


def test_pc_compass_confirms_only_a_rotating_cone_at_a_fixed_position():
    import numpy as np
    from PIL import Image

    from msa.combat_reward_view import _pc_compass, _pc_pan_direction

    def view(angle, walk=False):
        y, x = np.mgrid[-40:40, -40:40]
        radius = np.hypot(x, y)
        arc = np.abs((np.degrees(np.arctan2(y, x)) - angle + 180) % 360 - 180)
        patch = np.full_like(x, 70, dtype=np.uint8)
        patch[(arc < 45) & (radius >= 9) & (radius < 17)] = 112
        if walk:
            patch[radius > 22] += 17
        image = Image.new("L", (1280, 720))
        image.paste(Image.fromarray(patch), (87, 55))
        return image

    a, b = view(-16), view(8)
    left, right = _pc_compass(a), _pc_compass(b)
    assert _pc_pan_direction(left, right) == 1
    assert _pc_pan_direction(right, left) == -1
    for other in (None, left, left + 30, _pc_compass(view(8, walk=True))):
        assert _pc_pan_direction(left, other) == 0
    # Even against a blank wall the cone can confirm an otherwise static
    # side pin. An opposite pan never authorizes a second turn.
    for first, last, ok in ((a, b, True), (b, a, False)):
        turn = combat_nav.RewardTurn()
        assert turn.adjust(1091, 277, image=first, aim=535) > 0
        assert turn.adjust(1093, 279, image=last, aim=535) is None
        assert bool(turn.adjust(1093, 279, image=last, aim=535)) == ok


@pytest.mark.parametrize("response", ["behind", "ahead", "frozen", "interrupt"])
def test_pc_initial_top_pin_probes_before_walking(monkeypatch, response):
    home = replace(panel(("菜单", 1188, 47, "menu")), pc=True)
    end = replace(panel(("菜单", 1188, 47, "menu"), ("F", 682, 374),
                        ("领取奖励", 733, 374)), pc=True)
    path = [(531, 124), None, (529, 123), (531, 124)]
    path.extend({
        "behind": [(344, 164), (342, 163), (519, 241), (524, 240)],
        "ahead": [(583, 121), (585, 120)],
        "frozen": [(529, 124), (528, 124)],
        "interrupt": [],
    }[response])
    pins = iter(path)
    monkeypatch.setattr(combat_nav, "marker", lambda *_: next(pins))
    if response == "interrupt":
        end = replace(panel(("确认购买", 740, 544)), pc=True)
    replay = Replay(*([home] * len(path)), end, end)
    replay.is_pc = True
    replay.turn = lambda *args: replay.actions.append(("turn", *args))
    replay.walk = lambda *args: replay.actions.append(("walk", *args))
    if response in ("frozen", "interrupt"):
        with pytest.raises(Manual):
            combat_nav.follow_to_reward(replay.runner())
        assert replay.actions == [("turn", -2100, 0, 400)]
    else:
        assert combat_nav.follow_to_reward(replay.runner()) == ("arrived", 733, 374)
        assert replay.actions[0] == ("turn", -2100, 0, 400)
        if response == "behind":
            assert replay.actions[1][0] == "turn" and replay.actions[1][1] < 0
            assert replay.actions[2:] == [("walk", -2, -110, 430)]
        else:
            assert replay.actions[1:] == [("walk", 8, -110, 230)]


@pytest.mark.parametrize("scene", ["pan", "fixed", "light", "object", "noise"])
def test_pc_dim_arena_requires_widespread_texture_motion_for_side_correction(scene):
    import numpy as np
    from PIL import Image

    def frame(texture):
        image = Image.new("L", (1280, 720))
        image.paste(Image.fromarray(texture.astype("uint8")).resize((480, 288), Image.Resampling.NEAREST),
                    (528, 108))
        return image

    # PC samples (1032, 216) -> (1033, 217). In the dim wall tiles the
    # observed change was about 9 levels after panning and <1 when static.
    y, x = np.indices((36, 60))
    first = 62 + 9 * ((x % 2) * 2 - 1)
    moved = 62 + 9 * ((y % 2) * 2 - 1)
    after = {
        "pan": moved, "fixed": first, "light": first + 32,
        "object": np.where(x < 20, moved, first),
        "noise": first + (x + y) % 3 - 1,
    }[scene]
    turn = combat_nav.RewardTurn()
    assert turn.adjust(1032, 216, image=frame(first), aim=535, tolerance=3) > 0
    assert turn.adjust(1033, 217, image=frame(after), aim=535, tolerance=3) is None
    result = turn.adjust(1033, 217, image=frame(after), aim=535, tolerance=3)
    assert result == (90 if scene == "pan" else 0)


def test_authorized_android_weekly_field_requires_its_own_offer(monkeypatch):
    arrived = panel(PROMPT)
    weekly = panel(
        ("领取奖励", 295, 151), ("本周可收取奖励次数：2/3", 640, 303),
        ("消耗精力：60", 640, 355), ("放弃奖励", 496, 544),
        ("领取奖励", 782, 544), ("121/240+", 1151, 39),
    )
    for dialog in (weekly, offer()):
        replay = field_after_combat(monkeypatch, arrived, arrived, arrived, arrived, dialog)
        runner = replay.runner()
        runner.allow_weekly = True
        runner.battle_name = next(k for k, group in GROUP_BY_NAME.items() if group == "cases")
        combat.fight(runner, Practice(mode="basic"))
        assert runner.weekly_arena
        if dialog is weekly:
            combat_nav.follow(runner)
            assert runner.last_state.key == "weekly_claim"
        else:
            with pytest.raises(Manual, match="未提交领奖"):
                combat_nav.follow(runner)
        assert replay.actions == [("press", 1020, 540, 65), ("tap", 757, 379)]


@pytest.mark.parametrize("partial_offer", [False, True])
def test_retry_without_menu_stops_as_soon_as_offer_appears(partial_offer):
    arrived = panel(PROMPT)
    partial = (
        [panel(("领取奖励", 782, 544), ("放弃奖励", 496, 544))] if partial_offer else []
    )
    replay = Replay(arrived, arrived, *partial, *([arrived] * 8), offer())
    combat_nav.follow(replay.runner())
    assert replay.actions == [("tap", 757, 379)] * (1 if partial_offer else 2)


@pytest.mark.parametrize(
    "blocked",
    [
        panel(("确认购买", 780, 480)),
        defeat_page(),
        panel(("开启历练", 756, 379)),
        panel(("邮件", 78, 248, "mail")),
        replace(panel(), dark=True),
    ],
    ids=["payment", "defeat", "gate", "open_menu", "black"],
)
@pytest.mark.parametrize("signal", ["prompt", "pin", "missing"])
def test_blocked_frames_without_menu_never_tap_steer_or_sweep(
    monkeypatch, blocked, signal
):
    if signal == "prompt":
        blocked = replace(blocked, hits=[*blocked.hits, hit(*PROMPT)])
    pin = (640, 160) if signal == "pin" else None
    monkeypatch.setattr(combat_nav, "marker", lambda *_: pin)
    # A full offer terminates the replay if the obstruction only causes waiting.
    replay = Replay(*([blocked] * 5), offer())
    with pytest.raises(Manual):
        combat_nav.follow_to_reward(replay.runner())
    assert replay.actions == []
