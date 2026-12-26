"""No input is sent while collecting or discarding candidate observations."""

import pytest

from msa.ui_stability import near, stable_pair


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
