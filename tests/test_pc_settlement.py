"""PC-only battle guards and ledger reconciliation on recorded inputs."""

from datetime import datetime

import pytest
from PIL import Image

from msa import combat, pc_hud, rewards, screens
from msa.flow import Manual
from msa.ledger import Ledger
from msa.practice import Practice
from tests.test_pc_adaptation import replay, stage
from tests.test_pc_layout import hit, page


def test_weekly_requires_budget_two_consistent_frames_and_no_paid_revival():
    v = page(
        ("领取奖励", 364, 192),
        ("放弃奖励", 525, 507),
        ("领取奖励", 754, 507),
        ("本周可收取奖励次数：3/3", 626, 300),
        ("消耗：60", 639, 382),
        ("120/240", 1119, 40),
    )
    row = {"before": {"weekly": 3, "cost": 60, "have": "120/240"}, "progress": "1/1"}
    runner, taps = replay(v, v, v, v)
    runner.allow_weekly = True
    settings = Practice(reward="weekly")
    assert rewards.weekly_result(runner, row, settings).point == (754, 507)
    with pytest.raises(Manual):
        rewards.weekly_result(runner, row, Practice(reward="weekly", refill=True))
    v.hits.append(hit("消耗晶体", 633, 403))
    with pytest.raises(Manual):
        rewards.weekly_result(runner, row, settings)
    assert not taps


def test_weekly_defeat_only_offers_exit():
    v = page(
        ("战斗失败", 639, 159),
        ("提示", 640, 209),
        ("角色阅历", 450, 493),
        ("动机", 576, 493),
        ("演绎", 704, 493),
        ("手法", 830, 493),
        ("重试", 809, 657),
        ("消耗：60", 809, 621),
        ("退出历练", 469, 658),
        ("100/240", 1119, 40),
    )
    assert screens.weekly_exit(v).point == (469, 658)
    assert not screens.defeat(v)
    v.hits.append(hit("付费复活", 640, 509))
    assert not screens.weekly_exit(v)
    assert pc_hud.weekly_goal(v, "永恒与瞬息", "击败“生与死”")
    assert not pc_hud.weekly_goal(v, "告别与焚毁", "击败“生与死”")


def test_pc_double_indicator_refuses_both_selected():
    image = Image.new("RGB", (1280, 720))
    image.paste((240, 215, 106), (870, 402, 882, 414))
    assert rewards.selected(image, pc=True) == "double"
    assert rewards.selected(image) is None
    image.paste((240, 215, 106), (870, 312, 882, 324))
    assert rewards.selected(image, pc=True) is None


@pytest.mark.parametrize(
    "weekly,left,after,valid",
    [
        (True, 2, 60, True),
        (True, 3, 60, False),
        (True, 2, 90, False),
        (False, 0, 60, True),
        (False, 0, 61, True),
        (False, 0, 90, False),
    ],
)
def test_receipt_checks_both_counters_without_resubmitting(
    tmp_path, weekly, left, after, valid
):
    v = stage(after, weekly=weekly, left=left)
    runner, taps = replay(*[v] * 8)
    runner.task = "battle_balance"
    runner.battle_name = "永恒与瞬息" if weekly else "实战锻炼"
    book = Ledger(runner.serial, runner.emit, tmp_path)
    row = {
        "kind": "battle",
        "id": "run",
        "claim": "weekly" if weekly else "double",
        "at": datetime.now().isoformat(timespec="seconds"),
        "receipt": True,
        "task": {"name": runner.battle_name + "·三阶"},
        "before": {"cost": 60, "have": "120/240"},
    }
    if weekly:
        row["before"]["weekly"] = 3
    if valid:
        assert combat.reconcile(runner, book, row) == f"{after}/240"
    else:
        with pytest.raises(Manual):
            combat.reconcile(runner, book, row)
    assert book.latest("battle")["matched"] is valid
    assert not taps
