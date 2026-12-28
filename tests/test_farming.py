import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from msa import combat, farming, game_day, screens
from msa.flow import Manual
from msa.ledger import Ledger
from msa.practice import Practice


def goal(name="实战锻炼", cap=3, *marks):
    return {"Category": "日常筹备", "Name": name, "Limit": cap, "Marks": list(marks)}


@pytest.fixture
def route(tmp_path):
    now = datetime.now()
    plan = {
        "Revision": str(uuid4()),
        "Enabled": True,
        "Daily": True,
        "Since": (now - timedelta(days=3)).isoformat(),
        "Goals": [goal()],
    }
    root = tmp_path / "battle-plans.json"

    def save(key="$local"):
        root.write_text(json.dumps({key: plan}), encoding="utf-8")

    save()
    book = Ledger("S", lambda *a, **k: None, tmp_path)

    def credit(uid, mode="double", device="S", days=0, verified=True, stage="实战锻炼"):
        event = {
            "serial": device,
            "id": uid,
            "kind": "battle",
            "state": "complete",
            "at": (now - timedelta(days=days)).isoformat(),
            "task": screens.battle_task("二阶", stage),
            "matched": verified,
            "claim": mode,
            "receipt": verified,
        }
        with book.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event) + "\n")

    def left():
        return farming.allowance(book, plan["Revision"], now)

    return SimpleNamespace(
        save=save, root=root, plan=plan, credit=credit, book=book, left=left, now=now
    )


def test_game_day_is_not_reset_by_local_midnight(route):
    def local(day, hour):
        return (
            datetime(2026, 12, day, hour, tzinfo=game_day.CN)
            .astimezone()
            .replace(tzinfo=None)
        )

    route.plan["Since"] = local(16, 4).isoformat()
    route.plan["Goals"] = [
        goal("实战锻炼", 2, local(16, 23).isoformat(), local(17, 0).isoformat())
    ]
    route.save()
    epoch = local(17, 4)
    assert game_day.start(local(17, 0)) == local(16, 4)
    with pytest.raises(farming.LimitReached):
        farming.allowance(
            route.book, route.plan["Revision"], epoch - timedelta(seconds=1)
        )
    assert farming.allowance(route.book, route.plan["Revision"], epoch) == 2
    route.plan["Daily"] = False
    route.save()
    with pytest.raises(farming.LimitReached):
        farming.allowance(route.book, route.plan["Revision"], epoch)


def test_tiers_and_multipliers_share_one_limit(route):
    route.credit("yesterday", days=1)
    route.credit("a", "single")
    route.credit("b")
    route.credit("b")
    route.credit("lost", None, verified=False)
    route.credit("other", device="T")
    assert route.left() == 1
    route.plan["Daily"] = False
    route.save()
    with pytest.raises(farming.LimitReached, match="已完成"):
        route.left()
    route.plan["Enabled"] = False
    route.save()
    assert route.left() is None
    other = Ledger("T", None, route.book.root)
    assert farming.allowance(other, route.plan["Revision"]) is None
    with pytest.raises(Manual, match="变更"):
        farming.allowance(other, None)


@pytest.mark.parametrize("key", ["$local", "old-android-serial"])
def test_plan_and_marks_are_shared_but_verified_settlements_follow_device(route, key):
    route.plan["Goals"] = [goal("实战锻炼", 2, route.now.isoformat())]
    route.save(key)
    route.credit("won")
    revision = route.plan["Revision"]
    pc = Ledger("pc-cn-test", None, route.book.root)
    with pytest.raises(farming.LimitReached):
        farming.stage_allowance(route.book, revision, "实战锻炼")
    assert farming.allowance(pc, revision, route.now) == 1
    with pytest.raises(Manual, match="变更"):
        farming.stage_allowance(pc, None, "实战锻炼")
    route.credit("won", device=pc.serial)
    with pytest.raises(farming.LimitReached):
        farming.stage_allowance(pc, revision, "实战锻炼")


def test_local_plan_overrides_matching_legacy_serial_and_never_falls_back(route):
    old = dict(route.plan, Revision=str(uuid4()), Enabled=False)
    plans = {"S": old, "$local": route.plan}
    route.root.write_text(json.dumps(plans), encoding="utf-8")
    assert route.left() == 3
    with pytest.raises(Manual, match="变更"):
        farming.read_plan(route.book, old["Revision"])
    plans["$local"] = None
    route.root.write_text(json.dumps(plans), encoding="utf-8")
    with pytest.raises(Manual, match="无法核对"):
        farming.read_plan(route.book, old["Revision"])


def test_multiple_legacy_plans_require_a_choice_even_with_a_matching_serial(route):
    other = dict(route.plan, Revision=str(uuid4()))
    route.root.write_text(json.dumps({"S": route.plan, "T": other}), encoding="utf-8")
    with pytest.raises(Manual, match="体力计划.*选择"):
        route.left()
    with pytest.raises(Manual, match="体力计划.*选择"):
        farming.read_plan(Ledger("pc-cn-new", None, route.book.root), None)


def test_invalid_legacy_key_cannot_authorize_a_shared_plan(route):
    route.save(" ")
    with pytest.raises(Manual, match="无法核对"):
        route.left()


def test_stage_order_and_shared_run_limit(route):
    route.plan["Goals"] = [
        goal("资金筹集", 1),
        goal("实战锻炼", 3, route.now.isoformat()),
    ]
    route.save()
    assert route.left() == 3
    assert farming.sequence(farming.pending(route.book, route.plan["Revision"]), 3) == [
        "资金筹集",
        "实战锻炼",
        "实战锻炼",
    ]
    route.plan["Goals"][0]["Marks"].append(route.now.isoformat())
    route.save()
    assert route.left() == 2
    route.plan["Goals"] = []
    route.save()
    with pytest.raises(farming.LimitReached, match="为空"):
        route.left()


@pytest.mark.parametrize("bad", [0, 100, True, "3", None, 3.0])
def test_reject_incorrect_limits(route, bad):
    route.plan["Goals"] = [goal("实战锻炼", bad)]
    route.save()
    with pytest.raises(Manual, match="无法核对"):
        route.left()


@pytest.mark.parametrize(
    "bad",
    [
        {"Tier": True},
        {"Tier": 7},
        {"Tier": -1},
        {"Tier": "2"},
        {"Tier": 1.5},
        {"Mode": ""},
        {"Mode": "lesson"},
        {"Mode": []},
    ],
)
def test_reject_incorrect_stage_settings(route, bad):
    route.plan["Goals"][0].update(bad)
    route.save()
    with pytest.raises(Manual, match="无法核对"):
        route.left()


def test_failed_claim_does_not_lock_or_credit_a_new_plan(route):
    route.credit("missing", verified=False)
    assert route.left() == 3
    route.credit("won")
    assert route.left() == 2


def test_revision_and_damaged_plan_fail_closed(route):
    stale = route.plan["Revision"]
    route.plan["Revision"] = str(uuid4())
    route.save()
    with pytest.raises(Manual, match="变更"):
        farming.allowance(route.book, stale)
    route.root.write_text("{}", encoding="utf-8")
    with pytest.raises(Manual, match="变更"):
        route.left()
    for bad in ("{", "null", "[]"):
        route.root.write_text(bad, encoding="utf-8")
        with pytest.raises(Manual, match="无法核对"):
            route.left()


def _settle_round(runner, root, stage, claim="single"):
    book = Ledger.for_run(runner, root)
    row = book.preview("battle", screens.battle_task("二阶", stage), {}, "new", {})
    book.save(row, "complete", "成功", claim=claim, matched=True, receipt=True)


@pytest.mark.parametrize("mode", ["party", "adaptive"])
def test_confirmed_route_only_credits_current_run(route, monkeypatch, mode):
    route.plan["Goals"] = [
        dict(goal("资金筹集", 2), Tier=2, Mode=mode),
        dict(goal("动机分析", 1), Tier=0),
        goal("实战锻炼", 3),
    ]
    route.save()
    route.credit("funds", stage="资金筹集")
    route.credit("unrelated", stage="英雄的道路")
    runner = SimpleNamespace(
        serial="S",
        farm_revision=route.plan["Revision"],
        emit=lambda *a, **kw: None,
        wait=lambda t: None,
        log=lambda t: None,
        stabilizer_used=False,
        farm_targets=["实战锻炼"],
    )
    settings = Practice(
        mode="skills", tier=1, reward="single", rounds=3, cap=90, reserve=30
    )
    with pytest.raises(Manual, match="进度已变更"):
        combat.run_battles(runner, settings, route.book.root)
    runner.farm_targets = ["资金筹集", "资金筹集", "动机分析"]
    seen = []
    applied = []

    def run(current, cfg, root):
        current.battle_name = next(
            iter(farming.pending(Ledger.for_run(current, root), current.farm_revision))
        )
        assert current.battle_name == current.expected_name
        current.round_cost = 30
        seen.append(current.battle_name)
        applied.append((cfg.tier, cfg.mode))
        assert (cfg.reward, cfg.rounds, cfg.cap, cfg.reserve, cfg.refill) == (
            "single",
            3,
            90,
            30,
            False,
        )
        _settle_round(current, root, current.battle_name)
        return "已核账", "100/240"

    monkeypatch.setattr(combat, "once", run)
    assert combat.run_battles(runner, settings, route.book.root)[0] == "done"
    assert seen == runner.farm_targets
    current = Ledger.for_run(runner, route.book.root)
    assert farming.allowance(current, runner.farm_revision) == 3
    assert applied == [(2, mode), (2, mode), (0, "adaptive")]


def test_locate_uses_first_stage_override_even_after_old_win(route, monkeypatch):
    from msa import combat_nav

    route.plan["Goals"] = [dict(goal("资金筹集", 1), Tier=2), goal()]
    route.save()
    route.credit("done", stage="资金筹集")
    runner = SimpleNamespace(
        serial="S", farm_revision=route.plan["Revision"], emit=None
    )
    monkeypatch.setattr(combat_nav, "locate", lambda r, t: (r.battle_name, t))
    assert combat.operate(
        runner, Practice(mode="basic", tier=1), "locate", route.book.root
    ) == ("done", ("资金筹集", 2))


def test_weekly_requires_explicit_foreground_consent(route):
    route.plan["Goals"] = [dict(goal("永恒与瞬息", 1), Category="重案回顾")]
    route.save()
    runner = SimpleNamespace(
        serial="S",
        farm_revision=route.plan["Revision"],
        vision=SimpleNamespace(
            templates={"battle_exit", "battle_attack", "battle_prize"}
        ),
        log=lambda t: None,
        emit=lambda *a, **k: None,
        wait=lambda t: None,
        farm_targets=["永恒与瞬息"],
        allow_weekly=False,
    )
    with pytest.raises(Manual, match="未确认使用周奖励"):
        combat.run_battles(
            runner, Practice(mode="party", reward="auto"), route.book.root
        )
    assert not route.book.path.exists()


def test_authorized_weekly_uses_60_point_refill_threshold(route, monkeypatch):
    from msa import combat_nav, energy

    route.plan["Goals"] = [dict(goal("永恒与瞬息", 1), Category="重案回顾")]
    route.save()
    runner = SimpleNamespace(
        serial="S", farm_revision=route.plan["Revision"],
        vision=SimpleNamespace(templates={"battle_exit", "battle_attack", "battle_prize"}),
        log=lambda t: None, emit=lambda *a, **k: None, allow_weekly=True,
        battle_budget=60, stabilizer_used=0,
    )

    def locate(runner, tier, *, settings):
        assert energy.may_restore(runner, settings, 45, 60)
        assert not energy.may_restore(runner, settings, 60, 60)
        raise energy.Insufficient("checked")

    monkeypatch.setattr(combat_nav, "locate", locate)
    with pytest.raises(energy.Insufficient, match="checked"):
        combat.once(runner, Practice(mode="party", reward="auto", refill=True), route.book.root)


def test_budget_and_timer_cannot_expand_limit(route, monkeypatch):
    route.credit("one")
    route.credit("two")
    runner = SimpleNamespace(
        serial="S",
        farm_revision=route.plan["Revision"],
        emit=lambda *a, **kw: None,
        wait=lambda s: None,
        log=lambda msg: None,
        stabilizer_used=False,
    )
    inputs = []

    def once(runner, settings, root):
        inputs.append((settings.rounds, runner.battle_budget))
        runner.round_cost = 60
        runner.battle_name = runner.expected_name
        _settle_round(runner, root, runner.battle_name, "double")
        return "核对通过", "180/240"

    monkeypatch.setattr(combat, "once", once)
    battle = Practice(mode="skills", rounds=8, reward="auto")
    assert combat.run_battles(runner, battle, route.book.root)[0] == "done"
    assert inputs == [(3, 180), (3, 120), (3, 60)]
    # Re-entering within this request cannot expand its round limit.
    assert combat.run_battles(runner, battle, route.book.root)[0] == "quota"
    assert len(inputs) == 3


def test_last_round_of_this_run_is_checked_again_inside_lock(route):
    runner = SimpleNamespace(
        serial="S",
        farm_revision=route.plan["Revision"],
        vision=SimpleNamespace(
            templates={"battle_exit", "battle_attack", "battle_prize"}
        ),
        emit=lambda *a, **kw: None,
    )
    route.plan["Goals"] = [goal("实战锻炼", 1)]
    route.save()
    assert route.left() == 1
    _settle_round(runner, route.book.root, "实战锻炼")
    with pytest.raises(farming.LimitReached):
        combat.once(runner, Practice(mode="skills"), route.book.root)


def test_fresh_queue_only_counts_its_own_rounds(route):
    route.credit("earlier")
    route.credit("not-verified", verified=False)
    with route.book.path.open("ab") as stream:
        stream.write(b"bad old row\n")
    runner = SimpleNamespace(serial="S", emit=route.book.emit)
    current = Ledger.for_run(runner, route.book.root)
    revision = route.plan["Revision"]
    assert farming.allowance(current, revision) == 3
    for idx in range(2):
        row = current.preview("battle", screens.battle_task("二阶"), {}, "new", {})
        current.save(row, "complete", "done", receipt=True, matched=True, claim="single")
        assert farming.allowance(Ledger.for_run(runner, route.book.root), revision) == 2 - idx
    other = SimpleNamespace(serial="S", emit=route.book.emit)
    assert farming.allowance(Ledger.for_run(other, route.book.root), revision) == 3
