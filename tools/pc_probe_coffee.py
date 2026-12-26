"""Run one PC peak round and stop before any reward choice."""

import re
from typing import NamedTuple

import numpy as np

from msa import coffee, jobs, mission, orders as recipes, pc_coffee, pc_orders, screens
from msa.flow import Manual
from msa.ui_stability import near, stable_pair


class Step(NamedTuple):
    action: str
    point: tuple[int, int]
    values: tuple = ()


def _door(image):
    # Locate the gold door inside the 1280x720 bean page, not the window frame.
    r, g, b = np.asarray(image.crop((27, 17, 68, 61)), dtype=int).transpose(2, 0, 1)
    ys, xs = np.where((r > 165) & (g > 140) & (r - b > 17) & (r >= g - 4))
    if len(xs) >= 100 and np.ptp(xs) >= 14 and np.ptp(ys) >= 22:
        return int(np.median(xs)) + 27, int(np.median(ys)) + 17


def exit_page(view):
    """Read a single frame without sending input. The PC peak dialog says 日常营业."""
    if not view.pc or view.dark or view.transition or view.guard:
        return None
    at = screens.at
    if view.scene == "coffee_result" and pc_coffee.result_layout(view) == "peak":
        selected, available = mission.peak_portions(view)
        balance = view.single("schedule")
        price = view.single("coffee_cost")
        return Step("reward", (0, 0), (
            selected, available, balance.text if balance else "?", price.text if price else "?",
        ))
    if any(re.search("消费|消耗|支付|充值|购买|领取|补充|兑换|扣除", h.text)
           for h in view.hits if h.score >= .7 and not h.icon):
        raise Manual("出现额外消耗或奖励选项，未操作")
    if pc_coffee.scene(view) in ("coffee_failed", "coffee_score"):
        score = at(view, r"\d{1,5}", 640, 360, 24, 14, .92)
        count = at(view, r"\d{1,3}", 482, 463, 22, 14, .92)
        if score and count:
            return Step("score", at(view, "点击空白处继续", 640, 668, 20, 6, .94).point,
                        (int(score.text), int(count.text)))
        return None
    if leave := pc_coffee.failure_exit(view):
        return Step("failure", leave.point)
    if at(view, "结束经营", 640, 277, 40, 16, .85):
        body = at(view, "是否结束当前的(?:日常|峰值)营业关卡[?？]", 640, 351, 58, 22, .85)
        cancel = at(view, "取消", 525, 427, 30, 15)
        ok = at(view, "确认", 754, 427, 30, 15)
        if body and cancel and ok:
            return Step("confirm", ok.point, (body.text.rstrip("?？"),))
        return None
    if (at(view, "暂停中", 118, 58, 40, 18, .8)
            and at(view, "继续制作", 127, 598, 32, 15, .85)):
        leave = at(view, "退出经营", 127, 657, 32, 16, .9)
        if leave and not any(h.text in ("取消", "确认") for h in view.hits):
            return Step("leave", leave.point)
    return None


def exit_peak(runner, *, revenue: int, orders: int, resume: bool = False):
    """Follow only forward transitions, including when resuming a paused round."""
    expected = {"leave", "confirm", "score", "failure", "reward"} if resume else {"pause"}

    def observe(_):
        image = runner.device.screenshot()
        view = runner.vision.read(image)
        if view.dark or view.transition or not view.pc:
            return None
        if expected == {"pause"} and view.scene == "coffee_beans":
            if view.guard or screens.overlay(view):
                return None
            total = recipes.revenue(image, runner.vision, max(0, revenue - 500))
            if total is not None and total != revenue:
                raise Manual("暂停前营收变化，未退出")
            if total == revenue and (point := _door(image)):
                return Step("pause", point, (total,))
            return None
        item = exit_page(view)
        if not item or item.action not in expected:
            return None
        if item.action == "score" and item.values != (revenue, orders):
            raise Manual(f"结算评分或单数不符 {item.values}，未继续")
        if item.action == "reward" and item.values[1] != min(50, revenue // 500):
            raise Manual("可领份数与得分不符，已保留结算页")
        return item

    def matches(a, b):
        if a.action != b.action:
            return False
        if a.values != b.values:
            raise Manual("结算对象或资源变化，未继续")
        return near(a.point, b.point, 7)

    following = {
        "pause": {"leave"}, "leave": {"confirm"},
        "confirm": {"score", "failure", "reward"}, "score": {"failure", "reward"},
    }
    while True:
        pair = stable_pair(runner.wait, observe, matches, attempts=16, interval=.14)
        if not pair:
            raise Manual(f"未连续确认 {sorted(expected)}，未重复点击")
        step = pair[1]
        if step.action == "reward":
            selected, available, balance, price = step.values
            runner.log(f"停在领奖页 · {selected}/{available} 份 · 行程 {balance} · 标价 {price} · 未领取")
            return step
        runner.wait(0)
        runner.log(f"{step.action} {step.values} → {step.point}")
        runner.device.tap(*step.point)
        if step.action == "failure":
            return step
        expected = following[step.action]


class _Reached(Exception):
    pass


def play_peak(runner, *, points=None, orders=None):
    """One start only. Stop inside the submission callback, before the next order."""
    if (points is None) == (orders is None) or not 1 <= (points or orders or 0) <= (
        25000 if points is not None else 200
    ):
        raise ValueError("请指定 1–25000 PT 或 1–200 单")
    runner.task = "activity"
    before, start = jobs.stable(runner, lambda v: coffee.info(v, "peak", False))
    runner.log(f"峰值营业 · 行程 {before['have']}/300 · 每份 {before['cost']}")
    runner.wait(0)
    runner.device.tap(*start)
    first = runner.until({"coffee_beans"}, 45, "未到配单页，不重开")

    def submitted(n, recipe, revenue):
        runner.log(f"第 {n} 单 · {recipe} · 营收 {revenue} PT")
        if revenue is None:
            raise Manual("未读到营收，停止配单")
        if n == orders or (points is not None and revenue >= points):
            raise _Reached(n, revenue)

    try:
        pc_orders.serve(runner, submitted, 0, heat=True, seconds=coffee.round_seconds(first))
    except _Reached as reached:
        count, revenue = reached.args
    else:
        raise Manual("未达到指定条件，未重新挑战")
    return exit_peak(runner, revenue=revenue, orders=count)
