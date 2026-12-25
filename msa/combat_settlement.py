"""Combat ledger settlement, reconciliation and receipt review."""

from __future__ import annotations

import re
from datetime import datetime

from . import energy, farming, game_day, rewards
from . import screens as s
from .combat_read import read
from .dungeons import GROUPS, energy_cost
from .flow import GUIDE_PAGES, Manual
from .ledger import Ledger


def _recent(row):
    try:
        now = datetime.now()
        paid = datetime.fromisoformat(row.get("claim_at", row["at"]))
        recorded = datetime.fromisoformat(row["at"])
        return paid <= recorded <= now and (now - paid).total_seconds() <= 180
    except (ValueError, TypeError, KeyError):
        return False


def _same_day(row):
    submitted = datetime.fromisoformat(row.get("claim_at", row["at"]))
    now = datetime.now()
    return submitted <= now and game_day.start(submitted) == game_day.start(now)


def archive(book, row):
    if not row.get("claim") or (row.get("matched") is not False and _same_day(row)):
        raise Manual("请先核对上次结算，未归档")
    book.save(row, "expired", "手动归档 · 领奖扣费未核实，保留原周期限制")


def reconcile(runner, book, row, first=None):
    weekly = row["before"].get("weekly")
    claimed = row.get("claim")
    if claimed and not _same_day(row):
        raise Manual("领奖时间异常或已跨游戏日，无法用当前余额核实旧扣费")

    def check(view=None):
        if view is None:
            view = read(runner)
        if (
            view.guard
            or s.overlay(view)
            or view.scene not in ("training", "battle_stage")
            or runner.last_state.mode == "wait"
        ):
            raise Manual("请打开历练目录或难度页核对精力")
        if weekly is not None and (
            s.GROUP_BY_NAME.get(s.stage_name(view)) != "cases"
            or s.stage_name(view) != row["task"]["name"].rpartition("·")[0] or s.weekly_left(view) is None
        ):
            raise Manual("请打开对应重案回顾难度页，同时核对周奖励次数和精力")
        return s.energy(view), s.weekly_left(view) if weekly is not None else None

    after, left = check(first)
    before = row["before"]["have"]
    runner.wait(0.28)
    later = check()
    if (
        (weekly is None or getattr(runner.device, "is_pc", False) is True)
        and row.get("receipt")
        and claimed
        and after
        and later[0]
    ):
        # The directory can still show the pre-claim balance on its first
        # render. Observe only. Never return to the prompt or resubmit here.
        stale = energy.balance(before)
        for _ in range(4):
            if ((after, left) == later and energy.balance(after) < stale
                    and (weekly is None or weekly == left + 1)):
                break
            if energy.balance(later[0]) > stale + 1:
                break
            after, left = later
            runner.wait(0.4)
            later = check()
            if not later[0]:
                break
    if (
        not after
        or (after, left) != later
        or after.split("/")[1] != before.split("/")[1]
    ):
        raise Manual("精力读数不稳定，未更新记录")
    delta = int(before.split("/")[0]) - int(after.split("/")[0])
    cost = row["before"]["cost"]
    if (
        weekly is None
        and claimed
        and row.get("receipt")
        and delta in (-1, 0)
        and _recent(row)
    ):
        # Preserve the verified receipt and its original timestamp. A cached
        # balance must not close the entry or permit another submission.
        raise Manual(
            "已确认结算，精力扣减尚未显示。不会再次领奖"
        )
    matched = bool(
        row.get("receipt") is True
        and claimed
        and rewards.COST.get(claimed) == cost
        and (claimed == "weekly") == (weekly is not None)
        and cost - 1 <= delta <= cost
    )
    if weekly is not None:
        matched = matched and claimed == "weekly" and weekly == left + 1
    note = "结算已核实" if matched else "仅核对余额，未确认领奖"
    if weekly is not None:
        note += f" · 周奖励 {weekly} → {left}"
    state = "complete"
    if claimed and not matched:
        state = "verified" if row.get("receipt") else "pending"
        note += " · 扣费待复核"
    book.save(
        row,
        state,
        f"{note} · {before} → {after}",
        after={"have": after, **({"weekly": left} if weekly is not None else {})},
        matched=matched,
    )
    if claimed and not matched:
        raise Manual(
            "已记录余额，奖励或扣费仍待核实。可在历练目录或难度页再次核对，不会重新领奖"
        )
    if weekly is not None and not claimed and weekly != left:
        raise Manual("周奖励次数发生变化，未确认结算，已停止")
    return after


def return_to_balance(runner, book, receipt, *, same_stage=False):
    from .combat_nav import open_gate, select_stage, stable_tap, training, wait_for

    view = wait_for(
        runner, {"home", "menu", "growth", *GUIDE_PAGES, *GROUPS, "battle_stage"}, 55
    )
    if receipt.get("claim") == "weekly":
        name = receipt["task"]["name"].rpartition("·")[0]
        if name != runner.battle_name or s.GROUP_BY_NAME.get(name) != "cases":
            raise Manual("重案回顾记录不符，未继续挑战")
        if view.scene != "battle_stage":
            # The two weekly cards open the balance page without entering combat.
            original = runner.task
            try:
                runner.task = "battle_balance"
                page = view if view.scene == "training" else training(runner)
                view = select_stage(runner, page, name)
            finally:
                runner.task = original
        return reconcile(runner, book, receipt, view)
    # The results screen does not show the remaining energy. For a repeat,
    # read it on the local difficulty page and leave that page open.
    if same_stage and view.pc:
        # The city HUD appears before the F legend on the first few frames.
        for _ in range(4):
            if view.scene != "home" or open_gate(view) or s.overlay(view):
                break
            runner.wait(.32)
            view = read(runner)
        if view.guard or s.overlay(view):
            raise Manual("返回沙漏时出现弹窗，未继续挑战")
    if same_stage and open_gate(view):
        stable_tap(runner, view, open_gate, "原地开启历练")
        view = wait_for(runner, {"battle_stage"}, 15)
    if same_stage and view.scene == "battle_stage":
        if s.stage_name(view) != runner.battle_name:
            raise Manual("原地入口与本局副本不符，未继续挑战")
        runner.log(f"同关连刷 · 已回到「{runner.battle_name}」难度页")
        return reconcile(runner, book, receipt, view)
    if view.scene in ("battle_stage", "training"):
        return reconcile(runner, book, receipt, view)
    # Opening the guide for the post-run balance is a distinct navigation.
    original = runner.task
    try:
        runner.task = "battle_balance"
        if runner.last_state.key != "battle_stage":
            training(runner)
    finally:
        runner.task = original
    return reconcile(runner, book, receipt)


def review(runner, book, row, token):
    """An explicit receipt review never enters, chooses a tier or submits a claim."""
    view = read(runner)
    # The results fade can precede both the exit button and the item text.
    deadline = runner.clock() + 6
    while (
        runner.last_state.key in ("unknown", "black", "world_loading")
        and runner.clock() < deadline
    ):
        runner.wait(0.45)
        view = read(runner)
    if view.scene in ("training", "battle_stage"):
        return reconcile(runner, book, row, view)
    if row.get("matched") is False:
        raise Manual("上次扣费未核实，请打开历练目录或难度页，仅核对余额")
    # The process can end after the two loot reads and before the exit tap,
    # or after leaving the result but before the balance is visible. Only a
    # current, explicitly selected receipt may trigger either navigation.
    saved = row["state"] == "verified" and row.get("receipt") is True
    single = (
        token
        and token == row["id"]
        and book.serial == runner.serial
        and book.latest("battle") == row
        and row.get("claim") == "single"
        and row["before"].get("cost") == 30
        and row["before"].get("weekly") is None
        and row.get("options", {}).get("reward") == "single"
        and _recent(row)
        and re.fullmatch(r"([1-9]\d?)/\1", row.get("progress", ""))
    )
    if runner.last_state.key != "battle_success":
        if (
            single
            and saved
            and runner.last_state.mode == "ready"
            and view.scene in ("home", "guide", "tutorial")
            and not s.overlay(view)
            and not view.dark
        ):
            runner.log("已有单倍结算凭据 · 仅前往历练目录核对余额")
            return return_to_balance(runner, book, row)
        raise Manual("请打开历练目录或难度页核对精力")
    if (
        not single
        or not (
            (row["state"] == "pending" and not row.get("receipt"))
            or (saved and row.get("loot"))
        )
        or not s.victory(view)
        or any(h.text == "双倍" for h in view.hits)
    ):
        raise Manual("未确认对应的单倍结算，请手动退出历练并在历练目录核对余额")
    runner.log("核对上次单倍结算 · 仅在掉落清单一致后退出历练并复查余额")
    receipt = rewards.finish(runner, book, row, review=True)
    return return_to_balance(runner, book, receipt)


def exit_defeat(runner):
    from .combat_nav import stable_tap, wait_for

    weekly = energy_cost(runner.battle_name) == 60
    stable_tap(
        runner,
        read(runner),
        s.weekly_exit if weekly else s.defeat,
        "退出重案回顾" if weekly else "复苏并返回城市",
    )
    return wait_for(runner, {"home", "menu", "battle_stage", "growth", *GROUPS}, 55)


def location_tier(runner, settings, root):
    """Only an explicit, current plan can replace a different open PC difficulty."""
    queue = farming.read_plan(Ledger(runner.serial, runner.emit, root), runner.farm_revision)
    runner.expected_name = next(iter(queue)) if queue else None
    runner.battle_name = runner.expected_name or s.DRILL
    runner.repeat_stage = False
    if queue:
        settings = queue[runner.battle_name].apply(settings)
    return settings.tier
