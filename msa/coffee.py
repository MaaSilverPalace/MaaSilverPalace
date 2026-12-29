"""One café session with verified stage, spending limit and settlement."""

from __future__ import annotations

from contextlib import nullcontext

from . import pc_coffee
from .adb import FocusLost
from .coffee_nav import ScheduleTooLow, exit_menu, prepare, route_to_shop, select_stage
from .coffee_settlement import (
    _peak_selection,
    _peak_total,
    _regenerated,
    _stable_schedule,
    claim_reward,
    config,
    finish_claim,
    inspect_clear,
    leave,
)
from .coffee_view import (
    STAGES,
    Stage,
    _completed,
    _menu_balance,
    _pc_clear,
    _schedule,
    add_fields,
    clear_cards,
    counter,
    crystal_info,
    info,
    peak_info,
    peak_score,
    peak_summary,
    round_seconds,
    selected,
    settlement,
    shop_anchor,
)
from .flow import Manual

REPLAY = {"tab": "coffee", "name": "咖啡工坊", "progress": ""}


class AlreadyCleared(Manual):
    """The selected normal stage already meets its goal."""


def run(runner, book, task, mode, options, row):
    stage, reserve = config(options)
    if mode in ("run", "preview"):
        if options.get("autoPeak") and getattr(runner.device, "is_pc", False) is True:
            prepare(runner, stage, peak_reserve=reserve)
        else:
            prepare(runner, stage)
    before, point = _stable_schedule(
        runner, lambda view: info(view, stage.id, options.get("allowFirst", False))
    )
    if options.get("clearOnly") and (before["score"] or 0) >= stage.goal:
        raise AlreadyCleared(f"「{stage.name}」已通关")
    claim = options.get("claimReward", False)
    budget = options.get("peakLimit", stage.reward)
    required = reserve + (budget if claim else 0)
    if before["have"] < required:
        raise ScheduleTooLow(f"当前行程 {before['have']}，需 {required}（含预留 {reserve}），已跳过本局")
    if mode in ("run", "preview"):
        record = "首次挑战" if before["score"] is None else f"历史 {before['score']} PT"
        row = book.preview(
            "coffee",
            task,
            before,
            f"{stage.name} · {record} · 行程 {before['have']}/300 · "
            + ("按可用行程领取，每份 2 行程" if options.get("autoPeak")
               else f"仅达到 {budget} 行程档时领取" if claim and stage.id == "peak" and "peakLimit" in options
               else f"领奖消耗 {stage.reward} 行程" if claim else "跳过营业奖励"),
            options,
            replay=task == REPLAY,
        )
        if mode == "preview":
            return
    if row["options"] != options or (
        row["before"] != before and not _regenerated(row["before"], before)
    ):
        raise Manual("关卡、余额或历史营收有变化，请重新预览")
    pending = book.boundary(
        row, runner, point, f"已记录行程与标价 · {stage.name}"
        + (f" · 目标 {stage.goal} PT" if stage.goal else " · 持续接单至结算")
    )
    try:
        play(runner, book, pending, inspect_items=mode != "run")
    except FocusLost:
        interrupted(book, pending["id"])
        raise


def resume_peak(runner, book, options, scene):
    """Continue the original scored PC round, never start or replay a round."""
    from datetime import datetime

    from . import game_day

    row = book.review_row(runner, "coffee", REPLAY)
    try:
        entered = datetime.fromisoformat(row["entered_at"])
        last = datetime.fromisoformat(row["at"])
    except (KeyError, TypeError, ValueError) as exc:
        raise Manual("缺少原局营业时间，未操作") from exc
    if (not getattr(runner.device, "is_pc", False) or row["state"] != "pending"
            or row.get("replay") is not True or row.get("options") != options
            or options.get("autoPeak") is not True or not game_day.start() <= entered <= last
            or type(row.get("score")) is not int or row["score"] < 500
            or "after" in row or "rewardClaimed" in row):
        raise Manual("本次设置、成绩或日期与原局不符，未操作")
    if row.get("claimSent") is True and scene == "coffee_clear":
        runner.log("继续核对已提交的营业回执，不重复领取")
        finish_claim(runner, book, row)
    elif scene == "coffee_result" and not ({"claimSent", "claimBalance", "claimCost", "submitted_at"} & row.keys()):
        runner.log("继续核对原局峰值营业结算，未重新开局")
        claim_reward(runner, book, row, resume=True)
    else:
        raise Manual("当前结算页与原局领奖状态不符，不重复领取")


def interrupted(book, token):
    row = book.latest("coffee")
    if not row or row["id"] != token or row["state"] not in {"pending", "verified"}:
        return
    book.save(
        row,
        row["state"],
        f"{row['before']['item']} · 游戏离开前台，已停止",
        interrupted=True,
    )


def stable_peak_summary(runner):
    """Only the score and continue button are required to leave the score card."""
    from .jobs import stable

    counts = []

    def read(view):
        (score, count), point = peak_summary(view)
        counts.append(count)
        return score, point

    score, point = stable(runner, read)
    # Use only the pair accepted by stable, even if the card was still moving.
    completed = counts[-1] if counts[-1] == counts[-2] else None
    return (score, completed), point


def advance_peak(runner, book, pending):
    """Record a confirmed score before leaving the card, including on recovery."""
    if pending["options"].get("stage") != "peak":
        raise Manual("当前成绩页与所选营业模式不一致")
    (score, completed), point = stable_peak_summary(runner)
    if pending.get("score", score) != score:
        raise Manual("当前成绩与已记录的峰值营业评分不一致")
    summary = f"峰值营业 · 经营评分 {score}"
    fields = {"score": score}
    if completed is not None and completed <= pending.get("orders", 0):
        summary += f" · 完成 {completed} 单"
        fields["completedOrders"] = completed
    pending = book.save(pending, "pending", summary, **fields)
    runner.wait(0)
    runner.device.tap(*point)
    return pending, runner.until({"coffee_result", "coffee_failed"}, 15, "未确认峰值营业领奖页面")


def play(runner, book, pending, *, inspect_items=True):
    from .orders import serve

    def submitted(count, description, sales):
        nonlocal pending
        entry = {"order": count, "recipe": description, "sales": sales}
        pending = book.save(
            pending,
            "pending",
            f"第 {count} 单 · {description}"
            + (f" · 营收 {sales} PT" if sales is not None else ""),
            orders=count,
            receipts=[*pending.get("receipts", []), entry],
        )

    stage = pending.get("options", {}).get("stage")
    # Load during the transition into the shop. Restore the queue's original
    # reader before the result, balance and reward checks.
    peak = stage == "peak" and getattr(runner.device, "is_pc", False) is not True
    reader = getattr(runner.vision, "timed_ocr", nullcontext) if peak else nullcontext
    with reader():
        if peak:
            backend = getattr(runner.vision, "backend", "auto")
            reason = getattr(runner.vision, "fallback", "")
            mode = "DirectML 快速模式" if backend == "fast" else f"常规模式（{backend}）"
            runner.log("峰值营业 · 配单识别 · " + mode + (f" · 快速模式回退 {reason}" if reason else ""))
        first = runner.until({"coffee_beans"}, 60, "请核对营业状态")
        seconds = round_seconds(first)
        deadline = runner.clock() + max(260, (seconds or 300) + 20)
        served = serve(
            runner, submitted, pending["before"]["goal"],
            heat=stage in {"bold", "challenge", "theory", "peak"}, seconds=seconds,
        )
    pending = book.save(
        pending, "pending", f"已提交 {served} 份订单 · 等待自动结算", orders=served
    )
    result = runner.until(
        {"coffee_result", "coffee_failed", "coffee_score"},
        330 if not pending["before"]["goal"] else max(12, round(deadline - runner.clock())),
        "未识别到营业结果，不会再次挑战",
    )
    if result.scene == "coffee_score":
        pending, result = advance_peak(runner, book, pending)
    if result.scene == "coffee_failed":
        book.save(pending, "failed", "营业未达标，未消耗行程")
        if result.pc:
            pc_coffee.dismiss_failure(runner, result)
        raise Manual("营业未达标，未领取奖励，不自动重开")
    if result.pc:
        # The PC receipt slides up after the buttons first become legible.
        # Never use the moving frame for a price or a click.
        runner.wait(.55)
    if pending["options"].get("peakLimit") and pending.get("score", 0) < pending["options"]["peakLimit"] * 250:
        if "score" not in pending:
            raise Manual("未确认峰值营业评分，未领取奖励")
        leave(runner, book, pending, inspect_items=False)
    elif pending["options"].get("claimReward") is True:
        claim_reward(runner, book, pending)
    else:
        leave(runner, book, pending, inspect_items=inspect_items)


def finish_replay(runner, book, row):
    """Do not open or update the season log for an independent café round."""
    if row["state"] != "verified" or "after" not in row:
        raise Manual(
            f"请在结算页或「{row['before']['item']}」的日常营业页核对，不会重开"
        )
    if row.get("claimSent") and row.get("rewardClaimed"):
        # The debit was already verified on two menu frames. Do not overwrite
        # that receipt with a third, potentially incomplete, OCR reading.
        book.save(row, "complete", row["message"])
        return
    current = runner.observe()
    if current.scene in ("coffee_menu", "coffee_peak"):
        balance = _schedule(current)
        if not balance:
            raise Manual("请等待关卡列表显示空闲行程后再次核对")
        value = int(balance.split("/")[0])
        if value > 300:
            raise Manual("请复核工坊余额")
        row = {**row, "after": {**row["after"], "have": value}}
    elif current.scene != "home":
        raise Manual("请回到工坊列表核对结果")
    before = row["before"]
    # The last order can go straight to the score screen without a sales update.
    if row.get("score") is not None:
        summary = _completed(row) or f" · 经营评分 {row['score']:,} PT"
    else:
        last = next((e["sales"] for e in reversed(row.get("receipts", [])) if e.get("sales") is not None), None)
        summary = f" · 最近营收 {last} PT" if last is not None else " · 营业完成"
    book.save(
        row,
        "complete",
        f"{before['item']}{summary} · 行程 {before['have']} → {row['after']['have']}",
    )


def reconcile_menu(runner, book, row, current):
    """Review an interrupted round without starting another or claiming anything."""
    if (row.get("claimSent") or not row.get("replay")
            or row["state"] != "pending" or row["task"] != REPLAY):
        raise Manual("请在原任务核对结果")
    stage, _ = config(row["options"])
    before = row["before"]
    if before["item"] != stage.name or before["cost"] != stage.reward:
        raise Manual("记录的关卡或标价不匹配")
    failed = current.pc and current.scene == "coffee_failed"
    if failed:
        current = pc_coffee.dismiss_failure(runner, current)
    # PC returns to the last unlocked stage, not necessarily the one just played.
    if current.pc and current.scene == "coffee_menu" and stage.id != "peak":
        select_stage(runner, current, stage)
    now, _ = _stable_schedule(runner, lambda f: info(f, stage.id, True))
    if now["have"] < before["have"]:
        raise Manual("未提交领奖但行程减少，请确认账号和关卡")
    if before["score"] is not None and (
        now["score"] is None or now["score"] < before["score"]
    ):
        raise Manual("历史营收低于开始前，请确认账号和关卡")
    best = "暂无记录" if now["score"] is None else f"{now['score']} PT"
    outcome = "营业未达标，未领奖" if failed else "本局结算未确认"
    book.save(
        row,
        "failed" if failed else "complete",
        f"{stage.name} · 行程 {before['have']} → {now['have']} · 历史最高 {best} · {outcome}",
        after={"have": now["have"], "score": now["score"]},
        settlementSeen=failed,
    )


__all__ = [
    "REPLAY",
    "STAGES",
    "AlreadyCleared",
    "ScheduleTooLow",
    "Stage",
    "_completed",
    "_menu_balance",
    "_pc_clear",
    "_peak_selection",
    "_peak_total",
    "add_fields",
    "advance_peak",
    "claim_reward",
    "clear_cards",
    "config",
    "counter",
    "crystal_info",
    "exit_menu",
    "finish_claim",
    "finish_replay",
    "info",
    "inspect_clear",
    "interrupted",
    "leave",
    "peak_info",
    "peak_score",
    "peak_summary",
    "play",
    "prepare",
    "reconcile_menu",
    "round_seconds",
    "route_to_shop",
    "run",
    "selected",
    "settlement",
    "shop_anchor",
    "stable_peak_summary",
]
