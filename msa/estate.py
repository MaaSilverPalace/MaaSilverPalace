"""Inspect the city estate. Its milestone is an unrelated purchase target."""

from datetime import datetime
from itertools import pairwise

from . import screens
from .flow import Manual
from .ledger import Ledger, exclusive
from .screens import ESTATE, income
from .states import State
from .ui_stability import near, stable_pair
from .vision import USER

COOLDOWN_SECONDS = 300
# Per observation, in the same order as the two production counters. A change
# within this range is not proof that a collection went through.
MAX_BOND_STEP = 100
MAX_COIN_STEP = 8


def _wallet_continuous(first, second):
    # The upper wallet can tick in either direction while the board is open.
    return (abs(second.bonds - first.bonds) <= MAX_BOND_STEP
            and abs(second.coins - first.coins) <= MAX_COIN_STEP)


def _production_continuous(first, second):
    # Uncollected income may increase. A reset could be another collection.
    return all(
        0 <= b - a <= limit
        for a, b, limit in zip(first, second, (MAX_BOND_STEP, MAX_COIN_STEP), strict=True)
    )


def _same_production(first, second):
    return bool(
        first.ready and second.ready and first.production and second.production
        and near(first.ready, second.ready, 8)
        and _wallet_continuous(first, second)
        and _production_continuous(first.production, second.production)
    )


def leave(runner, screen):
    pc = getattr(runner.device, "is_pc", False) is True
    close_center = (1185, 42)
    require_icon = "close" in (getattr(runner.vision, "templates", None) or {})

    def exit_action(index):
        nonlocal require_icon
        view = runner.observe() if index else screen
        if view.pc != pc or view.size != screens.BASE or screens.overlay(view, estate=True):
            raise Manual("地产页面已变化，未关闭")
        if view.scene in {"unknown", "black", "world_loading"}:
            return None
        if view.scene != "estate":
            raise Manual("已离开地产，未点击关闭")
        if not income(view):
            return None
        if pc:
            return "esc", ()
        # Without a close template the three board anchors and wallet identify
        # the fixed Android layout. Never replace a missing detection with it.
        hits = view.find("close")
        require_icon = require_icon or bool(hits)
        if not require_icon:
            return "panel", close_center
        if len(hits) == 1 and hits[0].score >= .84 and near(hits[0].point, close_center, 12):
            return "close", hits[0].point

    pair = stable_pair(runner.wait, exit_action, lambda a, b: a[0] == b[0] and near(a[1], b[1], 8))
    if not pair:
        raise Manual("未连续确认地产页面和退出入口，未关闭")
    runner.wait(0)
    action, point = pair[1]
    if action == "esc":
        runner.device.back()
    else:
        runner.device.tap(*point)
    runner.report(State("estate_leaving", "正在离开城市地产", "wait"))
    runner.wait(1)
    runner.until(
        {"home"},
        max(36, runner.timing.page_seconds),
        "等待离开城市地产超时",
        transition="离开地产",
        arrival="menu",
    )


def _missed(row, samples):
    # A tap can miss while the page settles. Retry only while
    # a successful collection would still be inside its five-minute cooldown.
    age = (datetime.now() - datetime.fromisoformat(row["at"])).total_seconds()
    return (
        row.get("attempt", 1) == 1
        and 8 <= age < 240
        and len(samples) == 6
        and all(
            info and info.ready and info.balances() == row["before"] and info.production
            for info in samples
        )
        and all(_same_production(a, b) for a, b in pairwise(samples))
        and samples[-1].production[0] > samples[0].production[0]
    )


def _archive_stale(book, row, first, second):
    # Harvests can recur within a game day. A fresh board after cooldown
    # can authorize a new collection without proving the old deposit.
    submitted = datetime.fromisoformat(row["at"])
    if (
        (datetime.now() - submitted).total_seconds() < COOLDOWN_SECONDS
        or row.get("state") != "pending"
        or row.get("task") != ESTATE
        or not row.get("id")
        or not first
        or not second
        or not _same_production(first, second)
        or book.latest("estate") != row
    ):
        return None
    note = "上次地产收取结果未核实，已过冷却且有新收益，不补记到账"
    book.save(row, "expired", note)
    return note


def reconcile(runner, book, row, *, collect=False):
    # A stable cooldown is enough to finish collection. Only report amounts
    # actually seen on the screen, never amounts from production estimates.
    before = row["before"]
    submitted = datetime.fromisoformat(row["at"])
    samples = []

    def read_receipt(_):
        view = runner.observe()
        result = None if view.dark or view.transition else income(view)
        samples.append(result)
        return result

    def credited(first, result):
        delta = (result.bonds - before["bonds"], result.coins - before["coins"])
        # Even a stable positive difference can be a single ordinary wallet tick.
        if (first.balances() == result.balances() and min(delta) >= 0
                and (delta[0] > MAX_BOND_STEP or delta[1] > MAX_COIN_STEP)):
            return delta

    def receipt(first, result):
        if (datetime.now() - submitted).total_seconds() >= COOLDOWN_SECONDS:
            # A later cooldown cannot verify the previous harvest.
            return not collect and _same_production(first, result)
        return bool(first.wait and result.wait and (collect or credited(first, result)))

    runner.wait(.55)
    pair = stable_pair(runner.wait, read_receipt, receipt, interval=.55)
    if pair:
        first, result = pair
        if result.ready:
            note = _archive_stale(book, row, first, result)
            if not note:
                raise Manual("地产记录已变化，未核实上次收取")
            return note
        if delta := credited(first, result):
            message = f"已收取地产收益 · 证券 +{delta[0]:,} · 古董币 +{delta[1]:,}"
            book.save(
                row, "complete", message, after=result.balances(), cooldown=result.wait
            )
            return message
        message = "已收取地产收益 · 已进入冷却，到账金额未核实"
        book.save(row, "complete", message, cooldown=result.wait)
        return message
    if collect and _missed(row, samples) and book.latest("estate") == row:
        point = (301, 119)
        if getattr(runner.device, "is_pc", False) is True:
            if not all(near(sample.ready, (156, 105), 6) for sample in samples):
                raise Manual("PC 收益区发生变化，未重试")
            point = samples[-1].ready
        runner.wait(0)
        runner.claim_started = True
        row = book.save(
            row, "pending", "余额未变且产出持续增加，重试收益区一次", attempt=2
        )
        runner.device.tap(*point)
        # Attempt 2 cannot pass _missed again, even if the wallet keeps ticking.
        return reconcile(runner, book, row, collect=True)
    raise Manual("未识别到稳定的收益冷却，已停止收取")


def assist(runner, scene):
    pc = scene.pc
    counter = (1225, 139) if pc else (1180, 162)
    expected = None
    saw_hint = False
    before = income(scene)

    def ready(index):
        nonlocal expected, saw_hint, before
        view = scene if not index else runner.observe()
        if view.pc != pc or view.size != scene.size or view.guard:
            raise Manual("地产页面已变化，未检查协助")
        if view.transition or view.dark:
            return None
        if not screens.estate_header(view):
            if view.scene != "unknown" or screens.overlay(view, estate=True):
                raise Manual("地产页面已变化，未检查协助")
            return None
        reminder = screens.assistance(view)
        info = income(view)
        if not info:
            return None
        if before and not _wallet_continuous(before, info):
            raise Manual("地产余额读数跳变，未点击协助")
        before = info
        if not pc:
            # A missing hint must settle just like a visible one. Once seen,
            # a gap invalidates that sample and cannot stand for "no task".
            saw_hint = saw_hint or bool(reminder)
            return (view, reminder) if reminder or not saw_hint else None
        badge = screens.at(view, r"\d(?:/\d)?", *counter, 16, 10, .8)
        if badge and "/" in badge.text:
            if reminder or expected:
                raise Manual("地产协助状态冲突，未点击")
            return view, None
        saw_hint = saw_hint or bool(reminder or badge)
        if badge:
            if badge.text not in ("1", "2", "3") or badge.score < .94:
                return None
            if expected and expected != badge.text:
                raise Manual("地产协助次数已变化，未点击")
            expected = badge.text
        if not saw_hint:
            return view, None
        return (view, badge) if reminder and badge else None

    def report(view):
        if view.pc != pc or view.guard:
            raise Manual("协助报告页面已变化，未点击")
        if view.transition or view.dark:
            return None
        if screens.estate_header(view):
            # The old board can remain visible during the opening animation.
            return None
        if screens.assistance_blocked(view):
            raise Manual("协助报告出现弹窗或消耗提示，未点击")
        return screens.assistance_button(view)

    def same_entry(a, b):
        if a[1] is None or b[1] is None:
            return a[1] is b[1] is None
        # The Android hint can wrap its final glyph onto a second line.
        return near(a[1].point, b[1].point, 8 if pc else 18)

    pair = stable_pair(runner.wait, ready, same_entry, interval=.3)
    if not pair:
        raise Manual("未稳定确认地产协助提示和次数，未点击")
    scene, badge = pair[1]
    if not badge:
        runner.log("地产 · 已检查协助，未显示可领取提示")
        return scene
    runner.wait(0)
    runner.claim_started = True
    # The numeric badge sits 30 normalized pixels below the PC medallion.
    runner.device.tap(*((badge.point[0], badge.point[1] - 30) if pc else (1179, 130)))
    runner.log("地产 · 已点击协助完成，等待核对协助报告")
    runner.wait(2)
    buttons = stable_pair(
        runner.wait, lambda _: report(runner.observe()),
        lambda a, b: near(a.point, b.point, 4), interval=.3,
    )
    if not buttons:
        raise Manual("未核实协助报告和一键协助按钮")
    runner.wait(0)
    runner.device.tap(*buttons[1].point)
    runner.wait(3)
    scene = runner.until({"estate"},15,"未确认协助开始",check=lambda v: v.pc == pc and income(v) and
                         screens.at(v,r"([1-9])/\1",*counter,18,12,.8) and not screens.assistance(v))
    runner.claim_started = False
    runner.log("地产 · 已领取协助报告并确认一键协助开始")
    return scene


def run(runner, root=USER):
    scene = runner.until(
        {"home", "estate"}, runner.timing.page_seconds, "请回到游戏菜单或城市地产"
    )
    if scene.scene == "home":
        if not scene.in_menu:
            runner.press(scene, "menu", "菜单")
        elif not scene.single("estate"):
            runner.log("菜单已打开，等待识别地产入口")
        if not scene.single("estate"):
            scene = runner.until(
                {"home"},
                runner.timing.page_seconds,
                "未识别地产入口",
                check=lambda v: v.in_menu and v.single("estate"),
                transition="菜单",
                arrival="menu",
            )
        runner.press(scene, "estate", "地产")
        runner.report(State("estate_loading", "正在进入城市地产", "wait"))
        runner.wait(1.0)
        scene = runner.until(
            {"estate"},
            max(40, runner.timing.page_seconds),
            "未确认城市地产",
            transition="进入地产",
            arrival="estate",
        )
    return process_board(runner, scene, root)


def inspect_board(runner, scene):
    """A single glimpse of the heading cannot decide available vs cooldown."""
    def observe(index):
        view = runner.observe() if index else scene
        if view.pc != scene.pc or view.size != scene.size or screens.overlay(view, estate=True):
            raise Manual("地产页面已变化，未继续检查")
        if view.dark or view.transition or view.scene == "unknown":
            return None
        if view.scene != "estate":
            raise Manual("已离开地产，未继续检查")
        return income(view)

    def same(a, b):
        if not _wallet_continuous(a, b):
            raise Manual("地产余额读数跳变，未继续检查")
        return bool((a.wait and b.wait) or (a.ready and b.ready and near(a.ready, b.ready, 8)))

    pair = stable_pair(runner.wait, observe, same)
    if not pair:
        raise Manual("未连续确认地产余额或领取状态")
    info = pair[1]
    if info.ready:
        return "available", info.summary + " · 可领取，仅检查"
    return "empty", info.summary + " · " + info.wait + " 后可收取"


def process_board(runner, scene, root):
    if not runner.options.claim_estate:
        return inspect_board(runner, scene)
    if runner.serial:
        scene = assist(runner, scene)
    info = income(scene)
    if not info:
        raise Manual("未确认地产余额或领取状态")
    if not runner.serial:
        raise Manual("未确认设备，未收取收益")
    with exclusive(root):
        book = Ledger(runner.serial, runner.emit, root)
        last = book.latest("estate")
        stale = None
        if last and last["state"] == "pending":
            try:
                age = (datetime.now() - datetime.fromisoformat(last["at"])).total_seconds()
            except (KeyError, ValueError, TypeError) as exc:
                raise Manual("上次地产收取时间无效，未收取收益") from exc
            if age < 0:
                raise Manual("上次地产收取时间异常，未收取收益")
            if age < COOLDOWN_SECONDS:
                return "done", reconcile(runner, book, last, collect=True)
            if not info.ready:
                raise Manual("当前冷却无法核实上次收取，请在「待核对」中核实地产记录")
            stale = last
        if info.wait:
            return "empty", "收益冷却中 · " + info.wait + " 后可领取"

        last_read = info

        def read_income(index):
            nonlocal last_read
            view = runner.observe() if index else scene
            if view.pc != scene.pc or view.size != scene.size or screens.overlay(view, estate=True):
                raise Manual("地产页面已变化，未收取收益")
            if view.dark or view.transition:
                return None
            if view.scene not in ("estate", "unknown"):
                raise Manual("已离开地产，未收取收益")
            current = income(view)
            if not current:
                return None
            if not current.ready:
                raise Manual("地产已进入冷却，未收取收益")
            if stale and not current.production:
                return None
            if not _wallet_continuous(last_read, current):
                raise Manual("地产余额读数跳变，未收取收益")
            if (last_read.production and current.production
                    and not _production_continuous(last_read.production, current.production)):
                raise Manual("地产可收取产出发生异常变化，未收取收益")
            last_read = current
            return current

        pair = stable_pair(runner.wait, read_income, lambda a, b: near(a.ready, b.ready, 8))
        if not pair:
            if stale:
                raise Manual("上次收取已过收益冷却，未连续确认新产出，请在「待核对」中核实地产记录")
            raise Manual("未连续确认地产余额和领取入口，未收取收益")
        previous, again = pair
        if stale:
            note = _archive_stale(book, stale, previous, again)
            if not note:
                raise Manual("上次地产记录或本轮产出已变化，未收取收益")
            runner.log("地产 · " + note)
        if again.balances() != info.balances():
            runner.log("地产 · 余额小幅变动，使用本次收取前的最新读数")
        row = book.preview(
            "estate", ESTATE, again.balances(), again.summary, {}, replay=True
        )
        runner.wait(0)
        runner.claim_started = True
        # The gold label can sit just above the actual hit area. Prefer the
        # centre of the income panel only if both frames identify its fields.
        point = (301, 119) if not scene.pc and previous.production and again.production else again.ready
        row = book.boundary(row, runner, point, "正在收取地产收益")
        return "done", reconcile(runner, book, row, collect=True)
