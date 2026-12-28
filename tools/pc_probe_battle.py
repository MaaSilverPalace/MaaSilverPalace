"""Non-claiming PC battle checks for the manual probe."""

import json
import re
from dataclasses import asdict
from unittest.mock import patch

from msa import screens
from msa.combat_modes import COMBAT_MODES, DEFAULT_COMBAT_MODE, MODE_LABELS
from msa.dungeons import GROUP_BY_NAME, energy_cost
from msa.ui_stability import near, stable_pair

# Keep CLI choices importable before --data selects the user directory.
DEFAULT_TRIAL_STAGE = "证人的裁决"
TRIAL_STAGES = tuple(name for name in GROUP_BY_NAME if energy_cost(name) == 30)
TRIAL_ROUNDS = (1, 2, 3)


def trial_settings(book, name, mode=None):
    """Read the desktop's combat inputs, keeping all spending terms isolated."""
    from msa import farming
    from msa.farm_plan import load_plan
    from msa.practice import Practice

    path = book.root / "settings.json"
    saved = Practice(mode=DEFAULT_COMBAT_MODE)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))["Practice"]
            # Practice.parse also handles teaching requests. Only a combat
            # settings file should default to an actual battle strategy.
            saved = Practice.parse({"mode": DEFAULT_COMBAT_MODE, **data})
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("settings.json 中的战斗设置无法核实，未开始实测") from exc

    saved_plan = load_plan(book.root)
    revision = saved_plan["Revision"] if saved_plan is not None else None
    plan = farming.read_plan(book, revision, include_complete=True)
    if mode is None:
        mode = plan[name].apply(saved).mode if plan and name in plan else saved.mode
    if mode not in COMBAT_MODES:
        choices = "、".join(MODE_LABELS.values())
        raise ValueError(f"实测仅支持{choices}，请核对已选模式")
    settings = Practice(
        mode=mode, seconds=saved.seconds, interval_ms=saved.interval_ms,
        hold_ms=saved.hold_ms, burst_ms=saved.burst_ms,
        tier=0, rounds=1, reward="single", cap=30, refill=False,
    )
    return settings, revision


def play_trials(worker, serial, name, rounds, log, *, mode=None):
    """Run isolated single challenges. Only a verified exit advances the count."""
    from msa import energy, rewards
    from msa.flow import Manual
    from msa.ledger import Ledger
    from msa.pipeline.context import Stopped
    from msa.vision import USER

    class VerifiedExit(Stopped):
        """Leave this trial before the payout path without recording a failure."""

    if (name not in TRIAL_STAGES or energy_cost(name) != 30
            or type(rounds) is not int or rounds not in TRIAL_ROUNDS):
        raise ValueError("实测仅支持指定普通本 1 至 3 局")
    settings, revision = trial_settings(Ledger(serial, worker.emit, USER), name, mode)
    run_request = worker._run_request
    returned_stage = ""

    def start_round(runner, request):
        # Each handle() creates a new Runner. Pass only the prior stage name,
        # never the old prompt or its coordinates. Navigation must find it anew.
        nonlocal returned_stage
        if (runner.serial != serial or not runner.device.is_pc
                or runner.single_stage != name or runner.farm_targets != [name]
                or runner.farm_revision != revision or request.get("battle") != settings):
            raise Manual("实测的设备、目标、策略或计划版本已变化，停止后续实测")
        if returned_stage:
            runner.pc_returned_stage, returned_stage = returned_stage, ""
            runner.log(f"上局已核实退出「{runner.pc_returned_stage}」，优先检查现场入口")
        try:
            return run_request(runner, request)
        except VerifiedExit:
            # A real stop, focus loss or manual intervention must propagate.
            return "done"

    def stop(*args, **kwargs):
        raise Manual("实测禁止补充精力，已停止")

    def decline(runner, book, row, current):
        nonlocal exited
        if (exited or runner.battle_name != name or current != settings
                or row.get("task") != screens.battle_task(runner.battle_tier, name)
                or row.get("state") != "verified" or row.get("claim")
                or not re.fullmatch(r"([1-9]\d?)/\1", row.get("progress", ""))
                or row.get("receipt") or book.latest("battle") != row):
            raise Manual("实测副本或战斗记录不符，未操作")
        decline_reward(runner)
        book.save(row, "cancelled", "实测已放弃奖励并退出，未消耗精力")
        exited = True
        # End this worker request before the normal receipt and debit checks.
        raise VerifiedExit("实测完成，未领奖、未补充")

    # Exercise the production single-stage checks, replacing only resource actions.
    with (patch.object(rewards, "submit", decline),
          patch.object(energy, "restore", stop), patch.object(worker, "_run_request", start_round)):
        for number in range(1, rounds + 1):
            worker.wait()
            exited = False
            label = f"「{name}」第 {number}/{rounds} 局"
            log(f"{label} · 开始 · 最高已解锁 · {MODE_LABELS[settings.mode]} · 时限 {settings.seconds} 秒"
                f" · 间隔 {settings.interval_ms} 毫秒 · 短按 {settings.hold_ms} 毫秒"
                f" · 长按 {settings.burst_ms} 毫秒 · 不领奖、不补充")
            status = worker.handle({
                "op": "run", "tasks": ["enter", "battle"], "serial": serial, "pc": True,
                "options": {"claim_monthly": False, "claim_mail": False, "claim_sign": False},
                "intent": "stage_single", "singleStage": name, "farmTargets": [name],
                "farmRevision": revision, "allowWeekly": False, "battle": asdict(settings),
                "autoLaunch": False, "closeAfterRun": False, "restartAfterUpdate": False,
            })
            worker.wait()
            if not exited or status != "done":
                raise RuntimeError(f"{label} · 未核实退出，停止后续实测 · {status}")
            returned_stage = name
            log(f"{label} · 已核实放弃奖励并退出，未领取奖励")


def resume_trial(runner, book, name):
    """Finish an interrupted, verified victory without entering another challenge."""
    from msa import combat_nav
    from msa.flow import Manual

    row = book.latest("battle") or {}
    task = row.get("task")
    before = row.get("before", {})
    options = row.get("options", {})
    tier = next((t for t in screens.TIERS[1:] if task == screens.battle_task(t, name)), None)
    if (not runner.device.is_pc or name not in TRIAL_STAGES or not tier
            or row.get("serial") != runner.serial or row.get("state") != "verified"
            or row.get("receipt") or row.get("claim") or before.get("cost") != 30
            or before.get("item") != task["name"] or options.get("refill") is not False
            or options.get("rounds") != 1 or options.get("reward") != "single"
            or options.get("cap") != 30 or not re.fullmatch(r"([1-9]\d?)/\1", row.get("progress", ""))):
        raise Manual("没有匹配的未领奖实测胜局，未操作")
    runner.task = "battle"
    runner.battle_name = runner.single_stage = name
    runner.battle_tier = tier
    runner.reward_search = combat_nav.RewardSearch()
    runner.reward_search.verified_win = True
    runner.log(f"接续「{name}·{tier}」战后寻路，不开新局")
    combat_nav.follow(runner)
    if book.latest("battle") != row:
        raise Manual("实测记录变化，未操作奖励页")
    decline_reward(runner)
    book.save(row, "cancelled", "实测已放弃奖励并退出，未消耗精力")


def decline_reward(runner):
    """Inspect both prices and the balance, then only use the negative control."""
    from msa.energy import balance, gained_one
    from msa.flow import Manual

    previous = None
    ticked = False

    def offer(_):
        nonlocal previous, ticked
        view = runner.vision.read(runner.device.screenshot())
        if not view.pc or view.guard:
            raise Manual("奖励弹窗有风险，未点击")
        if view.dark or view.transition:
            return None
        if screens.reward_prompt(view) and (have := screens.energy(view)):
            balance(have)
            if previous and previous != have:
                if ticked or not gained_one(previous, have):
                    raise Manual("奖励页精力读数冲突，未点击")
                ticked = True
                runner.log("奖励页精力自然恢复 1 点，重新核实")
            previous = have
            if button := screens.at(view, "放弃奖励", 525, 507, 16, 9, .95):
                return button.point, have

    pair = stable_pair(runner.wait, offer, lambda a, b: a[1] == b[1] and near(a[0], b[0], 6))
    if not pair:
        raise Manual("未确认单倍和双倍奖励页，未操作")
    point, have = pair[1]
    runner.wait(0)
    runner.device.tap(*point)
    runner.log(f"精力 {have} · 单倍 30 · 双倍 60 · 已点击放弃奖励")
    confirm_exit(runner)


def exit_control(view):
    if (not view.pc or view.size != screens.BASE or view.dark or view.transition
            or view.guard or view.in_menu):
        return None
    if (screens.at(view, "将放弃奖励并退出当前历练[，,]是否确认[？?]", 636, 351, 20, 10, .95)
            and screens.at(view, "取消", 525, 426, 16, 9, .95)
            and len([h for h in view.hits if not h.icon and h.point[1] < 682
                     and h.score >= .60]) == 3):
        return screens.at(view, "确认", 754, 426, 16, 9, .95)


def confirm_exit(runner):
    from msa.flow import Manual
    from msa.states import identify

    def observe(_):
        view = runner.vision.read(runner.device.screenshot())
        if button := exit_control(view):
            return button.point

    pair = stable_pair(runner.wait, observe, lambda a, b: near(a, b, 6))
    if not pair:
        raise Manual("未确认放弃奖励并退出的提示，已停止")
    runner.wait(0)
    runner.device.tap(*pair[1])
    runner.log("已确认放弃奖励并退出当前历练")

    def outside(_):
        view = runner.vision.read(runner.device.screenshot())
        state = identify(view).key
        if (view.pc and not view.guard and not view.transition and not screens.overlay(view)
                and state in ("home", "battle_stage")):
            target = getattr(runner, "single_stage", None)
            if state == "battle_stage" and target and screens.stage_name(view) != target:
                raise Manual("退出后副本与本局目标不符，停止后续实测")
            return state

    if not stable_pair(runner.wait, outside, lambda a, b: a == b, attempts=14):
        raise Manual("已确认退出，未核实返回画面，不重复点击")
    runner.log("已返回场外，未领取奖励")
