"""Daily Chronicle drill. The cost is one single payout or zero."""

from . import combat, energy, farming, game_day, warrant
from .combat_modes import COMBAT_MODES
from .dungeons import GROUP_BY_NAME, energy_cost
from .flow import Manual
from .ledger import Ledger
from .practice import Practice
from .vision import USER

STAGES = ("燃烧实验", "实战锻炼", "英雄的道路", "重力实验")
PC_SINGLE_STAGES = tuple(name for name in GROUP_BY_NAME if energy_cost(name) == 30)
ENERGY = "消耗任意精力"
LOGIN = "登录游戏1次"
GOALS = {
    LOGIN: (1, "登录"),
    ENERGY: (1, "精力"),
    "累计获得2000点盎司": (2000, "盎司"),
    "任意角色施放技能3次": (3, "技能"),
}


def _complete(row):
    target = GOALS[row.name][0]
    return row.progress == f"{target}/{target}" and row.status in {
        "已领取",
        "可领取",
        "已完成",
    }


def progress(rows):
    today = [row for row in rows if row.tab == "day"]
    by_name = {row.name: row for row in today}
    if len(today) != len(GOALS) or set(by_name) != GOALS.keys():
        return None
    for name, row in by_name.items():
        if not warrant.ratio(row.progress):
            return None
        done, goal = map(int, row.progress.split("/"))
        if goal != GOALS[name][0] or not (
            _complete(row) or (done < goal and row.status == "进行中")
        ):
            return None
    return by_name


def verdict(rows):
    found = progress(rows)
    if not found:
        return "manual", "当日纪事未读全，请核对任务和进度"
    missing = [
        f"{label} {found[name].progress}"
        for name, (_, label) in GOALS.items()
        if not _complete(found[name])
    ]
    done = len(found) - len(missing)
    if missing:
        return "manual", f"当日达标 {done}/{len(found)} · 还差 " + "、".join(missing)
    claimed = sum(m.status == "已领取" for m in found.values())
    return "done", f"当日达标 {done}/{len(found)} · 已领 {claimed} 项"


def _terms(runner, settings, stage, *, single=False):
    # Only an explicitly selected PC challenge uses the full ordinary catalogue.
    pc_single = single and getattr(runner.device, "is_pc", False) is True
    if (
        not runner.serial
        or stage not in (PC_SINGLE_STAGES if pc_single else STAGES)
        or getattr(runner, "farm_targets", None) != [stage]
        or getattr(runner, "allow_weekly", False)
        or not isinstance(settings, Practice)
        or settings.mode not in COMBAT_MODES
        or (settings.refill and not single)
        or settings.rounds != 1
        or settings.cap != 30
        or settings.reward != "single"
    ):
        raise ValueError("指定单局只允许已确认的普通本、单倍一局和 30 点上限")
    combat.validate(settings, settings.fight_intent)


def validate(runner, queue, settings, intent):
    if (
        intent != "daily_single"
        or queue[-2:] != ["battle", "warrant"]
        or "day" not in runner.options.warrant_tabs
    ):
        raise ValueError("行令日常需要明确授权并检查当日纪事")
    _terms(runner, settings, runner.daily_stage)


def validate_single(runner, queue, settings, intent):
    """An explicit one-off challenge is never a daily or a normal farm run."""
    if (
        intent != "stage_single"
        or queue != ["enter", "battle"]
        or runner.daily_stage is not None
    ):
        raise ValueError("单次挑战需要单独确认，只能执行进入游戏和战斗")
    _terms(runner, settings, runner.single_stage, single=True)


def authorize_single(runner, settings, book):
    _terms(runner, settings, runner.single_stage, single=True)
    if runner.expected_name != runner.single_stage or runner.battle_budget != 30:
        raise Manual("单次挑战的目标或预算已变化，未进本")
    farming.stage_allowance(book, runner.farm_revision, runner.single_stage)


def same_day(runner):
    if runner.daily_window != game_day.start():
        raise Manual("行令已换日，请重新读取当日纪事，未进本")


def authorize(runner, settings, book):
    # Repeated while the ledger is locked just before preparing the stage.
    _terms(runner, settings, runner.daily_stage)
    same_day(runner)
    if runner.expected_name != runner.daily_stage or runner.battle_budget != 30:
        raise Manual("行令目标或预算已变化，未进本")
    farming.daily_allowance(
        book, runner.farm_revision, runner.daily_stage, runner.daily_window
    )


def run(runner, settings, root=USER):
    _terms(runner, settings, runner.daily_stage)
    runner.log("行令日常 · 先检查当日纪事，已消耗精力时跳过战斗")
    start = game_day.start()
    found = progress(warrant.inspect(runner, ["day"]).rows)
    if not found or not _complete(found[LOGIN]) or start != game_day.start():
        return "manual", "未核对到本日全部纪事和登录进度，未进本"
    if _complete(found[ENERGY]):
        return "satisfied", "消耗任意精力已达标，无需战斗"
    if found[ENERGY].progress != "0/1":
        return "manual", "精力纪事进度不明确，未进本"
    runner.daily_window = start
    runner.expected_name = runner.daily_stage
    runner.battle_budget = 30
    runner.round_cost = 0
    try:
        authorize(runner, settings, Ledger.for_run(runner, root))
        runner.log(
            f"消耗任意精力 0/1 · {runner.daily_stage} · 单倍 1 局 · 预留 {settings.reserve}"
        )
        runner.return_home()
        runner.round_number = 1
        message, _ = combat.once(runner, settings, root)
    except combat.Defeated as exc:
        return "failed", f"行令日常 · {exc} · 不重试"
    except energy.Insufficient as exc:
        return "limited", str(exc)
    except farming.LimitReached as exc:
        return "quota", str(exc)
    if runner.round_cost != 30:
        raise Manual("未核实行令日常的单倍结算，请核对记录")
    runner.battle_budget = 0
    return "done", f"单倍 1 局 · 消耗 30 精力 · {message}"
