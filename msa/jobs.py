"""Single explicitly started Warrant activities. No scheduler or automatic retries."""

import re
from dataclasses import asdict

from . import gifting, mission, warrant
from .flow import Manual
from .ledger import Ledger, exclusive, needs_review
from .vision import USER
from .warrant import inside, unique


def field(view, box, pattern):
    return unique(
        m[1]
        for h in view.hits
        if h.score >= 0.80
        and inside(h, box[:2], *box[2:])
        and (m := re.fullmatch(pattern, h.text))
    )


def button(view, label, x, y, dx=42, dy=16):
    hits = [
        h
        for h in view.hits
        if h.text == label and h.score >= 0.92 and inside(h, (x, y), dx, dy)
    ]
    if len(hits) != 1:
        raise Manual("没有确认唯一的「" + label + "」")
    return hits[0].point


def ensure(view):
    if (
        view.size != (1280, 720)
        or view.dark
        or any(
            re.search(
                "购买|支付|领取|补充|兑换|不足|等级购买|解锁条件|快速移动|空闲行程消耗|精力消耗",
                h.text,
            )
            for h in view.hits
            if h.score > 0.7
        )
    ):
        raise Manual("存在消耗、领取或其他提示，已停止操作")


def parse_reserve(options):
    if not isinstance(options, dict) or options.keys() - {"reserve"}:
        raise ValueError("请检查保留数量")
    reserve = options.get("reserve", 0)
    if type(reserve) != int or not 0 <= reserve <= 9999:
        raise ValueError("保留数量无效")
    return reserve


def validate(before, options):
    reserve = parse_reserve(options)
    if before["have"] - before["cost"] < reserve:
        raise Manual("库存不足或低于预留数量，已停止")
    return reserve


def stable(runner, read, *, attempts=6, keep=False):
    # A loading overlay can leave both the old balance and button visible.
    previous = None
    for attempt in range(attempts):
        if attempt:
            runner.wait(0.3)
        view = runner.observe()
        if runner.last_state.mode != "ready":
            if not keep:
                previous = None
            continue
        # A reader may request a fresh pair when its field has not rendered yet.
        result = read(view)
        if result is None:
            if not keep:
                previous = None
            continue
        current, point = result
        if previous is not None:
            before, old_point = previous
            if before != current:
                raise Manual("目标或库存正在变化，已停止")
            if any(abs(x - y) > 4 for x, y in zip(old_point, point)):
                previous = current, point
                continue
            return current, point
        previous = current, point
    raise Manual("页面仍在加载，未连续确认目标和库存，已停止")


def review(runner, book, kind, task):
    """Resume only the remaining navigation and progress checks, never the debit."""
    row = book.latest(kind)
    if kind == "coffee" and row.get("replay"):
        from .coffee import finish_replay

        return finish_replay(runner, book, row)
    current = runner.observe()
    if row["state"] == "verified" and current.scene in (
        "gift_bag",
        "coffee_menu",
    ):
        if (kind, current.scene) not in {
            ("gift", "gift_bag"),
            ("coffee", "coffee_menu"),
        }:
            raise Manual("当前页面与执行记录不符，请返回侦探行令")

        def close(f):
            control = f.single("close")
            if (
                f.scene != current.scene
                or not control
                or not inside(control, (1185, 42), 12, 10)
            ):
                raise Manual("请手动关闭当前页面，再核对纪事")
            return f.scene, control.point

        _, pt = stable(runner, close)
        runner.device.tap(*pt)
        current = runner.until(
            {"home", "coffee_exit", *warrant.PAGES}, 30, "请回到主界面或行令页复核"
        )
    if (
        kind == "coffee"
        and row["state"] == "verified"
        and current.scene == "coffee_exit"
    ):

        def exit_shop(f):
            if f.scene != "coffee_exit":
                raise Manual("请手动退出工坊")
            ensure(f)
            return f.scene, button(f, "退出", 782, 443)

        _, pt = stable(runner, exit_shop)
        runner.device.tap(*pt)
        current = runner.until({"home"}, 60, "请等待主场景加载完成")
    if current.scene not in {"home", *warrant.PAGES}:
        raise Manual("请回到游戏主界面或侦探行令，再核对纪事")
    runner.task = "warrant"
    runner.log("只复查纪事进度，不会重复执行")
    tab = task["tab"]
    start, _ = warrant.open_warrant(runner, [tab])
    frame = warrant.open_tab(runner, start, tab)
    rows = warrant.scan_tab(runner, frame, tab)
    book.reconcile([asdict(m) for m in rows])
    state = book.latest(kind)["state"]
    if state == "expired":
        raise Manual("已超过原纪事核对期限，旧操作保留为未核实")
    if state != "complete":
        raise Manual("纪事尚未确认增加，保留原记录，不会重试消耗")


def run(runner, data, root=USER):
    from . import warrant_rewards
    from .coffee import REPLAY
    from .screens import ESTATE, REFILL, is_battle

    task = data.get("mission")
    is_warrant = isinstance(task, dict) and task.get("tab") == "warrant"
    if task in (ESTATE, REFILL, warrant_rewards.TASK) or is_battle(task) or is_warrant:
        archive = data.get("mode") == "archive"
        if (
            data.get("mode") not in ("check", "archive")
            or not runner.device.foreground()
        ):
            raise Manual("仅可在游戏前台核对这条记录")
        with exclusive(root):
            book = Ledger(data["serial"], runner.emit, root)
            row = book.latest(task["tab"])
            if (
                not row
                or not needs_review(row)
                or not row.get("id")
                or row.get("task") != task
                or (
                    (archive or data.get("token") or row["state"] == "complete")
                    and data.get("token") != row["id"]
                )
            ):
                raise Manual("没有需要复核的记录")
            if (archive or is_battle(task)) and (
                not runner.serial or runner.serial != book.serial
            ):
                raise Manual("未匹配原设备，未更新记录")
            if archive:
                if task == warrant_rewards.TASK:
                    warrant_rewards.archive(runner, book, row)
                elif is_battle(task):
                    from . import combat

                    combat.archive(book, row)
                else:
                    raise Manual("请先核对上次结果，未归档")
                return "done"
            if task == warrant_rewards.TASK or is_warrant:
                from . import warrant_claim

                previous = runner.task
                try:
                    runner.task = "warrant"
                    if is_warrant:
                        warrant_claim.review(runner, book, row)
                    else:
                        warrant_rewards.review(runner, book, row)
                finally:
                    runner.task = previous
                return "done"
            if task == ESTATE:
                from .estate import reconcile
            elif task == REFILL:
                from .energy import reconcile
            else:
                from . import combat

                combat.review(runner, book, row, data.get("token"))
                return "done"
            reconcile(runner, book, row)
            return "done"
    goal = "coffee_map" if task == REPLAY else mission.resolve(task)[1]
    kind = {
        "profile_gift": "gift",
        "coffee_map": "coffee",
    }.get(goal)
    mode = data.get("mode")
    if not kind or mode not in ("preview", "execute", "check"):
        raise ValueError("不支持的任务或操作")
    runner.task = "activity"
    book = Ledger(data["serial"], runner.emit, root)
    if not runner.device.foreground():
        raise Manual("请先将游戏置于前台")
    with exclusive(root):
        if mode == "check":
            row = book.latest(kind)
            if (
                not row
                or row["state"] not in ("pending", "verified")
                or row["task"] != task
                or (data.get("token") and data["token"] != row["id"])
            ):
                raise Manual("没有需要复核的记录")
            now = runner.observe()
            if (
                task == REPLAY
                and row["state"] == "pending"
                and now.scene
                in {"home", *warrant.PAGES, "city_events", "city_tasks", "coffee_map"}
            ):
                from . import coffee

                stage, _ = coffee.config(row["options"])
                if (
                    row["before"]["item"] != stage.name
                    or row["before"]["cost"] != stage.reward
                ):
                    raise Manual("记录中的工坊关卡或标价不一致")
                runner.log("仅前往日常营业核对历史和行程，不会开局")
                coffee.prepare(runner, stage)
                coffee.reconcile_menu(runner, book, row)
                return "done"
            if now.scene in {"home", *warrant.PAGES}:
                review(runner, book, kind, task)
                return "done"
            if row["state"] == "pending" and kind == "gift":
                gifting.verify(runner, book, row)
            elif kind == "coffee" and now.scene == "coffee_result":
                from . import coffee

                coffee.leave(runner, book, row)
            elif kind == "coffee" and now.scene in {"coffee_clear", "coffee_item"}:
                from .coffee import inspect_clear

                inspect_clear(runner, book, row)
            elif (
                kind == "coffee"
                and now.scene == "coffee_menu"
                and row.get("replay")
                and row["state"] == "pending"
            ):
                from .coffee import reconcile_menu

                reconcile_menu(runner, book, row)
                return "done"
            review(runner, book, kind, task)
            return "done"
        row = (
            book.authorize(kind, task, data.get("token")) if mode == "execute" else None
        )
        if mode == "preview":
            previous = book.latest(kind)
            if previous and previous["state"] in ("pending", "verified"):
                raise Manual("上次操作须先核对，不会重复执行")
            if kind == "coffee":
                from .coffee import config

                config(data.get("activityOptions", {}))
            if kind == "gift":
                gifting.config(data.get("activityOptions", {}))
            if kind != "gift" and task != REPLAY and runner.observe().scene in {"home", *warrant.PAGES}:
                mission.locate(runner, task)
                runner.task = "activity"
        options = row["options"] if row else data.get("activityOptions", {})
        if kind == "gift":
            if mode == "execute" and data.get("activityOptions", options) != options:
                raise Manual("收礼人或预留数量已变更，请重新预览")
            gifting.run(runner, book, task, mode, options, row)
        else:
            from . import coffee

            coffee.run(runner, book, task, mode, options, row)
        if mode == "execute":
            review(runner, book, kind, task)
        return "done"
