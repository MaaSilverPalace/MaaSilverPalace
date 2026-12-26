"""Inspect the city estate. Its milestone is an unrelated purchase target."""

from datetime import datetime
from itertools import pairwise

from . import game_day, screens
from .flow import Manual
from .ledger import Ledger, exclusive
from .screens import ESTATE, income
from .states import State
from .vision import USER


def checked(runner):
    return income(runner.observe())


def leave(runner, screen):
    if not screens.estate_header(screen):
        raise Manual("请关闭地产详情后回到菜单")
    previous = income(screen)
    for _ in range(5):
        runner.wait(0.25)
        fresh = runner.observe()
        if (fresh.pc != screen.pc or fresh.size != screen.size
                or not screens.estate_header(fresh)):
            raise Manual("地产页面已变化，未关闭")
        current = income(fresh)
        if previous and current:
            break
        previous = current
    else:
        raise Manual("地产页面已变化，未关闭")
    if screen.pc:
        runner.device.back()
    else:
        runner.device.tap(1185, 42)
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
        and all(
            0 <= b - a <= limit
            for first, second in pairwise(samples)
            for a, b, limit in zip(first.production, second.production, (100, 8))
        )
        and samples[-1].production[0] > samples[0].production[0]
    )


def _archive_stale(book, row, first, second, *, review):
    # A later harvest cannot prove an earlier deposit. Preserve it as unknown.
    # In an unattended run only a different game day may start a new harvest.
    submitted = datetime.fromisoformat(row["at"])
    if (
        (datetime.now() - submitted).total_seconds() < 300
        or (not review and game_day.start(submitted) >= game_day.start())
        or not first
        or not second
        or not first.ready
        or not second.ready
        or not first.production
        or not second.production
        or first.balances() != second.balances()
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
    previous = None
    samples = []
    for _ in range(6):
        runner.wait(0.55)
        result = checked(runner)
        samples.append(result)
        if not collect and len(samples) >= 2:
            note = _archive_stale(book, row, samples[-2], result, review=True)
            if note:
                return note
        if not result or result.ready:
            previous = None
            continue
        delta = (result.bonds - before["bonds"], result.coins - before["coins"])
        if collect and result.wait and previous is not None and (
            delta != previous or min(delta) < 0 or max(delta) == 0
        ):
            message = "已收取地产收益 · 已进入冷却"
            book.save(row, "complete", message, cooldown=result.wait)
            return message
        if min(delta) >= 0 and max(delta) > 0 and delta == previous:
            message = f"已收取地产收益 · 证券 +{delta[0]:,} · 古董币 +{delta[1]:,}"
            book.save(
                row, "complete", message, after=result.balances(), cooldown=result.wait
            )
            return message
        previous = delta
    if collect and _missed(row, samples) and book.latest("estate") == row:
        point = (301, 119)
        if getattr(runner.device, "is_pc", False) is True:
            point = (156, 105)
            if not all(sample.ready == point for sample in samples):
                raise Manual("PC 收益区发生变化，未重试")
        runner.wait(0)
        runner.claim_started = True
        row = book.save(
            row, "pending", "余额未变且产出持续增加，重试收益区一次", attempt=2
        )
        runner.device.tap(*point)
        return reconcile(runner, book, row)
    raise Manual("未识别到稳定的收益冷却，已停止收取")


def assist(runner, scene):
    pc = scene.pc
    counter = (1225, 139) if pc else (1180, 162)

    def ready(view):
        return (view.pc == pc and not view.transition and screens.estate_header(view)
                and screens.assistance(view) and (not pc or (
                    income(view) and screens.at(view, r"[1-3]", *counter, 16, 10, .94))))

    def report(view):
        if (view.pc != pc or view.transition or screens.overlay(view)
                or any(any(t in h.text for t in ("购买", "消耗", "花费", "兑换", "充值", "不足"))
                       for h in view.hits if not h.icon and h.score >= .6)):
            return None
        if pc:
            title = screens.at(view, "协助报告", 640, 166, 28, 40, .93)
            close = screens.at(view, "关闭", 450, 655, 72, 22, .93)
            start = screens.at(view, "一键协助", 830, 655, 72, 22, .95)
            if (title and close and start and abs(close.point[1] - start.point[1]) <= 5
                    and abs(close.point[0] + start.point[0] - 1280) <= 12
                    and sum(h.text == "一键协助" for h in view.hits) == 1):
                return start
            return None
        return (screens.at(view,"协助报告",640,190,30,16)
                and screens.at(view,"关闭",428,664,30,15)
                and screens.at(view,"一键协助",854,664,30,15))

    if not ready(scene):
        return scene
    runner.wait(.3)
    other = runner.observe()
    if (not ready(other) or (pc and ready(scene).text != ready(other).text)):
        raise Manual("地产协助提示已变化")
    runner.wait(0)
    runner.claim_started = True
    runner.device.tap(*((1225, 109) if pc else (1179, 130)))
    runner.wait(2)
    for _ in range(6):
        initial = report(runner.observe())
        if initial:
            runner.wait(.3)
            button = report(runner.observe())
            if button and all(abs(x-y) <= 4 for x, y in zip(initial.point, button.point)):
                break
        runner.wait(.45)
    else:
        raise Manual("未核实协助报告和一键协助按钮")
    runner.wait(0)
    runner.device.tap(*button.point)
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
    if runner.options.claim_estate and runner.serial:
        scene = assist(runner, scene)
    info = income(scene)
    if not info:
        raise Manual("未确认地产余额或领取状态")
    if not runner.options.claim_estate:
        if info.ready:
            return "available", info.summary + " · 可领取，仅检查"
        return "empty", info.summary + " · " + info.wait + " 后可收取"
    if not runner.serial:
        raise Manual("未确认设备，未收取收益")
    with exclusive(root):
        book = Ledger(runner.serial, runner.emit, root)
        last = book.latest("estate")
        if (
            last
            and last["state"] == "pending"
            and (
                not info.ready
                or game_day.start(datetime.fromisoformat(last["at"]))
                >= game_day.start()
                or not _archive_stale(book, last, info, checked(runner), review=False)
            )
        ):
            return "done", reconcile(runner, book, last, collect=True)
        if info.wait:
            return "empty", "收益冷却中 · " + info.wait + " 后可领取"
        runner.wait(0.25)
        again = checked(runner)
        if (
            not again
            or not again.ready
            or again.balances() != info.balances()
            or max(abs(x - y) for x, y in zip(again.ready, info.ready)) > 6
        ):
            raise Manual("地产余额或入口发生变化，未收取收益")
        row = book.preview(
            "estate", ESTATE, info.balances(), info.summary, {}, replay=True
        )
        runner.wait(0)
        runner.claim_started = True
        # The gold label can sit just above the actual hit area. Prefer the
        # centre of the income panel only if both frames identify its fields.
        point = (301, 119) if not scene.pc and info.production and again.production else again.ready
        row = book.boundary(row, runner, point, "正在收取地产收益")
        return "done", reconcile(runner, book, row, collect=True)
