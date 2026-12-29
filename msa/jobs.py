"""Single explicitly started Warrant activities. No scheduler or automatic retries."""

import re
from dataclasses import asdict

from . import failure_trace, gifting, mission, warrant
from .flow import Manual
from .ledger import Ledger, exclusive
from .ui_stability import near, stable_pair
from .viewport import control_visible
from .vision import USER
from .warrant import inside, unique

GIFT_TASK = {"tab": "gift", "name": "赠礼", "progress": ""}


def field(view, box, pattern):
    return unique(
        m[1]
        for h in view.hits
        if h.score >= 0.80
        and inside(h, box[:2], *box[2:])
        and (m := re.fullmatch(pattern, h.text))
    )


class _MissingButton(Manual):
    """Only a missing label can be sampled again inside a stable read."""


def button(view, label, x, y, dx=42, dy=16, *, threshold=.92):
    hits = [
        h
        for h in view.hits
        if h.text == label and h.score >= threshold and inside(h, (x, y), dx, dy)
    ]
    if not hits:
        raise _MissingButton("没有确认唯一的「" + label + "」")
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


def stable(runner, read, *, attempts=6, timeout_message=None, same=None,
           blocked=None, tolerance=4, left_panel=False):
    origin = None
    known = None
    missing = None

    # A loading overlay can leave both the old balance and button visible.
    def observe(_index):
        nonlocal origin, known, missing
        view = runner.observe()
        if origin is not None and (view.pc, view.size) != origin[:2]:
            raise Manual("设备或画面尺寸发生变化，已停止")
        # A real dialog may itself make the underlying page unrecognizable.
        if blocked and blocked(view):
            raise Manual("出现其他弹窗或消耗提示，已停止操作")
        if getattr(runner.last_state, "key", "") == "loading":
            # An explicit reload invalidates the displayed snapshot. Business
            # rules independently retain the authorized terms across reloads.
            known = None
            return None
        if view.dark or view.transition or runner.last_state.mode != "ready" or view.scene == "unknown":
            return None
        page = view.pc, view.size, view.scene
        try:
            value = read(view)
        except _MissingButton as exc:
            if origin is not None and page != origin:
                raise Manual("页面发生变化，未点击") from exc
            origin = page
            missing = str(exc)
            failure_trace.event("missing_button", detail=missing)
            return None
        # A domain reader can reject a fading receipt as a gap. Only a
        # confirmed observation can establish the page for the following pair.
        if value is None:
            return None
        if origin is not None and page != origin:
            raise Manual("页面发生变化，已停止")
        origin = page
        if same is None:
            # An unreadable frame drops the old coordinates, not the fact
            # that a particular recipient, amount or price was already seen.
            if known is not None and known != value[0]:
                raise Manual("目标或库存正在变化，已停止")
            known = value[0]
        missing = None
        return value

    def matches(previous, current):
        if same is not None and not same(previous[0], current[0]):
            return False
        return (near(previous[1], current[1], tolerance)
                and control_visible(getattr(runner, "device", None), current[1], left_panel=left_panel))

    pair = stable_pair(runner.wait, observe, matches, attempts=attempts, interval=.3)
    if pair:
        return pair[1]
    if callable(timeout_message):
        timeout_message = timeout_message()
    raise Manual(timeout_message or missing or "页面仍在加载，未连续确认目标和库存，已停止")


def check_coffee(runner, book, row):
    """Recover only the recorded round. Never start a round or resubmit a claim."""
    from . import coffee

    task = row["task"]
    pending = row["state"] == "pending"
    replay = pending and task == coffee.REPLAY and row.get("replay")
    now = runner.observe()
    if replay and not row.get("claimSent") and now.scene == "coffee_score":
        stage = coffee.STAGES["peak"]
        if row["options"].get("claimReward") is not False:
            raise Manual("领奖模式请手动核对峰值营业成绩和奖励")
        if row["before"]["item"] != stage.name or row["before"]["cost"] != stage.reward:
            raise Manual("记录中的工坊关卡或标价不一致")
        row, now = coffee.advance_peak(runner, book, row)
    at_menu = now.scene in {"coffee_menu", "coffee_peak"}
    if replay and now.scene in {"home", *warrant.PAGES, "city_events", "city_tasks", "coffee_map"}:
        stage, _ = coffee.config(row["options"])
        if row["before"]["item"] != stage.name or row["before"]["cost"] != stage.reward:
            raise Manual("记录中的工坊关卡或标价不一致")
        runner.log("仅前往工坊核对历史和行程，不会开局")
        coffee.prepare(runner, stage)
        at_menu = True
    if pending and row.get("claimSent"):
        coffee.finish_claim(runner, book, row)
    elif replay and (at_menu or (now.pc and now.scene == "coffee_failed")):
        coffee.reconcile_menu(runner, book, row, now)
        return
    elif now.scene == "coffee_result":
        coffee.leave(runner, book, row)
    elif now.scene in {"coffee_clear", "coffee_item"}:
        coffee.inspect_clear(runner, book, row)
    review(runner, book, "coffee", task)


def review(runner, book, kind, task):
    """Resume only the remaining navigation and progress checks, never the debit."""
    row = book.latest(kind)
    if kind == "gift" and task == GIFT_TASK:
        if not row.get("replay") or row["task"] != task or row["state"] != "verified":
            raise Manual("请回到原收礼人的赠礼库存页核对余量，不会重复赠送")
        book.save(row, "complete", row["message"])
        return
    if kind == "coffee" and row.get("replay"):
        from .coffee import finish_replay

        return finish_replay(runner, book, row)
    current = runner.observe()
    if row["state"] == "verified" and current.scene in (
        "gift_bag",
        "coffee_menu",
        "coffee_peak",
    ):
        if (kind, current.scene) not in {
            ("gift", "gift_bag"),
            ("coffee", "coffee_menu"),
            ("coffee", "coffee_peak"),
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


def check_record(runner, book, kind, task, token=None, *, archive=False):
    """Review only the selected operation, shared by the pipeline and direct jobs."""
    from . import warrant_rewards

    row = book.review_row(runner, kind, task, token, archive=archive)
    if row["state"] == "complete" and row.get("settlement") == "result":
        return
    if archive:
        if kind == "level":
            warrant_rewards.archive(runner, book, row)
        elif kind == "warrant":
            from . import warrant_claim

            warrant_claim.archive(book, row)
        elif kind == "battle":
            from . import combat

            combat.archive(book, row)
        else:
            raise Manual("请先核对上次结果，未归档")
    elif kind in ("level", "warrant"):
        from . import warrant_claim

        previous = runner.task
        try:
            runner.task = "warrant"
            if kind == "warrant":
                warrant_claim.review(runner, book, row)
            else:
                warrant_rewards.review(runner, book, row)
        finally:
            runner.task = previous
    elif kind == "estate":
        from .estate import reconcile

        reconcile(runner, book, row)
    elif kind == "refill":
        from .energy import reconcile

        reconcile(runner, book, row)
    elif kind == "battle":
        from . import combat

        combat.review(runner, book, row, token)
    elif kind == "coffee":
        check_coffee(runner, book, row)
    elif kind == "gift":
        if row["state"] == "pending" and runner.observe().scene not in {"home", *warrant.PAGES}:
            gifting.verify(runner, book, row)
        review(runner, book, kind, task)
    else:
        raise ValueError("不支持的任务或操作")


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
            check_record(runner, book, task["tab"], task, data.get("token"), archive=archive)
            return "done"
    if task == GIFT_TASK and data.get("mode") == "check":
        goal = "profile_gift"
    else:
        goal = "coffee_map" if task == REPLAY else mission.resolve(task)[1]
    kind = {
        "profile_gift": "gift",
        "coffee_map": "coffee",
    }.get(goal)
    mode = data.get("mode")
    if not kind or mode not in ("preview", "execute", "check"):
        raise ValueError("不支持的任务或操作")
    runner.task = "activity"
    book = Ledger.for_run(runner, root) if mode == "preview" else Ledger(data["serial"], runner.emit, root)
    if not runner.device.foreground():
        raise Manual("请先将游戏置于前台")
    with exclusive(root):
        if mode == "check":
            check_record(runner, book, kind, task, data.get("token"))
            return "done"
        row = (
            book.authorize(kind, task, data.get("token")) if mode == "execute" else None
        )
        if mode == "preview":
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
