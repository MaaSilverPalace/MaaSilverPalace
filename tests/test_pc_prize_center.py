"""Replay PC prize markers against the bundled template without starting Maa."""

from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from msa import combat_nav, screens, vision
from msa.viewport import Viewport
from tests.test_pc_adaptation import replay
from tests.test_pc_layout import page


@pytest.fixture
def pin(monkeypatch, tmp_path):
    monkeypatch.setattr(vision, "USER", tmp_path)
    with Image.open(vision.ASSETS / "templates-pc" / "battle_prize.png") as template:
        return template.convert("RGB")


def bright_frame(pin, *points, margin=3):
    image = Image.new("RGB", screens.BASE, "white")
    # Glare washes away the border but leaves the inner outline visible.
    visible = pin.crop((margin, margin, 28 - margin, 22 - margin))
    for x, y in points:
        image.paste(visible, (x - 14 + margin, y - 11 + margin))
    return image


def candidate(x, y, width=20, height=14):
    return SimpleNamespace(box=(x - width // 2, y - height // 2, width, height), score=.94)


def detector(*responses):
    return SimpleNamespace(
        pc=True, templates={"battle_prize": True},
        resource=SimpleNamespace(override_image=Mock(return_value=True)),
        recognize=Mock(side_effect=responses),
    )


@pytest.mark.parametrize("x", [337, 444, 1190, 1430])
def test_wide_field_keeps_pin_outside_the_menu_bands(pin, x):
    field = Image.new("RGB", (1720, 720), "gray")
    field.paste("white", (60, 210, 135, 425))
    field.paste(pin, (x - 14, 201))
    raw = field.resize((3440, 1440), Image.Resampling.NEAREST)
    frame = Viewport.detect(raw, pc=True).image(raw)
    reader = detector([], [candidate(x, 212)])
    assert combat_nav.marker(reader, frame) == (x - 220, 212)
    assert reader.recognize.call_args.args[1].roi == (95, 65, 1530, 525)


def test_bright_pin_keeps_original_coordinates_and_registers_the_center_only_once(pin):
    reader = detector([], [candidate(535, 172)], [], [candidate(539, 174)])
    for point in ((535, 172), (539, 174)):
        assert combat_nav.marker(reader, bright_frame(pin, point)) == point
    register = reader.resource.override_image
    register.assert_called_once()
    name, pixels = register.call_args.args
    np.testing.assert_array_equal(pixels, vision.as_bgr(pin.crop((4, 4, 24, 18))))
    full, center = [call.args[1] for call in reader.recognize.call_args_list[:2]]
    assert full.template == ["battle_prize.png"]
    assert center.template == [name] and center.roi == full.roi


def test_exact_center_without_the_surrounding_outline_is_not_a_marker(pin):
    image = bright_frame(pin, (535, 172), margin=4)
    reader = detector([], [candidate(535, 172)], [])
    assert combat_nav.marker(reader, image) is None


def test_two_verified_centers_cannot_be_resolved_by_another_filtered_match(pin):
    image = bright_frame(pin, (535, 172), (820, 201))
    reader = detector([], [candidate(535, 172), candidate(820, 201)],
                      [candidate(535, 172, 28, 22)])
    assert combat_nav.marker(reader, image) is None
    assert reader.recognize.call_count == 2


def test_conflicting_original_markers_never_start_another_search(pin):
    image = bright_frame(pin, (535, 172), (820, 201))
    reader = detector([candidate(535, 172, 28, 22), candidate(820, 201, 28, 22)])
    assert combat_nav.marker(reader, image) is None
    reader.resource.override_image.assert_not_called()


def test_center_miss_preserves_the_existing_filtered_fallback(pin):
    image = bright_frame(pin, (535, 172))
    reader = detector([], [], [candidate(535, 172, 28, 22)])
    assert combat_nav.marker(reader, image) == (535, 172)


def test_recovering_pin_needs_a_new_pair_then_stops_at_prompt_without_claiming(pin):
    initial, latest = (535, 172), (542, 176)
    field = page(("菜单", 1188, 47, "menu"))
    prompts = [
        page(("菜单", 1188, 47, "menu"), ("F", 630 + dx, 374), ("领取奖励", 732 + dx, 374))
        for dx in (0, 3)
    ]
    # A lost pin and then two competing pins both break the prior pair.
    frames = [(initial,), (), (initial,), (initial, (820, 201)), (initial,), (latest,)]
    runner, actions = replay(*(bright_frame(pin, *points) for points in frames),
                             bright_frame(pin), bright_frame(pin))
    responses = []
    for points in frames:
        responses.extend([[], [candidate(*point) for point in points]])
        if not points:
            responses.append([])  # The filtered fallback also misses.
    runner.vision = detector(*responses)
    runner.vision.read = Mock(side_effect=[field] * len(frames) + prompts)
    runner.device.walk = lambda *step: actions.append((runner.vision.read.call_count, step))
    runner.device.turn = lambda *step: actions.append(("turn", step))
    assert combat_nav.follow_to_reward(runner) == ("arrived", 735, 374)
    assert actions == [(6, (1, -110, 430))]
