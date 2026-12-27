"""Read training goals separately from the ordinary stage catalogue."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from . import screens
from .dungeons import GROUPS
from .probes import regions_still, settled_list_frame
from .ui_stability import near, stable_pair

STAGES = {
    stage: (group["label"], material)
    for group in GROUPS.values()
    for stage, material in group["stages"].items()
}
WEEK = re.compile(r"本周剩余收取奖励次数[:：]?([0-9])/([1-9])")
WORLD = re.compile(r"大世界击败[【\[]([\u4e00-\u9fff]{1,8})[】\]]类敌人后获取")


@dataclass(frozen=True)
class Source:
    kind: str
    name: str
    category: str
    material: str
    cost: int | None = None
    weekly: str = ""


@dataclass(frozen=True)
class GoalView:
    name: str
    rows: tuple[Source, ...]
    positions: tuple[int, ...]
    top: bool
    pc: bool = False


def growth_view(view) -> GoalView | None:
    if (view.size != screens.BASE or view.scene != "training" or view.dark or view.transition
            or screens.overlay(view) or screens.free_claim_blocked(view)):
        return None
    labels = [(t.text, *t.point) for t in view.hits if not t.icon and t.score >= 0.86]
    # The left tab is present on other pages too. Both the detail header and
    # lower change-target control belong exclusively to the active goal.
    pc = getattr(view, "pc", False) is True
    if pc:
        if not (
            any(
                t == "培养目标" and 193 < x < 267 and 204 < y < 227
                for t, x, y in labels
            )
            and any(
                t == "培养还需获取资源" and 400 < x < 470 and 199 < y < 221
                for t, x, y in labels
            )
            and any(
                t == "更换培养目标" and 938 < x < 1020 and 540 < y < 568
                for t, x, y in labels
            )
        ):
            return None
    elif not (
        any(t == "培养目标" and 75 < x < 194 and 162 < y < 200 for t, x, y in labels)
        and any(
            t == "培养还需获取资源" and 300 < x < 500 and 156 < y < 193
            for t, x, y in labels
        )
        and any(
            t == "更换培养目标" and 980 < x < 1180 and 586 < y < 635
            for t, x, y in labels
        )
    ):
        return None
    names = [
        t
        for t, x, y in labels
        if (195 < x < 287 and 227 <= y < 245 if pc else 82 < x < 212 and 200 <= y < 232)
        and re.fullmatch(r"[\u4e00-\u9fff·]{1,8}", t)
    ]
    if len(names) != 1:
        return None
    rows = []
    positions = []
    for label, x, y in sorted(labels, key=lambda p: p[2]):
        if not (
            373 < x < 637 and 237 <= y < 523 if pc else 324 < x < 570 and 209 <= y < 551
        ):
            continue
        if (
            sum(
                t == "前往"
                and (992 < tx < 1036 if pc else 1060 < tx < 1160)
                and abs(ty - y) < 12
                for t, tx, ty in labels
            )
            != 1
        ):
            continue
        # Material stacks sit lower than the energy price. World rows may
        # contain a stack directly beneath the usual price column.
        prices = [
            int(t)
            for t, tx, ty in labels
            if (893 < tx < 934 if pc else 957 < tx < 1018)
            and abs(ty - y) < 10
            and re.fullmatch(r"[1-9]\d{0,2}", t)
        ]
        cost = prices[0] if len(prices) == 1 else None
        counts = [
            match
            for t, tx, ty in labels
            if 345 < tx < 550
            and (24 <= y - ty <= 43 if pc else 30 <= y - ty <= 52)
            and (match := WEEK.fullmatch(t))
            and int(match[1]) <= int(match[2])
        ]
        if label == "于采集区获取":
            row = Source("world", "采集区", "大世界", "前往采集区获取")
        elif monster := WORLD.fullmatch(label):
            row = Source("world", monster[1], "大世界", f"击败「{monster[1]}」类敌人")
        elif label == "告别与焚毁" or counts:
            if label not in STAGES and label != "告别与焚毁":
                continue
            quota = f"{counts[0][1]}/{counts[0][2]}" if len(counts) == 1 else ""
            row = Source("weekly", label, "每周奖励", "手法钻研核心材料", cost, quota)
        elif label in STAGES:
            category, material = STAGES[label]
            row = Source("stage", label, category, material, cost)
        else:
            continue
        positions.append(y)
        rows.append(row)
    top = any(
        t == "通用材料"
        and (370 < x < 425 and 225 < y < 243 if pc else 305 < x < 390 and 198 < y < 214)
        for t, x, y in labels
    )
    return GoalView(names[0], tuple(rows), tuple(positions), top, pc)


def same_page(a: GoalView, b: GoalView):
    return (
        a.pc == b.pc and a.name == b.name
        and a.rows == b.rows
        and near(a.positions, b.positions, 9)
    )


def _list_still(first, second):
    # Character, source titles and the cost / destination columns. Animated
    # material thumbnails between the columns are unrelated to scrolling.
    regions = ((80, 195, 220, 238), (295, 194, 583, 557), (950, 202, 1165, 556))
    return regions_still(first, second, regions)


def move_page(runner, page: GoalView, up: bool) -> GoalView:
    """Verify the same recipient and sources before a single list swipe."""
    from .flow import Manual

    message = "请打开「待办事项 → 历练 → 培养目标」，并保持同一角色"
    rows = [source.name for source in page.rows]
    known = {}

    def read(image=None):
        view = runner.observe(image=image)
        if (view.pc != page.pc or view.size != screens.BASE or screens.overlay(view)
                or screens.free_claim_blocked(view)):
            raise Manual(message)
        if view.dark or view.transition or view.scene == "unknown":
            return None
        frame = growth_view(view)
        if not frame and view.scene == "training" and any(
            h.text in ("培养还需获取资源", "更换培养目标") for h in view.hits
        ):
            return None
        if not frame or runner.last_state.key != "growth" or frame.name != page.name:
            raise Manual(message)
        return frame

    def check_sources(current):
        incomplete = False
        for source in current.rows:
            for field in ("cost", "weekly"):
                value = getattr(source, field)
                if value and known.setdefault((source.name, field), value) != value:
                    raise Manual("培养来源标价或周次数变化，已停止滚动")
                if not value and (source.name, field) in known:
                    incomplete = True
        return not incomplete

    def guard(index):
        # The initial guard can follow a local image stability check. Wait
        # only if full-frame text was lost or the rows are still moving.
        if index > 1:
            runner.wait(.3)
        current = read() if index else page
        if not current:
            return None
        complete = check_sources(current)
        names = [source.name for source in current.rows]
        if names != rows:
            if len(names) < len(rows) and all(name in rows for name in names):
                return None
            raise Manual("培养清单发生变化，已停止滚动")
        return current if complete else None

    if not stable_pair(runner.wait, guard, same_page, interval=0):
        raise Manual("培养清单发生变化，已停止滚动")
    runner.wait(0)
    runner.device.scroll_growth(up)
    image = settled_list_frame(runner, _list_still, 1.15 if up else 1.65)
    for index in range(5):
        if index:
            runner.wait(.3)
        current = read(None if index else image)
        if current and check_sources(current):
            return current
    raise Manual(message)


def scan_growth(runner):
    """Explicit scan only. No taps, menu navigation or automatic launches."""
    from .flow import Manual

    def move(page, up):
        nonlocal energy
        fresh = move_page(runner, page, up)
        energy = runner.last_state.amount.removeprefix("精力 ") or energy
        return fresh

    def rewind(page):
        for _ in range(7):
            if page.top:
                return page
            fresh = move(page, False)
            if same_page(page, fresh):
                return fresh
            page = fresh
        raise Manual("未能确认培养清单顶部，请手动检查")

    current = growth_view(runner.observe())
    if not current or runner.last_state.key != "growth":
        raise Manual("请打开「待办事项 → 历练 → 培养目标」，并保持同一角色")
    energy = runner.last_state.amount.removeprefix("精力 ")
    target = current.name
    runner.log(f"正在核对{target}的培养来源")
    page = rewind(current)
    sources = {}
    conflicts = set()
    for _ in range(9):
        for row in page.rows:
            key = row.name
            old = sources.get(key)
            if old and old.cost and row.cost and old.cost != row.cost:
                conflicts.add(key)
            if (
                not old
                or (row.cost and not old.cost)
                or (row.weekly and not old.weekly)
            ):
                sources[key] = row
        runner.log(f"培养目标 · {target} · 已识别 {len(sources)} 个来源")
        fresh = move(page, True)
        if same_page(page, fresh):
            break
        page = fresh
    else:
        raise Manual("培养来源过多，未能确认清单末尾")
    if not sources or conflicts:
        raise Manual("未读到可靠的培养来源，请检查清单")
    rewind(fresh)
    runner.emit(
        "growth",
        name=target,
        energy=energy,
        sources=[asdict(r) for r in sources.values()],
    )
    return "done"
