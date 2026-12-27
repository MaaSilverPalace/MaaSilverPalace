"""Observe a submitted battle receipt without any more navigation or input."""

from dataclasses import replace

import pytest

from msa import combat, screens
from msa.flow import Manual
from msa.ledger import Ledger
from msa.vision import View
from tests.combat_replay import Replay, hit
from tests.pipeline_battle_replay import _stage_view, _training_view
from tests.test_battle_continuity import battle


def receipt(root, pc, *frames, weekly=False):
    device = Replay(*frames)
    device.is_pc = pc
    runner = device.runner()
    book = Ledger(runner.serial, runner.emit, root)
    pending = battle(book, claim="weekly" if weekly else "single", weekly=weekly)
    runner.battle_name, runner.battle_tier = pending["task"]["name"].split("·")
    row = book.save(pending, "verified", "历练成功", receipt=True)
    return runner, book, row


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("gap", ["black", "unknown", "loading", "missing", "stale"])
def test_post_exit_debit_uses_two_fresh_frames_after_loading(tmp_path, pc, gap):
    paid = _stage_view(tier="三阶", energy_text="90/240+", pc=pc)
    blank = View(screens.BASE, [], dark=gap == "black", transition=gap == "loading", pc=pc)
    if gap == "missing":
        blank = replace(paid, hits=[h for h in paid.hits if "/240" not in h.text])
    elif gap == "stale":
        blank = _stage_view(tier="三阶", energy_text="120/240+", pc=pc)
    # The first post-gap reading agrees with the one before the gap.
    # A passive tick then changes the number during the next observation.
    fresh = _stage_view(tier="三阶", energy_text="91/240+", pc=pc)
    shifted = replace(fresh, hits=[
        hit(h.text, h.point[0] + 3, 41) if "/240" in h.text else h for h in fresh.hits
    ])
    runner, book, row = receipt(tmp_path, pc, paid, blank, paid, fresh, shifted)
    assert combat.return_to_balance(runner, book, row) == "91/240"
    saved = book.latest("battle")
    assert saved["matched"] and saved["id"] == row["id"] and saved["after"] == {"have": "91/240"}
    assert not runner.device.actions


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("change", ["tier", "name", "page", "platform", "dialog", "unstable"])
def test_changed_or_unsettled_page_preserves_the_receipt(tmp_path, pc, change):
    paid = _stage_view(tier="三阶", energy_text="90/240+", pc=pc)
    blank = View(screens.BASE, [], pc=pc)
    changed = {
        "tier": _stage_view(tier="二阶", energy_text="90/240+", pc=pc),
        "name": _stage_view("动机分析", "三阶", "90/240+", pc=pc),
        "page": replace(_training_view("90/240+"), pc=pc),
        "platform": replace(paid, pc=not pc),
        "dialog": replace(paid, hits=[*paid.hits, hit("确认", 640, 390)]),
        "unstable": _stage_view(tier="三阶", energy_text="91/240+", pc=pc),
    }[change]
    frames = [paid, blank, changed, changed, paid, paid]
    if change == "unstable":
        frames = [paid, changed] * 3
    runner, book, row = receipt(tmp_path, pc, *frames)
    with pytest.raises(Manual):
        combat.return_to_balance(runner, book, row)
    assert book.latest("battle") == row
    assert not runner.device.actions


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("changed", [False, True])
def test_weekly_quota_must_also_reappear_twice(tmp_path, pc, changed):
    missing = _stage_view("永恒与瞬息", "三阶", "60/240+", cost=60, pc=pc)
    x, y = (99, 78) if pc else (157, 88)
    valid = replace(missing, hits=[*missing.hits, hit("本周可收取奖励次数：2/3", x, y)])
    invalid = replace(missing, hits=[*missing.hits, hit("本周可收取奖励次数：1/3", x, y)])
    tail = invalid if changed else valid
    runner, book, row = receipt(tmp_path, pc, valid, missing, valid, tail, tail, tail, weekly=True)
    if changed:
        with pytest.raises(Manual):
            combat.return_to_balance(runner, book, row)
        assert not book.latest("battle")["matched"]
    else:
        assert combat.return_to_balance(runner, book, row) == "60/240"
        assert book.latest("battle")["after"] == {"have": "60/240", "weekly": 2}
    assert not runner.device.actions
