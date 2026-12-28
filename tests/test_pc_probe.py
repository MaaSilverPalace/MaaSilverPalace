"""No PC or foreground input. Verify limits and desktop command routing."""
import json
import os
from types import SimpleNamespace

import pytest

from msa.flow import Manual
from tools import pc_probe
from tools import pc_probe_coffee as cafe


@pytest.mark.parametrize("args,expected", [([], "cpu"), (["--vision", "fast"], "fast")])
def test_probe_sets_only_an_explicit_vision_preference(monkeypatch, args, expected):
    seen = []
    monkeypatch.setenv("MSA_VISION_EP", "cpu")
    monkeypatch.setattr(pc_probe.sys, "argv", ["pc_probe", *args, "observe"])
    monkeypatch.setattr(pc_probe, "run", lambda *_: seen.append(os.environ["MSA_VISION_EP"]))
    assert pc_probe.main() == 0
    assert seen == [expected]


@pytest.mark.parametrize("limit,n", [({"points": 500}, 5), ({"orders": 1}, 1)])
def test_stop_inside_submission_before_next_order(monkeypatch, limit, n):
    taps, submitted = [], []
    receipts = [120, 240, 372, 444, 600, 760]
    runner = SimpleNamespace(
        wait=lambda _: None, log=lambda _: None, until=lambda *_: None,
        device=SimpleNamespace(tap=lambda x, y: taps.append((x, y))),
    )
    monkeypatch.setattr(cafe.jobs, "stable", lambda *_: ({"have": 7, "cost": 2}, (1095, 625)))
    monkeypatch.setattr(cafe.coffee, "round_seconds", lambda _: 45)

    def serve(_, callback, goal, **settings):
        assert goal == 0 and settings["heat"]
        for count, revenue in enumerate(receipts, 1):
            submitted.append(count)
            callback(count, "杯型", revenue)

    monkeypatch.setattr(cafe.pc_orders, "serve", serve)
    monkeypatch.setattr(cafe, "exit_peak", lambda _, **kw: kw)
    result = cafe.play_peak(runner, **limit)
    assert result == {"revenue": receipts[n-1], "orders": n}
    assert taps == [(1095, 625)] and submitted == list(range(1, n+1))


@pytest.mark.parametrize("options", [{}, {"points": 0}, {"orders": 201}, {"points": 500, "orders": 1}])
def test_invalid_limits_before_input(options):
    with pytest.raises(ValueError):
        cafe.play_peak(None, **options)


def test_exit_requires_matching_revenue_and_visible_door(monkeypatch):
    from PIL import Image

    image = Image.new("RGB", (1280, 720))
    assert cafe._door(image) is None
    image.paste((240, 210, 160), (38, 21, 60, 52))
    assert cafe._door(image) == (48, 36)
    view = SimpleNamespace(scene="coffee_beans", guard=False, transition=False, dark=False, pc=True)
    runner = SimpleNamespace(
        device=SimpleNamespace(screenshot=lambda: image),
        vision=SimpleNamespace(read=lambda _: view), wait=lambda _: None,
    )
    monkeypatch.setattr(cafe.screens, "overlay", lambda _: False)
    monkeypatch.setattr(cafe.recipes, "revenue", lambda *_: 444)
    with pytest.raises(Manual, match="营收变化"):
        cafe.exit_peak(runner, revenue=600, orders=5)


def test_request_is_local_explicit_and_bound(tmp_path):
    path = tmp_path / "test task.json"
    request = {"op": "run", "tasks": ["enter"]}
    path.write_text(json.dumps(request))
    args = pc_probe.parser().parse_args(["request", str(path)])
    assert not args.execute
    bound = pc_probe.task_request(path, "pc-cn-here")
    assert bound["serial"] == "pc-cn-here" and bound["pc"] and not bound["autoLaunch"]
    for change in ({"pc": False}, {"serial": "pc-cn-other"}, {"op": "boot"},
                   {"closeAfterRun": True}, {"pcDisplay": {"start": "1080-window"}}):
        path.write_text(json.dumps(request | change))
        with pytest.raises(ValueError):
            pc_probe.task_request(path, "pc-cn-here")
