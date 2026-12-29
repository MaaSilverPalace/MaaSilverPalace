"""Budgeted drills, from entry to reward reconciliation."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, replace

from . import (
    energy,
    failure_trace,
    farming,
    pc_hud,
    pc_weekly,
    profiling,
    rewards,
    roles,
)
from . import screens as s
from .combat_hud import Controls, read_controls
from .combat_inputs import FightInputs
from .combat_modes import MODE_LABELS, SAVED_MODES
from .combat_progress import FightProgress, HudUpdate
from .combat_read import (
    BUTTONS,
    Hud,
    alternate_controls,
    cancel_assist,
    countdown,
    fading_finish,
    health_text,
    living_hud,
    mark,
    objective,
    read,
    restored_pair,
    same_encounter,
    same_meter,
    scan,
    small_goal,
)
from .combat_settlement import (
    _recent,
    _same_day,
    archive,
    exit_defeat,
    location_tier,
    reconcile,
    return_to_balance,
    review,
)
from .combat_stage import check_stage_labels, stage
from .dungeons import energy_cost
from .flow import Manual
from .ledger import Ledger, exclusive
from .party import Party
from .practice import local_view
from .rotation import WAIT, Rotation
from .states import State, identify
from .ui_stability import observation_epoch, window_interrupted_since
from .viewport import PCFrame
from .vision import USER, as_bgr

__all__ = [
    "BUTTONS",
    "WAIT",
    "Defeated",
    "Hud",
    "_recent",
    "_same_day",
    "alternate_controls",
    "archive",
    "cancel_assist",
    "check_stage_labels",
    "countdown",
    "exit_defeat",
    "fading_finish",
    "fight",
    "finish_round",
    "health_text",
    "line",
    "living_hud",
    "local_view",
    "location_tier",
    "mark",
    "objective",
    "once",
    "operate",
    "read",
    "reconcile",
    "restored_pair",
    "return_to_balance",
    "review",
    "run_battles",
    "same_encounter",
    "same_meter",
    "scan",
    "small_goal",
    "stage",
    "validate",
]


class Defeated(Manual):
    """Verified end of a lost run. Never start another round automatically."""


def line(vision, image, box, *, threshold=0.85):
    from maa.pipeline import JOCR, JRecognitionType

    hits = vision.recognize(
        JRecognitionType.OCR,
        JOCR(only_rec=True, threshold=threshold),
        as_bgr(image.crop(box)),
    )
    return (
        re.sub(r"\s+", "", hits[0].text)
        if len(hits) == 1 and hits[0].score >= threshold
        else ""
    )


@dataclass(frozen=True, slots=True)
class _CombatFrame:
    tick: float
    now: float
    image: object
    hud: Hud | None
    view: object | None
    sampled: Controls | None


def _log_strategy(runner, settings, pc):
    if settings.mode == "basic":
        runner.log("沿用旧设置 · 仅短按普攻")
        return
    runner.log("角色识别 · " + "、".join(roles.supported_names(pc)) + f" · 蓄力 {settings.burst_ms} 毫秒")
    runner.log(f"{MODE_LABELS[settings.mode]} · 按当前角色和资源选择连招，未匹配时仅短按普攻")


def _capture_battle_frame(runner, progress, inputs):
    runner.wait(max(0, inputs.next_frame - runner.clock()))
    tick = runner.clock()
    profiling.combat_frame_mark(tick, backend=getattr(runner.vision, "backend", ""))
    # Establish the weekly encounter on a full frame before using crops.
    rotation = inputs.rotation
    local_hud = (
        progress.pc and (runner.battle_total == 1 if progress.weekly
                         else rotation.previous_role in roles.PC_ADAPTIVE)
    )
    image = runner.device.screenshot(pc_crops=True) if local_hud else runner.device.screenshot()
    feedback = rotation.feedback if local_hud and not progress.weekly else None
    sampled = None
    if feedback is not None:
        from .combat_hud import pc_controls

        # A matching meter can request a new capture, never authorize a shot.
        seen = runner.clock()
        if seen - tick <= 0.8 and pc_hud.visible_timer(image):
            sampled = pc_controls(image)
            if progress.finish_total is None and feedback.preview(sampled, seen - inputs.active_since):
                # An ammo preview skips the roster and health checks.
                inputs.party.interrupt()
                inputs.next_frame = seen + 0.04
                return None
    view_out = {} if progress.pc else None
    hud = scan(
        runner.vision,
        image,
        weekly=progress.weekly,
        expected_total=runner.battle_total,
        previous=progress.kills,
        **({"stage": runner.battle_name} if progress.weekly else {}),
        view_out=view_out,
    )
    view = view_out.get("view") if view_out is not None else None
    now = runner.clock()
    if isinstance(image, PCFrame) and (not hud or view is not None or now - tick > 0.8):
        image = image.full()
    if hud and runner.battle_total and runner.battle_total != hud.total:
        hud = None
    # Full-screen objectives and the OCR crop are two ways to read a single
    # frame. Both go through the same consecutive-frame confirmation.
    if not hud and not progress.weekly and runner.battle_total and (
        progress.finish_total is not None
        or progress.needs_full_read(now, has_view=view is not None, missing=True)
    ):
        if view is None:
            view = runner.vision.read(image)
        if (identify(view).key == "battle_goal"
                and s.goal_meter(view) == (runner.battle_total, runner.battle_total)):
            hud = Hud(runner.battle_total, total=runner.battle_total)
            now = runner.clock()
    if hud and hud.kills == hud.total and now - tick > 0.8:
        hud = None
    if hud and view is None:
        failure_trace.observed_hud(image, hud)
    return _CombatFrame(tick, now, image, hud, view, sampled)


def _battle_controls(frame, mode, pc):
    if mode == "basic":
        return Controls(pc=pc)
    if frame.sampled is not None:
        # The same capture has now passed the full HUD checks.
        controls = frame.sampled
    elif pc:
        from .combat_hud import pc_controls

        controls = pc_controls(frame.image)
    else:
        controls = read_controls(frame.image)
    if pc:
        controls = replace(controls, pc=True, health=s.health(frame.hud.hp))
    return controls


def _check_battle_timeout(runner, progress, frame, mode):
    if progress.missing_too_long(frame.now):
        detail = ""
        if progress.kills >= 0:
            image = frame.image.full() if isinstance(frame.image, PCFrame) else frame.image
            view = frame.view if frame.view is not None else runner.vision.read(image)
            state = identify(view)
            if state.key == "battle_defeat":
                runner.report(state)
                if s.defeat(view) or (progress.weekly and s.weekly_exit(view)):
                    raise Defeated("战斗失败")
            detail = f" · 上次击败 {progress.kills}/{runner.battle_total}"
        raise Manual(f"战斗标志持续消失{detail}，已停止操作，不重新进本")
    progress.check_stall(frame.now, runner.battle_total, mode)


def _search_battle_reward(runner, progress, frame, view, deadline):
    """Return True for a verified reward, False for another scan, None for other pages."""
    from .combat_nav import REWARD_POLL, confirm_field_reward, reward_field

    if not progress.can_search or frame.hud:
        return None
    ended = (
        progress.pc and not progress.weekly and frame.view is not None
        and pc_hud.arena_ended(runner.vision, frame.image, view)
    )
    if view.pc != progress.pc or not (ended or reward_field(view)):
        return None
    confirmed = confirm_field_reward(
        runner, frame.image, view, min(deadline, progress.last_seen + 35),
        gap=frame.now - progress.last_seen,
    )
    if confirmed:
        runner.weekly_arena = progress.weekly
        runner.report(State(
            "battle_finished", runner.battle_name + " · 已核实战后奖励",
            "wait", hint="尚未领取",
        ))
        return True
    if confirmed is False or ended:
        # Route every subsequent turn through scan(). A live HUD needs a fresh pair.
        if not progress.searching:
            runner.report(State("battle_search", "战斗控件已消失，正在寻找历练奖励", "wait"))
        progress.searching = True
        progress.rollback = True
        runner.wait(REWARD_POLL)
        return False
    return None


def _handle_battle_prompt(runner, progress, state, view):
    from .combat_nav import stable_tap

    if state.key == "battle_squad" and not progress.squad_started and progress.kills < 0:
        runner.report(state)
        stable_tap(runner, view, s.squad_button, "沿用当前队伍开始战斗")
        progress.squad_started = True
        progress.last_seen = runner.clock()
        return True
    if state.key == "battle_tip":
        step = s.tip_step(view)
        if not step or step in progress.tutorials:
            raise Manual("战斗教学未正常翻页，未重复点击")
        runner.report(state)

        def verified_tip(v):
            return s.combat_tip(v) if s.tip_step(v) == step else None

        stable_tap(runner, view, verified_tip, "战斗教学 · " + step)
        progress.tutorials.add(step)
        progress.last_change = progress.last_seen = runner.clock()
        return True
    return False


def _wait_for_controls(runner, progress, frame, state, view):
    prev = progress.kills
    gap = frame.now - progress.last_seen
    if state.key == "battle_assist" and not progress.cancelled:
        runner.report(state)
        cancel_assist(runner, view)
        progress.cancelled = True
        progress.last_seen = runner.clock()
    elif (
        state.key == "home" and not progress.weekly and prev >= 0 and not progress.rollback
        and not s.overlay(view)
        and not any(h.text in ("开启历练", "领取奖励", "对话", "咖啡工坊", "F") for h in view.hits)
    ):
        # One stray home view requires two fresh living HUDs. A second stops input.
        progress.rollback = True
        runner.report(State("battle_wait", "疑似离开战斗，暂停输入并复核", "wait"))
    elif state.key not in (
        "unknown", "battle_hud", "battle_goal", "black", "world_loading", "battle_stage",
    ):
        runner.report(state)
        raise Manual(state.summary + "，已停止战斗输入")
    elif (
        not progress.weekly and prev >= 0 and gap >= 4
        and same_encounter(
            runner.vision, frame.image, view, prev, runner.battle_total, progress.remaining, gap,
        )
    ):
        progress.last_confirmed = frame.now
        runner.report(State(
            "battle_recover", "本局仍在进行，等待战斗按钮恢复", "wait",
            f"{prev}/{runner.battle_total}", "暂停输入",
        ))
    elif gap > 1.0:
        runner.report(State(
            "battle_wait", "等待战斗画面稳定", "wait",
            f"{prev}/{runner.battle_total}" if prev >= 0 else "",
        ))
    runner.wait(0.08)


def _recheck_missing_hud(runner, progress, frame, deadline):
    """Classify a missing/stale HUD. Only independent end evidence can finish."""
    progress.interrupt()
    if not progress.needs_full_read(
        frame.now, has_view=frame.view is not None, missing=not frame.hud
    ):
        runner.wait(0.08)
        return False
    profiling.bump("combat.recheck_branch")
    if frame.view is not None:
        # Reuse the full observation. Approach always acquires a fresh pair.
        view = frame.view
        profiling.bump("combat.full_read_reused")
    else:
        view = runner.vision.read(frame.image)
    state = identify(view)
    progress.last_full = runner.clock()

    result = _search_battle_reward(runner, progress, frame, view, deadline)
    if result is not None:
        return result
    if progress.searching:
        runner.reward_search.reset_pair()
        progress.searching = False
    if state.key in ("battle_defeat", "battle_stage", "world_loading"):
        progress.can_search = False
    if progress.kills < 0:
        if state.key == "item_received" and getattr(runner, "refill_result_pending", False) is True:
            runner.report(state)
            energy.dismiss_refill_result(runner, view)
            progress.last_seen = runner.clock()
            return False
        if state.key == "world_loading" and state.progress:
            # Only advancing loading frames extend the initial HUD timeout.
            percent = float(state.progress.rstrip("%"))
            if progress.loading < percent <= 100:
                progress.loading = percent
                progress.last_seen = runner.clock()
            runner.report(state)
            return False
    elif progress.weekly:
        if progress.pc and runner.battle_total == 1 and pc_hud.completed_trial(view):
            runner.wait(0.25)
            if pc_hud.completed_trial(read(runner)):
                runner.weekly_arena = True
                runner.report(State("weekly_complete", "历练完成，正在定位周奖励", "wait"))
                return True
            return False
        if state.key in ("weekly_claim", "battle_success"):
            runner.report(state)
            return True
    if state.key == "battle_defeat":
        # The title fades in before the labels and the no-cost exit.
        runner.report(state)
        if s.defeat(view) or progress.weekly and s.weekly_exit(view):
            raise Defeated("战斗失败")
        if frame.now - progress.last_seen < 8 and not s.overlay(view):
            runner.wait(0.3)
            return False
        raise Manual("战斗结束，未确认免费复苏按钮")
    if not _handle_battle_prompt(runner, progress, state, view):
        _wait_for_controls(runner, progress, frame, state, view)
    return False


def _confirm_battle_hud(runner, progress, inputs, frame):
    hud = frame.hud
    prev = progress.kills
    gap = frame.now - progress.last_seen
    animation = progress.pc and not progress.rollback and (progress.resumed_at is None or progress.layout_only)
    update = progress.observe(hud, frame.now)
    if update is HudUpdate.ROLLBACK:
        inputs.interrupt()
        runner.log(
            f"暂停输入，复核击败数和倒计时 · {prev}/{hud.total}、{progress.remaining} 秒"
            f" → {hud.kills}/{hud.total}、{hud.seconds} 秒"
        )
        runner.wait(0.12)
        return False
    if update is HudUpdate.RECHECK:
        runner.report(State(
            "battle_recheck", "正在复核本局进度和生命", "wait", f"{hud.kills}/{hud.total}",
        ))
        runner.wait(0.12)
        return False
    if update is HudUpdate.JUMP:
        inputs.interrupt()
        runner.report(State("battle_wait", "正在复核击败数变化", "wait", f"{prev}/{hud.total}"))
        runner.wait(0.08)
        return False
    if update is HudUpdate.RECOVERED:
        hp = s.health(hud.hp)
        inputs.resume(frame.now, same_fighter=bool(animation and hp and hp[1] == inputs.party.maximum))
        runner.log(f"本局已恢复 · 核对两帧后继续 · 中断 {gap:.1f} 秒")
    if hud.kills > prev:
        runner.log(f"{runner.battle_name} · 已击败 {hud.kills}/{hud.total} · 剩余 {hud.seconds} 秒")
    if progress.pc and not progress.weekly and hud.total == 1 and hud.kills == 0:
        progress.observe_boss(pc_hud.boss_health_width(frame.image), frame.now)
    # PC weekly arenas have their own objective and orb, never a normal pin.
    progress.can_search = not progress.weekly or (not progress.pc and getattr(runner, "allow_weekly", False))
    runner.report(State(
        "battle_active", runner.battle_name + " · " + runner.battle_tier, "wait",
        f"{hud.kills}/{hud.total}", "生命 " + hud.hp if hud.hp else "", f"剩余 {hud.seconds} 秒",
    ))
    return True


def fight(runner, settings):
    from .combat_nav import RewardSearch

    start = runner.clock()
    runner.battle_total = 0
    runner.reward_search = RewardSearch()
    runner.weekly_arena = False
    runner.weekly_offer_id = None
    progress = FightProgress(
        start,
        weekly=s.GROUP_BY_NAME.get(runner.battle_name) == "cases",
        pc=getattr(runner.device, "is_pc", False) is True,
    )
    inputs = FightInputs(runner, settings, progress, Rotation(settings.mode), Party())
    _log_strategy(runner, settings, progress.pc)
    input_limit = max(300, settings.seconds * 2)
    profiling.combat_reset()
    epoch = observation_epoch()
    while runner.clock() - start < settings.seconds and sum(inputs.counts.values()) < input_limit:
        frame = _capture_battle_frame(runner, progress, inputs)
        if progress.pc and epoch != observation_epoch():
            # A window pause can outlast the HUD timeout. Never join a combo,
            # victory or reward-marker pair across it, even after a short move.
            progress.window_resumed(runner.clock(), layout_only=not window_interrupted_since(epoch))
            epoch = observation_epoch()
            inputs.interrupt()
            runner.reward_search.reset_pair()
            continue
        if frame is None:
            continue
        if frame.now - start >= settings.seconds:
            break
        hud = frame.hud
        previous_finish, progress.finish_total = progress.finish_total, None
        if hud and hud.kills == hud.total and previous_finish != hud.total:
            progress.finish_total = hud.total
            if progress.kills >= 0 and not progress.weekly:
                # A living HUD after this candidate needs a new pair.
                progress.rollback = True
            progress.interrupt()
            inputs.interrupt()
            runner.reward_search.reset_pair()
            inputs.next_frame = frame.now + 0.09
            continue
        if hud:
            if progress.searching:
                runner.reward_search.reset_pair()
                progress.searching = False
            runner.battle_total = hud.total
        if hud and hud.kills == hud.total:
            runner.report(State(
                "battle_finished", runner.battle_name + " · 已击败全部敌人", "wait",
                f"{hud.total}/{hud.total}",
            ))
            profiling.combat_flush(backend=getattr(runner.vision, "backend", ""))
            return inputs.counts
        _check_battle_timeout(runner, progress, frame, settings.mode)
        if not hud or frame.now - frame.tick > 0.8:
            inputs.interrupt()
            if _recheck_missing_hud(runner, progress, frame, start + settings.seconds):
                profiling.combat_flush(backend=getattr(runner.vision, "backend", ""))
                return inputs.counts
            continue
        if _confirm_battle_hud(runner, progress, inputs, frame) and inputs.ready(hud, frame.now):
            inputs.act(frame, _battle_controls(frame, settings.mode, progress.pc))
    profiling.combat_flush(backend=getattr(runner.vision, "backend", ""))
    if runner.clock() - start >= settings.seconds:
        raise Manual(f"已到本局操作上限（每局时限 {settings.seconds} 秒），停止战斗输入")
    raise Manual("已到本局操作上限，停止战斗输入")


def once(runner, settings, root):
    from .combat_nav import locate

    runner.refill_result_pending = False
    if getattr(runner.vision, "pc", False) is True:
        orb_stage = getattr(runner, "expected_name", None) in pc_weekly.ORB_STAGES
        if not runner.serial or (not orb_stage and "battle_prize" not in runner.vision.templates):
            raise Manual("请先在 PC 识别调试中校准历练奖励标记")
    elif not runner.serial or not all(
        k in runner.vision.templates for k in (*BUTTONS, "battle_prize")
    ):
        raise Manual("请先校准场内退出、普攻和奖励标记")
    with exclusive(root):
        book = Ledger.for_run(runner, root)
        # Recheck the saved plan and rounds settled in this request under the lock.
        daily_stage = getattr(runner, "daily_stage", None)
        if daily_stage is not None:
            from . import daily

            daily.authorize(runner, settings, book)
            queue = None
            runner.battle_name = daily_stage
        elif getattr(runner, "single_stage", None) is not None:
            from . import daily

            daily.authorize_single(runner, settings, book)
            queue = None
            runner.battle_name = runner.single_stage
        else:
            queue = farming.read_plan(book, runner.farm_revision)
            runner.battle_name = next(iter(queue)) if queue else s.DRILL
        if getattr(runner, "expected_name", runner.battle_name) != runner.battle_name:
            raise Manual("计划进度已变化，未改打其他副本")
        if queue:
            target = queue[runner.battle_name]
            if target.apply(settings) != settings:
                raise Manual("副本难度或策略已变化，请重新确认")
            runner.log(f"刷本计划 · {runner.battle_name}还可完成 {target.remaining} 局")
        weekly = energy_cost(runner.battle_name) == 60
        runner.weekly_left = None
        if weekly:
            if not getattr(runner, "allow_weekly", False):
                raise Manual("本次未确认使用周奖励次数，未进入重案回顾")
            if runner.battle_budget < 60:
                raise energy.Insufficient("重案回顾需要 60 精力，剩余预算不足")
            settings = replace(settings, reward="double")  # 周本补充门槛也是 60 点
        locate(runner, settings.tier, settings=settings)
        fresh, have = stage(runner)
        remaining = getattr(runner, "battle_budget", energy.budget(settings))
        if energy.may_restore(runner, settings, energy.balance(have), remaining):
            runner.refill_stage_frame = None
            have = energy.restore(runner, book, have, settings)
            runner.battle_pending = False
            first, runner.refill_stage_frame = runner.refill_stage_frame, None
            fresh, have = stage(runner, expected=have, first=first)
        selected = energy.choose(settings, energy.balance(have), remaining, weekly)
        if selected is None:
            raise energy.Insufficient(
                f"精力 {have} · 预留 {settings.reserve} · {energy.budget_label(settings, remaining)}，不足一局，未进入"
            )
        cost = rewards.COST[selected]
        runner.same_next = bool(
            getattr(runner, "same_next", False)
            and energy.choose(
                settings, energy.balance(have) - cost, remaining - cost, weekly
            )
        )
        settings = replace(settings, reward=selected)
        if weekly:
            # A refill may have been authorized at the gate. It is never
            # authorized on the weekly payout dialog.
            settings = replace(settings, refill=False, refill_limit=1)
        runner.round_cost = cost
        task = s.battle_task(runner.battle_tier, runner.battle_name)
        runner.log(
            f"{task['name']} · 精力 {have} · 本局{rewards.LABEL[selected]} {cost} 点"
        )
        row = book.preview(
            "battle",
            task,
            {
                "item": task["name"],
                "have": have,
                "cost": cost,
                **({"weekly": runner.weekly_left} if weekly else {}),
            },
            f"{task['name']} · 精力 {have} · 预计领奖消耗 {cost} · 限一次",
            asdict(settings),
            replay=True,
        )
        runner.wait(0)
        if daily_stage is not None:
            daily.same_day(runner)
        row = book.boundary(row, runner, fresh, "单次进入历练，禁止重复提交")
        runner.report(
            State("battle_start", "等待历练倒计时", "wait", amount="精力 " + have)
        )
        return finish_round(runner, book, row, settings)


def finish_round(runner, book, row, settings):
    from .combat_nav import follow

    task = row["task"]
    selected = settings.reward
    if (
        row["state"] != "pending"
        or row.get("claim")
        or book.latest("battle") != row
        or task != s.battle_task(runner.battle_tier, runner.battle_name)
        or row["before"]["cost"] != rewards.COST[selected]
    ):
        raise Manual("进场记录不匹配，未操作")
    try:
        counts = fight(runner, settings)
    except Defeated:
        book.save(row, "failed", "战斗失败，未领奖", defeated=True)
        exit_defeat(runner)
        runner.battle_pending = False
        raise Defeated(f"{task['name']} · 战斗失败，未领奖") from None
    progress = f"{runner.battle_total}/{runner.battle_total}"
    note = (
        task["name"]
        + " · 击败 "
        + progress
        + " · "
        + " · ".join(f"{k} {n}" for k, n in counts.items() if n)
    )
    row = book.save(
        row, "verified", note + " · 正在定位奖励", progress=progress, inputs=counts,
        entered_at=row["at"],
    )
    if selected != "weekly" and getattr(runner, "reward_search", None) is not None:
        runner.reward_search.verified_win = True
    if selected != "weekly" or (
        getattr(runner, "weekly_arena", False) and not getattr(runner.device, "is_pc", False)
    ):
        follow(runner)
    elif getattr(runner, "weekly_arena", False) and pc_weekly.approach(runner):
        runner.weekly_offer_id = row["id"]
    pending = rewards.submit(runner, book, row, settings)
    receipt = rewards.finish(runner, book, pending)
    cost = pending["before"]["cost"]
    message = f"{note} · 已领{rewards.LABEL[selected]} · 消耗 {cost} 精力"
    if getattr(runner.device, "is_pc", False) is True:
        # On PC, verify the debit before the next round can pick another target.
        after = return_to_balance(runner, book, receipt, same_stage=runner.same_next)
        runner.battle_pending = False
        return message + f" · 余额 {after}", after
    # The result screen, not another trip to the stage menu, ends this run.
    # The remaining amount only estimates whether another run is possible.
    # once() always checks the live balance and reserve before entering.
    estimate = max(0, energy.balance(pending["before"]["have"]) - cost)
    book.save(receipt, "complete", message, settlement="result")
    runner.battle_pending = False
    return message, f"{estimate}/240"


def validate(settings, intent):
    from .practice import Practice

    if not isinstance(settings, Practice) or settings.mode not in SAVED_MODES:
        raise ValueError("自动战斗需要实战策略")
    Practice.parse(asdict(settings))
    if energy.budget(settings) < energy.minimum(settings):
        raise ValueError("请核对预留和消耗上限，无法领取一局奖励")
    if intent != settings.fight_intent:
        raise ValueError("本次战斗的奖励档位尚未确认")


def next_round_stop(runner, settings, route, number, after, start):
    """Check the next stage before touching the current difficulty screen."""
    current = energy.balance(after)
    if route and energy_cost(route[number]) == 60:
        # The weekly gate and its refill check both require 60.
        settings = replace(settings, reward="double")
    remaining = runner.battle_budget
    if remaining < energy.minimum(settings):
        return f"已完成 {number} 局 · 消耗 {start - remaining} 精力，已达预算上限"
    if not energy.choose(settings, current, remaining) and not energy.may_restore(
        runner, settings, current, remaining
    ):
        return f"已完成 {number} 局 · 预计剩余精力 {after}，已达到预留限制"


def run_battles(runner, settings, root=USER):
    single = getattr(runner, "single_stage", None)
    try:
        book = Ledger.for_run(runner, root)
        if single is not None:
            farming.stage_allowance(book, runner.farm_revision, single)
            targets = None
        else:
            targets = farming.read_plan(book, runner.farm_revision)
    except farming.LimitReached as exc:
        return "quota", str(exc)
    queue = {name: goal.remaining for name, goal in (targets or {}).items()}
    route = [single] if single is not None else farming.sequence(queue, settings.rounds)
    approved = getattr(runner, "farm_targets", None)
    if (
        route
        and hasattr(runner, "farm_targets")
        and approved is None
        and not getattr(runner, "accept_saved_plan", False)
        and any(name != s.DRILL for name in route)
    ):
        raise Manual("请重新打开新版助手并确认刷本顺序")
    if approved is not None and approved != route:
        raise Manual("刷本计划或进度已变更，请重新确认")
    if route:
        settings = replace(settings, rounds=len(route))
    unit = energy.minimum(settings)
    start = energy.budget(settings, sum(energy_cost(name) == 60 for name in route))
    runner.battle_budget = start
    limit = min(settings.rounds, start // unit)
    last = ""
    for number in range(1, limit + 1):
        runner.wait(0)
        runner.round_number = number
        runner.expected_name = route[number - 1] if route else s.DRILL
        runner.repeat_stage = number > 1 and runner.expected_name == runner.battle_name
        runner.same_next = number < limit and (
            not route or route[number] == runner.expected_name
        )
        current_settings = (
            targets[runner.expected_name].apply(settings) if targets else settings
        )
        runner.round_cost = 0
        runner.emit(
            "task",
            task="battle",
            status="running",
            message=(
                f"{runner.expected_name} · {s.TIERS[current_settings.tier]}"
                f" · {energy.budget_label(current_settings, runner.battle_budget)}"
            ),
        )
        try:
            last, after = once(runner, current_settings, root)
        except Defeated as exc:
            return "failed", f"{exc} · 已停止后续战斗"
        except farming.LimitReached as exc:
            return (
                "done" if number > 1 else "quota"
            ), f"已完成 {number - 1} 局 · {exc}"
        except energy.Insufficient as exc:
            return (
                "done" if number > 1 else "limited"
            ), f"已完成 {number - 1} 局 · {exc}"
        price = runner.round_cost
        if price not in (30, 60) or price > runner.battle_budget:
            raise Manual("未核实本局标价，停止下一局")
        runner.battle_budget -= price
        runner.log(last)
        if number == limit:
            break
        if stop := next_round_stop(runner, settings, route, number, after, start):
            return "done", stop
        if (
            route
            and route[number] != runner.battle_name
            and getattr(runner, "last_state", None)
            and runner.last_state.key == "battle_stage"
        ):
            from .combat_nav import close_difficulty

            close_difficulty(runner)
    return (
        "done",
        f"已完成 {limit} 局 · 合计 {start - runner.battle_budget} 精力 · {last}",
    )


def operate(runner, settings, intent, root=USER):
    if settings.mode not in SAVED_MODES:
        raise Manual("请先选择实战策略")
    if intent in ("locate", "refill"):
        from .combat_nav import locate, refill

        if intent == "locate":
            return "done", locate(runner, location_tier(runner, settings, root))
        return "done", refill(runner)
    raise Manual("仅支持定位或补充预览")
