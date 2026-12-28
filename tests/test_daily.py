import json
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest

from msa import combat, daily, energy, farming, game_day, screens, warrant
from msa.flow import Manual
from msa.ledger import Ledger
from msa.practice import Practice
from tests.msa_replay import DailyCrash, Replay, configured, hit
from tests.msa_replay import page as city
from tests.test_chronicle import log_page

BATTLE = Practice(mode="party", reward="single", tier=2, rounds=1, cap=30)
TASKS = ["enter", "battle", "warrant"]


def page(due=True):
    view = log_page([0, 1])
    view.hits[15] = hit("0/1" if due else "1/1", 581, 396)
    view.hits[16] = hit("进行中" if due else "已领取", 1054, 368)
    view.hits[18] = hit("0/2000" if due else "2000/2000", 581, 491)
    view.hits[19] = hit("前往" if due else "已领取", 1054, 463)
    view.hits[21] = hit("0/3" if due else "3/3", 581, 586)
    view.hits[22] = hit("进行中" if due else "已领取", 1054, 558)
    return view


def setup(view):
    dev = Replay(view)
    r = configured(dev, {"warrant_tabs": ["day"], "claim_warrant": False})
    r.serial = "local"
    r.daily_stage = "燃烧实验"
    r.farm_targets = [r.daily_stage]
    return r


@pytest.mark.parametrize(
    "malformed",
    [
        {"cap": 60},
        {"rounds": 2},
        {"refill": True},
        {"mode": "basic"},
        {"reward": "double"},
        {"reserve": 220},
    ],
)
def test_daily_never_promotes_to_a_normal_run(malformed):
    r = setup(page())
    with pytest.raises(ValueError):
        r.run(TASKS, battle=replace(BATTLE, **malformed), intent="daily_single")
    assert not r.device.inputs and not r.device.events


@pytest.mark.parametrize("limit", [1, 3, -1])
def test_stage_single_allows_refill_with_one_payout_only(limit):
    runner = single()
    settings = replace(BATTLE, refill=True, refill_limit=limit)
    daily.validate_single(runner, ["enter", "battle"], settings, "stage_single")
    assert energy.budget(settings) == 30
    assert energy.can_restore(settings, 10, 30, 0)
    assert not energy.can_restore(settings, 30, 30, 0)


def test_daily_needs_explicit_target_intent_and_daily_scope():
    r = setup(page())
    for tasks, intent in (
        (TASKS, "fight_single"),
        (["battle"], "daily_single"),
        (["warrant"], "daily_single"),
    ):
        with pytest.raises(ValueError):
            r.run(tasks, battle=BATTLE, intent=intent)
    r.daily_stage = "永恒与瞬息"
    r.farm_targets = [r.daily_stage]
    with pytest.raises(ValueError):
        r.run(TASKS, battle=BATTLE, intent="daily_single")
    r.daily_stage = "燃烧实验"
    with pytest.raises(ValueError):
        r.run(TASKS, battle=BATTLE, intent="daily_single")
    r.farm_targets = [r.daily_stage]
    r.options = replace(r.options, warrant_tabs=("week",))
    with pytest.raises(ValueError):
        r.run(TASKS, battle=BATTLE, intent="daily_single")
    assert not r.device.inputs


def single():
    r = setup(page(False))
    r.single_stage, r.daily_stage = r.daily_stage, None
    return r


def test_pc_single_catalogue_does_not_expand_android_daily_or_weekly():
    r = single()
    r.device.is_pc = True
    assert len(daily.PC_SINGLE_STAGES) == 24
    for name in daily.PC_SINGLE_STAGES:
        r.single_stage, r.farm_targets = name, [name]
        daily.validate_single(r, ["enter", "battle"], BATTLE, "stage_single")
    for name in ("永恒与瞬息", "告别与焚毁", "未知副本"):
        r.single_stage, r.farm_targets = name, [name]
        with pytest.raises(ValueError):
            daily.validate_single(r, ["enter", "battle"], BATTLE, "stage_single")
    r.single_stage, r.farm_targets = "逃犯的计谋", ["逃犯的计谋"]
    r.device.is_pc = False
    with pytest.raises(ValueError):
        daily.validate_single(r, ["enter", "battle"], BATTLE, "stage_single")
    r.device.is_pc = True
    r.single_stage, r.daily_stage = None, "逃犯的计谋"
    with pytest.raises(ValueError):
        daily.validate(r, TASKS, BATTLE, "daily_single")
    assert not r.device.inputs


def test_adaptive_preserves_daily_and_single_stage_authorization():
    settings = replace(BATTLE, mode="adaptive")
    daily.validate(setup(page()), TASKS, settings, "daily_single")
    daily.validate_single(single(), ["enter", "battle"], settings, "stage_single")
    with pytest.raises(ValueError):
        daily.validate(setup(page()), TASKS, replace(settings, refill=True), "daily_single")
    with pytest.raises(ValueError):
        daily.validate_single(single(), ["enter", "battle"],
                              replace(settings, reward="double"), "stage_single")


@pytest.mark.parametrize(
    "intent,tasks,change",
    [
        ("daily_single", TASKS, {}),
        ("stage_single", TASKS, {}),
        ("fight_single", ["battle"], {}),
        ("stage_single", ["enter", "battle"], {"mode": "basic"}),
        ("stage_single", ["battle"], {"cap": 60}),
        ("stage_single", ["battle"], {"rounds": 2}),
        ("stage_single", ["battle"], {"reward": "auto"}),
        ("stage_single", ["battle"], {"refill": True, "refill_limit": 0}),
    ],
)
def test_one_off_requires_its_own_authorization(intent, tasks, change):
    r = single()
    with pytest.raises(ValueError):
        r.run(tasks, battle=replace(BATTLE, **change), intent=intent)
    assert not r.device.events and not r.device.inputs


def test_mixed_or_changed_one_off_never_reaches_the_device():
    r = single()
    r.daily_stage = r.single_stage
    with pytest.raises(ValueError):
        r.run(["battle"], battle=BATTLE, intent="stage_single")
    r.daily_stage = None
    r.single_stage = "实战锻炼"
    with pytest.raises(ValueError):
        r.run(["battle"], battle=BATTLE, intent="stage_single")
    r.single_stage = "永恒与瞬息"
    r.farm_targets = [r.single_stage]
    with pytest.raises(ValueError):
        r.run(["battle"], battle=BATTLE, intent="stage_single")
    assert not r.device.events and not r.device.inputs


@pytest.mark.parametrize("block", [None, "limit", "energy", "cost", "target"])
def test_one_off_ignores_completed_day_but_stops_at_stage_limit(
    tmp_path, monkeypatch, block
):
    from msa.vision import Hit

    r = single()
    complete = r.device.frames[0]
    complete.hits.append(Hit("关闭", (1179, 36, 12, 12), 0.99, "close"))
    r.device.frames = [complete, complete, city("邮件", "城中大事")]
    r.farm_revision = str(uuid4())
    start = game_day.start().isoformat()
    goal = {"Name": "凶手的执意", "Category": "手法积累", "Limit": 10, "Marks": []}
    named = {
        "Name": "燃烧实验",
        "Category": "潜质探索",
        "Limit": 1,
        "Marks": [start] if block == "limit" else [],
        "Tier": 1,
        "Mode": "skills",
    }
    plan = {
        "Enabled": True,
        "Daily": True,
        "Revision": r.farm_revision,
        "Since": start,
        "Goals": [goal, named],
    }
    path = tmp_path / "battle-plans.json"
    path.write_text(json.dumps({r.serial: plan}), encoding="utf8")
    before = path.read_bytes()
    calls = []

    def fight(active, settings, root):
        assert settings == BATTLE and active.round_number == 1
        assert active.expected_name == "燃烧实验" and active.battle_budget == 30
        calls.append(active.expected_name)
        if block == "target":
            active.expected_name = "实战锻炼"
        if block == "cost":
            active.battle_budget = 60
        daily.authorize_single(active, settings, Ledger(r.serial, r.emit, root))
        if block == "energy":
            raise energy.Insufficient("未进本")
        active.round_cost = 30
        return "已核对", "10/240"

    monkeypatch.setattr("msa.pipeline.runtime.USER", tmp_path)
    monkeypatch.setattr(combat, "once", fight)
    monkeypatch.setattr(warrant, "inspect", lambda *a: pytest.fail("unrelated task"))
    outcome = r.run(["enter", "battle"], battle=BATTLE, intent="stage_single")
    assert outcome == ("manual" if block else "done")
    assert calls == ([] if block == "limit" else ["燃烧实验"])
    assert before == path.read_bytes()
    assert r.device.inputs == [(1185, 42)]
    assert r.daily_window is None


def test_already_met_rechecks_without_closing_or_fighting(monkeypatch):
    r = setup(page(False))
    monkeypatch.setattr(combat, "once", lambda *args: pytest.fail("already claimed"))
    assert r.run(TASKS, battle=BATTLE, intent="daily_single") == "done"
    results = [
        (e["task"], e["status"])
        for kind, e in r.device.events
        if kind == "task" and e["status"] != "running"
    ]
    assert results == [("enter", "done"), ("battle", "satisfied"), ("warrant", "done")]
    assert not r.device.inputs
    assert r.daily_window is None


def test_unreadable_row_is_never_permission_to_spend():
    view = page()
    view.hits.pop(15)
    r = setup(view)
    assert r.run(TASKS, battle=BATTLE, intent="daily_single") == "manual"
    assert all(a[0] == "swipe" for a in r.device.inputs)
    assert not r.daily_window


def test_crash_during_read_only_preflight_reloads_progress(monkeypatch):
    r = setup(page())
    device = DailyCrash(page(), None, page(False))
    r.device = device
    monkeypatch.setattr(
        combat, "once", lambda *a: pytest.fail("already met on refresh")
    )
    assert r.run(TASKS, battle=BATTLE, intent="daily_single") == "done"
    assert r.recovered and device.launches == 1
    assert not device.inputs and r.task == "warrant"


@pytest.mark.parametrize("point", ["approved", "started", "submitted", "recovered"])
def test_crash_must_not_retry_a_battle_after_preflight(monkeypatch, point):
    from msa.adb import FocusLost

    r = setup(page())
    device = DailyCrash(page())
    r.device = device

    def fail(active, _settings):
        active.daily_window = game_day.start() if point == "approved" else None
        active.round_number = 1 if point == "started" else 0
        active.claim_started = point == "submitted"
        active.recovered = point == "recovered"
        device.focus = False
        raise FocusLost()

    monkeypatch.setattr(daily, "run", fail)
    assert r.run(TASKS, battle=BATTLE, intent="daily_single") == "manual"
    assert not device.inputs and not device.launches


def test_no_stale_chronicle_report_when_reset_occurs_during_inspection(monkeypatch):
    r = setup(page(False))
    now = game_day.start()
    times = iter([now, now + timedelta(days=1)])
    monkeypatch.setattr(game_day, "start", lambda: next(times))
    with pytest.raises(Manual, match="换日"):
        warrant.inspect(r, ["day"])
    assert not r.device.inputs and not any(
        kind == "warrant" for kind, _ in r.device.events
    )


@pytest.mark.parametrize("status", ["ok", "partial", "low", "failed", "limit"])
def test_fight_only_once_and_recheck_progress(monkeypatch, tmp_path, status):
    r = setup(page())
    called = []

    def enter(active, settings, root):
        assert (
            settings == BATTLE
            and active.expected_name == "燃烧实验"
            and active.battle_budget == 30
        )
        assert active.daily_window == game_day.start() and active.round_number == 1
        called.append(active.expected_name)
        assert len(called) == 1
        if status == "low":
            raise energy.Insufficient("未进本")
        if status == "failed":
            raise combat.Defeated("未领奖")
        if status == "limit":
            raise farming.LimitReached("计划已完成")
        final = page(False)
        if status == "partial":
            final.hits[21] = hit("2/3", 581, 586)
            final.hits[22] = hit("进行中", 1054, 558)
        r.device.frames = [final]
        active.round_cost = 30
        return "已核对", "40/240"

    monkeypatch.setattr(r, "return_home", lambda: None)
    monkeypatch.setattr(combat, "once", enter)
    monkeypatch.setattr("msa.pipeline.runtime.USER", tmp_path)
    outcome = r.run(TASKS, battle=BATTLE, intent="daily_single")
    assert (
        outcome
        == {
            "ok": "done",
            "partial": "manual",
            "low": "manual",
            "failed": "failed",
            "limit": "manual",
        }[status]
    )
    assert len(called) == 1
    last = r.device.events[-1][1]
    if status == "ok":
        assert "4/4" in last["message"]
    if status == "partial":
        assert "技能 2/3" in last["message"]


def test_ordinary_farm_and_daily_share_caps_without_reordering(tmp_path):
    r = setup(page())
    r.expected_name = r.daily_stage
    r.daily_window = game_day.start()
    r.battle_budget = 30
    book = Ledger(r.serial, r.emit, tmp_path)
    r.farm_revision = str(uuid4())
    goal = {"Name": "凶手的执意", "Category": "手法积累", "Limit": 10, "Marks": []}
    p = {
        "Enabled": True,
        "Daily": True,
        "Revision": r.farm_revision,
        "Since": r.daily_window.isoformat(),
        "Goals": [goal],
    }
    path = tmp_path / "battle-plans.json"
    path.write_text(json.dumps({r.serial: p}), encoding="utf8")
    before = path.read_bytes()
    daily.authorize(r, BATTLE, book)
    assert path.read_bytes() == before
    p["Goals"].append(
        {
            "Name": "燃烧实验",
            "Category": "潜质探索",
            "Limit": 1,
            "Marks": [r.daily_window.isoformat()],
        }
    )
    path.write_text(json.dumps({r.serial: p}), encoding="utf8")
    with pytest.raises(farming.LimitReached):
        daily.authorize(r, BATTLE, book)
    p["Goals"].pop()
    path.write_text(json.dumps({r.serial: p}), encoding="utf8")
    book.save(
        {
            "id": "receipt",
            "kind": "battle",
            "task": screens.battle_task("二阶", "实战锻炼"),
        },
        "complete",
        "核实",
        matched=True,
        receipt=True,
        claim="single",
    )
    with pytest.raises(farming.LimitReached, match="已有核实"):
        daily.authorize(r, BATTLE, book)
    r.daily_window -= timedelta(days=1)
    with pytest.raises(Manual, match="已换日"):
        daily.authorize(r, BATTLE, book)


def test_inconsistent_card_or_unrecognized_task_denies_automatic_progress():
    rows = warrant.missions(page())
    assert len(rows) == 4 and daily.progress(rows)
    assert not daily.progress(rows + [rows[-1]]) and not daily.progress(rows[1:])
    for bad in (
        {"progress": "0/5"},
        {"name": "任意充值"},
        {"status": "可领取"},
        {"status": "已领取"},
    ):
        assert not daily.progress(rows[:-1] + [replace(rows[-1], **bad)])
