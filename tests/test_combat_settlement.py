"""Reward selection, spending limits, receipts and reconciliation after a battle."""

from dataclasses import asdict, replace

import pytest
from PIL import Image, ImageDraw

from msa import combat, combat_nav, rewards, screens
from msa.flow import Manual
from msa.ledger import Ledger, exclusive
from msa.practice import Practice
from msa.states import identify
from tests.combat_replay import Replay, defeat_page, hit, offer, panel, stage


def test_plus_arc_needs_independent_numeric_crop():
    v = offer()
    v.hits[-1] = hit("87/240(", 1143, 40)
    assert not screens.energy(v)
    assert screens.reward_energy_hint(v) == v.hits[-1]
    v.hits.append(hit("87/240(", 1100, 40))
    assert not screens.reward_energy_hint(v)
    v.hits.pop()
    del v.hits[0]
    assert not screens.reward_energy_hint(v)


def test_radio_buttons():
    image = Image.new("RGB", (1280, 720))
    assert rewards.selected(image) is None
    draw = ImageDraw.Draw(image)
    for y in [308, 420]:
        draw.ellipse((925, y - 10, 945, y + 10), fill=(230, 200, 125))
        assert rewards.selected(image) == ("single" if y == 308 else None)
    draw.rectangle((920, 293, 950, 323), fill="black")
    assert rewards.selected(image) == "double"


def test_unchanged_proposal_or_stop(monkeypatch):
    a = rewards.Offer("single", "121/240", (782, 544))
    for second in [
        replace(a, energy="120/240"),
        replace(a, point=(500, 544)),
        replace(a, choice="double"),
    ]:
        samples = iter((a, second))
        monkeypatch.setattr(
            rewards, "inspect", lambda _, samples=samples: next(samples)
        )
        with pytest.raises(Manual):
            rewards.stable(Replay().runner(), Practice())


def test_double_switch_never_falls_back(monkeypatch):
    a = rewards.Offer("single", "121/240", (782, 544))
    monkeypatch.setattr(rewards, "inspect", lambda _: a)
    replay = Replay()
    with pytest.raises(Manual, match="预留"):
        rewards.select(replay.runner(), Practice(reward="double", reserve=90))
    assert not replay.actions
    with pytest.raises(Manual, match="切换"):
        rewards.select(replay.runner(), Practice(reward="double"))
    assert replay.actions == [("tap", 934, 420)]


def test_natural_regeneration_needs_a_second_matching_offer(monkeypatch):
    single = rewards.Offer("single", "121/240", (782, 544))
    gained = replace(single, energy="122/240")
    for third in (
        gained,
        replace(gained, energy="123/240"),
        replace(gained, choice="double"),
    ):
        replay = Replay()
        samples = iter([single, gained, third])
        monkeypatch.setattr(
            rewards, "inspect", lambda _, samples=samples: next(samples)
        )
        if third == gained:
            assert rewards.stable(replay.runner(), Practice()) == gained
        else:
            with pytest.raises(Manual):
                rewards.stable(replay.runner(), Practice())
        assert not replay.actions


@pytest.mark.parametrize("second", ["fresh", "slow", "guard"])
def test_late_claim_frame_is_discarded_before_input(monkeypatch, second):
    frames = [offer(), offer(), offer()]
    if second == "guard":
        frames[1].hits.append(hit("是否补充精力", 550, 420))
    replay = Replay(*frames)
    delays = iter([3.21, 0.6 if second == "fresh" else 3.35, 3.15])

    def read(img):
        replay.wait(next(delays))
        return img

    replay.read = read
    monkeypatch.setattr(rewards, "selected", lambda _: "single")
    if second == "fresh":
        assert rewards.inspect(replay.runner()).energy == "121/240"
    else:
        with pytest.raises(Manual):
            rewards.inspect(replay.runner())
    assert not replay.actions


def test_post_battle_directory_waits_for_actual_debit(tmp_path):
    book = Ledger("test", lambda *a, **k: None, tmp_path)
    draft = book.preview(
        "battle", screens.BATTLE, {"have": "119/240", "cost": 30}, "", {}, replay=True
    )
    receipt = book.save(draft, "verified", "", receipt=True, claim="single")
    after = stage()
    after.hits[-1] = hit("90/240+", 1055, 40)
    replay = Replay(stage(), stage(), stage(), after, after)
    assert combat.reconcile(replay.runner(), book, receipt) == "90/240"
    assert not replay.actions and book.latest("battle")["matched"]


def test_stage_regeneration_keeps_original_single_budget(monkeypatch, tmp_path):
    first = stage()
    first.unlocked_tier = 2
    second = stage()
    second.unlocked_tier = 2
    second.hits[-1] = hit("120/240+", 1055, 40)
    rp = Replay(first, first, second, second)
    r = rp.runner()
    r.battle_budget = 30

    def record(_, book, row, settings):
        assert settings.reward == "single" and row["before"]["cost"] == 30
        assert row["before"]["have"] == "120/240"
        return "ready", ""

    monkeypatch.setattr(combat, "finish_round", record)
    assert combat.once(
        r, Practice(mode="skills", tier=1, reward="single", cap=30), tmp_path
    ) == ("ready", "")
    assert rp.actions == [("tap", 1038, 663)]


def test_claim_only_once_even_on_interruption(tmp_path, monkeypatch):
    book = Ledger("test", lambda *a, **k: None, tmp_path)
    settings = Practice(mode="skills", reward="double")
    row = book.preview(
        "battle", screens.BATTLE, {"have": "120/240"}, "", asdict(settings), replay=True
    )
    row = book.save(row, "verified", "10/10", progress="10/10")
    replay = Replay()
    monkeypatch.setattr(
        rewards, "inspect", lambda _: rewards.Offer("double", "121/240", (782, 544))
    )

    def interrupted(*point):
        assert book.latest("battle")["state"] == "pending"
        raise RuntimeError("cable")

    replay.tap = interrupted
    with exclusive(tmp_path):
        with pytest.raises(RuntimeError, match="cable"):
            rewards.submit(replay.runner(), book, row, settings)
        with pytest.raises(Manual):
            rewards.submit(replay.runner(), book, row, settings)
    assert not replay.actions
    previous = book.latest("battle")
    live = stage()
    live.unlocked_tier = 2
    live.hits[-1] = hit("61/240+", 1055, 40)
    fresh = Replay(live, live, live, live)
    runner = fresh.runner()
    runner.battle_budget = 60

    def started(_, ledger, attempt, settings):
        assert attempt["id"] != previous["id"] and not attempt.get("claim")
        assert attempt["before"]["have"] == "61/240"
        return "started", ""

    monkeypatch.setattr(combat, "finish_round", started)
    assert combat.once(runner, replace(settings, tier=1), tmp_path) == ("started", "")
    assert fresh.actions == [("tap", 1038, 663)]


def test_drops_are_two_independent_rows(monkeypatch):
    view = panel(
        ("历练成功", 639, 190),
        ("获得", 639, 226),
        ("再来一次", 851, 663),
        ("退出历练", 427, 663),
        *(("双倍", x, 289) for x in (360, 483, 606, 728)),
    )
    assert identify(view).key == "battle_success"
    counts = iter(["1600", "4", "6", "150", "1600", "4", "7", "150"])
    monkeypatch.setattr(combat, "line", lambda *args: next(counts))
    assert rewards.quantities(None, None, view) == {
        "盎司": 3200,
        "《万物研究》进阶篇": 8,
        "《万物研究》入门篇": 13,
        "声望": 300,
    }
    view.hits.pop()
    assert not rewards.quantities(None, None, view)


def test_flame_two_single_loot_does_not_leak_to_other_tiers(monkeypatch):
    v = panel(
        ("历练成功", 639, 190),
        ("获得", 639, 226),
        ("再来一次", 851, 663),
        ("退出历练", 427, 663),
        ("150", 756, 466),
        ("2300", 632, 466),
        ("消耗：30", 851, 619),
    )
    monkeypatch.setattr(combat, "line", lambda *args: "2")
    task = screens.battle_task("二阶", "燃烧实验")
    assert rewards.single_loot(None, None, v, task) == {
        "潜质突破材料 · 燃烧": 2,
        "盎司": 2300,
        "声望": 150,
    }
    for other in [
        screens.battle_task("一阶", "燃烧实验"),
        screens.battle_task("二阶", "凝结实验"),
    ]:
        assert not rewards.single_loot(None, None, v, other)
    v.hits.append(hit("双倍", 510, 290))
    assert not rewards.single_loot(None, None, v, task)


def test_weekly_spend_needs_separate_evidence(tmp_path):
    dialog = panel(
        ("本周可收取奖励次数：3/3", 550, 265),
        ("领取奖励", 295, 151),
        ("消耗精力：60", 466, 320),
        ("放弃奖励", 496, 544),
        ("领取奖励", 782, 544),
        ("120/240+", 1151, 39),
    )
    cfg = Practice(mode="party", reward="weekly")
    book = Ledger("test", lambda *a, **kw: None, tmp_path)
    base = {
        "id": "one",
        "kind": "battle",
        "task": screens.battle_task("一阶", "永恒与瞬息"),
        "progress": "1/1",
        "options": {},
        "before": {"have": "120/240", "cost": 60, "weekly": 3},
    }
    row = book.save(base, "verified", "核实奖励")
    sim = Replay(dialog, dialog)
    runner = sim.runner()
    with pytest.raises(Manual):
        rewards.submit(runner, book, row, cfg)
    assert not sim.actions
    runner.allow_weekly = True
    with pytest.raises(Manual):
        rewards.submit(runner, book, row, Practice(mode="basic"))
    assert not sim.actions
    assert not screens.weekly_offer(offer())
    pending = rewards.submit(runner, book, row, cfg)
    assert sim.actions == [("tap", 782, 544)]
    assert pending["before"]["weekly"] == 3
    receipt = book.save(pending, "verified", "结算", receipt=True)
    stage_view = panel(
        ("永恒与瞬息", 163, 42),
        ("敌方情报", 896, 308),
        ("阅历32", 923, 375),
        ("永恒与瞬息·一阶", 928, 91),
        ("进入历练", 1038, 663),
        ("消耗：60", 1039, 617),
        ("60/240+", 1055, 40),
        ("本周可收取奖励次数：2/3", 157, 88),
    )
    assert (
        combat.reconcile(Replay(stage_view, stage_view).runner(), book, receipt)
        == "60/240"
    )
    final = book.latest("battle")
    assert final["matched"] and final["after"]["weekly"] == 2
    stage_view.hits[-1] = hit("本周可收取奖励次数：3/3", 157, 88)
    with pytest.raises(Manual):
        combat.reconcile(Replay(stage_view, stage_view).runner(), book, receipt)
    assert not book.latest("battle")["matched"]


def test_single_choice_never_switches_or_reissues(monkeypatch, tmp_path):
    settings = Practice(mode="basic", reward="single", reserve=90)
    book = Ledger("test", lambda *a, **k: None, tmp_path)
    rp = Replay()
    runner = rp.runner()
    monkeypatch.setattr(
        rewards, "inspect", lambda _: rewards.Offer("single", "121/240", (782, 544))
    )
    row = book.preview(
        "battle", screens.BATTLE, {"have": "120/240"}, "", asdict(settings), replay=True
    )
    row = book.save(row, "verified", "10/10", progress="10/10")
    pending = rewards.submit(runner, book, row, settings)
    assert pending["before"]["cost"] == 30
    assert pending["before"]["have"] == "121/240"
    with pytest.raises(Manual):
        rewards.submit(runner, book, row, settings)
    assert rp.actions == [("tap", 782, 544)]


def test_only_verified_exit_not_retry(monkeypatch, tmp_path):
    book = Ledger("test", lambda *a, **k: None, tmp_path)
    view = panel(
        ("历练成功", 639, 190),
        ("获得", 639, 226),
        ("再来一次", 851, 663),
        ("退出历练", 427, 663),
    )
    rp = Replay(view, view)
    row = book.preview(
        "battle", screens.BATTLE, {"have": "121/240", "cost": 30}, "", {}, replay=True
    )
    row = book.save(row, "pending", "", claim="single", progress="10/10")
    monkeypatch.setattr(rewards, "quantities", lambda *args: {"盎司": 1600})
    row = rewards.finish(rp.runner(), book, row)
    assert row["receipt"] and rp.actions == [("tap", 427, 663)]
    v = stage()
    v.hits[-1] = hit("91/240+", 1055, 40)
    rp = Replay(v, v)
    assert combat.reconcile(rp.runner(), book, row) == "91/240"
    assert not rp.actions and book.latest("battle")["matched"]


def test_only_free_end_screen_can_leave():
    view = defeat_page()
    assert identify(view).key == "battle_defeat" and screens.defeat(view).point == (
        640,
        663,
    )
    for text in ["消耗晶体", "10", "确认", "购买", "取消", "使用道具"]:
        changed = defeat_page()
        changed.hits.append(hit(text, 640, 525))
        assert not screens.defeat(changed)
        replay = Replay(changed)
        with pytest.raises(Manual):
            combat_nav.stable_tap(replay.runner(), view, screens.defeat, "复苏")
        assert not replay.actions


def test_defeat_reconciles_does_not_reenter(monkeypatch, tmp_path):
    gate = stage()
    gate.unlocked_tier = 1
    city = panel(("菜单", 1188, 47, "menu"))
    replay = Replay(gate, gate, gate, defeat_page(), defeat_page(), city, gate, gate)

    def lose(*args):
        raise combat.Defeated("失败")

    monkeypatch.setattr(combat, "fight", lose)
    monkeypatch.setattr(combat_nav, "training", lambda runner: None)
    result, message = combat.run_battles(
        replay.runner(), Practice(mode="skills", rounds=3), tmp_path
    )
    assert result == "failed" and "未领奖" in message
    assert replay.actions == [("tap", 1038, 663), ("tap", 640, 663)]
    row = Ledger("test", None, tmp_path).latest("battle")
    assert (
        row["state"] == "failed"
        and row["defeated"]
        and not row.get("matched")
        and not row.get("claim")
    )
