"""Battle queue limits, daily checks and safe recovery between tasks."""

import pytest

from msa import combat, combat_nav
from msa.flow import Manual
from msa.practice import Practice
from tests.combat_replay import Replay, hit, offer, panel, stage


@pytest.mark.parametrize(
    "settings, intent",
    [
        (None, "fight_single"),
        (Practice(), "fight_single"),
        (Practice(mode="basic"), None),
        (Practice(mode="skills", reward="double"), "fight_single"),
        (Practice(mode="skills", reward="double", reserve=190), "fight_double"),
        (Practice(mode="burst", rounds=9), "fight_single"),
    ],
)
def test_queue_requires_explicit_settings_before_enter(settings, intent):
    replay = Replay()
    with pytest.raises(ValueError):
        replay.runner().run(["mail", "battle"], battle=settings, intent=intent)
    assert not replay.actions


@pytest.mark.parametrize(
    "balances,reserve,requested,expected",
    [
        ([121, 61, 1], 0, 2, 2),
        ([121, 61], 10, 5, 2),
        ([59], 0, 4, 1),
        ([180, 120, 60, 0], 0, 8, 4),
        ([150, 90, 30], 30, 8, 3),
    ],
)
def test_queue_reenters_only_after_verified_balance(
    monkeypatch, balances, reserve, requested, expected
):
    replay = Replay(stage())
    rounds = []

    def once(runner, settings, root):
        assert runner.task == "battle"
        runner.round_cost = 60
        rounds.append(runner.round_number)
        return "已核账", f"{balances[len(rounds) - 1]}/240"

    monkeypatch.setattr(combat, "once", once)
    config = Practice(mode="burst", reward="double", reserve=reserve, rounds=requested)
    assert (
        replay.runner().run(["battle"], battle=config, intent="fight_double") == "done"
    )
    assert rounds == list(range(1, expected + 1))
    assert not replay.actions


def test_queue_failure_does_not_retry_or_continue(monkeypatch):
    replay = Replay(stage())
    rounds = []

    def once(runner, settings, root):
        rounds.append(runner.round_number)
        if runner.round_number == 2:
            raise Manual("核账失败")
        runner.round_cost = 30
        return "已核账", "150/240"

    monkeypatch.setattr(combat, "once", once)
    assert (
        replay.runner().run(
            ["battle"], battle=Practice(mode="basic", rounds=4), intent="fight_single"
        )
        == "manual"
    )
    assert rounds == [1, 2]
    assert not replay.actions


def test_no_extra_round_after_stop(monkeypatch):
    replay = Replay(stage())
    runner = replay.runner()

    def stop_if_completed(seconds):
        if runner.round_number:
            raise InterruptedError

    completed = []

    def once(active, settings, root):
        completed.append(active.round_number)
        active.round_cost = 30
        return "核账通过", "100/240"

    runner.wait = stop_if_completed
    monkeypatch.setattr(combat, "once", once)
    with pytest.raises(InterruptedError):
        runner.run(
            ["battle"], battle=Practice(mode="skills", rounds=2), intent="fight_single"
        )
    assert completed == [1]


def test_insufficient_preflight_skips_travel(monkeypatch, tmp_path):
    guide = panel(
        ("待办事项", 150, 30),
        ("历练", 149, 55),
        ("城中漫游", 172, 114),
        ("历练", 412, 114),
        ("作战范式", 651, 114),
        ("20/240+", 985, 40),
        ("日常筹备", 135, 267),
        ("潜质探索", 135, 348),
        ("行装整顿", 135, 429),
    )
    replay = Replay(guide, guide, guide)
    result, reason = combat.run_battles(
        replay.runner(), Practice(mode="skills", reward="auto"), tmp_path
    )
    assert result == "limited" and "未前往" in reason and not replay.actions


def test_close_difficulty_only_if_reconfirmed():
    gate = stage()
    gate.hits.append(hit("退出", 1185, 42, "close"))
    city = panel(("菜单", 1188, 47, "menu"))
    for other in (gate, city):
        replay = Replay(gate, other, city)
        r = replay.runner()
        r.battle_tier = "一阶"
        if other is gate:
            combat_nav.close_difficulty(r)
            assert replay.actions == [("tap", 1185, 42)]
        else:
            with pytest.raises(Manual):
                combat_nav.close_difficulty(r)
            assert not replay.actions


def test_free_check_can_leave_a_verified_difficulty_without_entering():
    gate = stage()
    gate.hits.append(hit("退出", 1185, 42, "close"))
    home = panel(("菜单", 1188, 47, "menu"))
    replay = Replay(gate, gate, gate, home)
    runner = replay.runner()
    runner.task = "enter"
    assert runner.enter("mail")[0] == "done"
    assert replay.actions == [("tap", 1185, 42)]
    direct = Replay(gate)
    runner = direct.runner()
    runner.task = "enter"
    assert runner.enter("battle")[0] == "done"
    assert not direct.actions


@pytest.mark.parametrize("risk", ["confirmation", "wrong_close", "bad_price", "map"])
def test_daily_never_dismisses_an_unverified_entrance(risk):
    gate = stage()
    gate.hits.append(hit("退出", 1130 if risk == "wrong_close" else 1185, 42, "close"))
    if risk == "confirmation":
        gate.hits.append(hit("确认", 782, 544))
    if risk == "bad_price":
        gate.hits[5] = hit("消耗：60", 1039, 617)
    if risk == "map":
        gate = panel(
            ("燃烧实验", 876, 42),
            ("可获得奖励：", 853, 483),
            ("消耗精力：30", 1001, 607),
            ("快速移动", 1002, 663),
        )
    replay = Replay(gate, gate, gate)
    assert replay.runner().run(["mail"]) == "manual"
    assert not replay.actions


def _stub_daily_result(monkeypatch, run_daily):
    """Isolate handoff tests at the registered action, without production test hooks."""
    from msa.pipeline import build_default_registry
    from msa.pipeline.actions import set_next
    from msa.pipeline.routes import TASK_DONE_NODES

    def action(session, context, argv, params):
        task = session.current_task
        session.scratch[f"{task}.result"] = run_daily(task)
        set_next(context, argv.node_name, [TASK_DONE_NODES[task]])
        return True

    from copy import copy

    registry = copy(build_default_registry())
    registry.actions = {**registry.actions, "Daily_ReturnHome": action}
    monkeypatch.setattr("msa.pipeline.build_default_registry", lambda: registry)


def test_failed_check_keeps_manual_result_but_continues_other_dailies(monkeypatch):
    menu = panel(("城中大事", 532, 522, "events"))
    replay = Replay(*([menu] * 4))
    runner = replay.runner()
    events = []
    runner.emit = lambda k, **kw: events.append((k, kw))
    ran = []

    def run_daily(task):
        ran.append(task)
        if task == "mail":
            raise Manual("找不到邮箱")
        return "done", "已检查"

    _stub_daily_result(monkeypatch, run_daily)
    assert runner.run(["mail", "sign"]) == "manual"
    assert ran == ["mail", "sign"] and not replay.actions
    assert [
        (e["task"], e["status"])
        for k, e in events
        if k == "task" and e["status"] != "running"
    ] == [("enter", "done"), ("mail", "manual"), ("sign", "done")]


@pytest.mark.parametrize("submitted", [False, True])
def test_confirmed_battle_after_daily_requires_clean_handoff(monkeypatch, submitted):
    home = panel(("菜单", 1188, 47, "menu"))
    replay = Replay(*([home] * 4))
    runner = replay.runner()
    calls = []

    def run_daily(task):
        assert task == "estate"
        runner.claim_started = submitted
        raise Manual("未读到地产")

    def battle(r, settings, root):
        calls.append(settings)
        r.round_cost = 30
        return "已完成", "90/240"

    _stub_daily_result(monkeypatch, run_daily)
    monkeypatch.setattr(combat, "once", battle)
    settings = Practice(mode="basic", tier=2, rounds=1, cap=30)
    assert (
        runner.run(["estate", "battle"], battle=settings, intent="fight_single")
        == "manual"
    )
    assert calls == ([] if submitted else [settings])
    assert not replay.actions


@pytest.mark.parametrize("risk", ["submitted", "moved", "dialog", "foreign"])
def test_daily_recovery_requires_unchanged_safe_page(monkeypatch, risk):
    home = panel(("菜单", 1188, 47, "menu"))
    other = {
        "submitted": home,
        "moved": panel(("菜单", 1070, 40, "menu")),
        "dialog": offer(),
        "foreign": stage(),
    }[risk]
    # A single displaced frame now clears the candidate. Keep moving for
    # the entire observation window to test the persistent instability case.
    replay = Replay(home, home, other, *([home, other] * 2 if risk == "moved" else []))
    runner = replay.runner()
    ran = []

    def run_daily(task):
        ran.append(task)
        runner.claim_started = risk == "submitted"
        raise Manual("需要核对")

    _stub_daily_result(monkeypatch, run_daily)
    assert runner.run(["mail", "sign"]) == "manual"
    assert ran == ["mail"] and not replay.actions


def test_daily_handoff_waits_out_a_moving_menu_before_continuing(monkeypatch):
    home = panel(("菜单", 1188, 47, "menu"))
    moved = panel(("菜单", 1070, 40, "menu"))
    recovered = panel(("菜单", 1191, 47, "menu"))
    replay = Replay(home, home, moved, home, recovered)
    runner = replay.runner()
    ran = []

    def run_daily(task):
        ran.append(task)
        if task == "mail":
            raise Manual("需要核对")
        return "done", "已完成"

    _stub_daily_result(monkeypatch, run_daily)
    assert runner.run(["mail", "sign"]) == "manual"
    assert ran == ["mail", "sign"] and not replay.actions
