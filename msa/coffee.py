"""One daily café stage. First clears are opt-in. Never press a reward button."""

import itertools
import json
import re
from dataclasses import dataclass

from .adb import FocusLost
from .flow import Manual
from .vision import ASSETS, Hit
from .warrant import inside, unique

REPLAY = {"tab": "coffee", "name": "咖啡工坊", "progress": ""}


@dataclass(frozen=True)
class Stage:
    id: str
    name: str
    goal: int
    reward: int
    menu: tuple[int, int]
    title_x: int
    price_x: int


STAGES = {
    s["Id"]: Stage(
        s["Id"],
        s["Name"],
        s["Goal"],
        s["RewardCost"],
        (s["ListX"], s["ListY"]),
        s["TitleX"],
        s["PriceX"],
    )
    for s in json.loads((ASSETS / "coffee_stages.json").read_text(encoding="utf8"))
}


def selected(view):
    if view.scene != "coffee_menu":
        return None
    matches = [
        stage
        for stage in STAGES.values()
        for h in view.hits
        if h.score >= 0.90
        and h.text.replace("?", "？") == stage.name
        and inside(h, (stage.title_x, 202), 20, 12)
    ]
    return matches[0] if len(matches) == 1 else None


def add_fields(view, read, screen=None):
    stage = selected(view)
    if view.scene == "coffee_clear":
        fields = [("schedule", (1097, 27, 80, 27), r"\d{1,3}/300")]
    elif view.scene == "coffee_result":
        from .mission import coffee_buttons

        first = coffee_buttons(view) == "skip"
        cost_rect = (877, 608, 30, 27) if first else (954, 608, 20, 26)
        fields = [
            ("schedule", (1097, 27, 80, 27), r"\d{1,3}/300"),
            ("coffee_cost", cost_rect, r"\d{1,2}"),
        ]
    else:
        fields = [("schedule", (1002, 28, 81, 26), r"\d{1,3}/300")]
        if stage:
            fields.extend(
                [
                    (
                        "coffee_cost",
                        (stage.price_x, 190, 31 if stage.reward >= 10 else 21, 27),
                        r"\d{1,2}",
                    ),
                    ("coffee_best", (848, 242, 77, 30), r"\d{1,5}PT|暂无记录"),
                    ("coffee_start", (994, 600, 83, 32), "开始制作"),
                ]
            )
            if screen is not None:
                from PIL import ImageStat

                # Locked rows are grey, unlocked rows are cream. Also verify a lit start button.
                rows = [
                    h.point[1]
                    for h in view.hits
                    if h.score >= 0.89
                    and h.text.replace("?", "？") == stage.name
                    and h.point[0] < 243
                    and 160 <= h.point[1] <= 635
                ]
                if len(rows) == 1:
                    y = rows[0]
                    rect = (245, y - 5, 325, y + 26)
                    r, g, b = ImageStat.Stat(screen.crop(rect)).mean[:3]
                    whites = sum(
                        screen.crop((993, 600, 1080, 630))
                        .getchannel(0)
                        .histogram()[190:]
                    )
                    if r > 180 and g > 150 and r - b > 24 and whites >= 100:
                        view.hits.append(
                            Hit(stage.id, (245, y - 5, 80, 31), 1, "coffee_unlocked")
                        )
    for kind, rect, pattern in fields:
        value = re.sub(r"\s+", "", read(rect))
        if kind == "coffee_cost" and view.scene == "coffee_result" and not first:
            # A two-digit price can extend left of the single-digit crop.
            wide = read((948, 607, 34, 28)).strip()
            if wide == "15" and value not in {"4", "6"}:
                value = wide
        if kind == "coffee_best":
            value = value.replace(".PT", "PT")
        if re.fullmatch(pattern, value):
            view.hits.append(Hit(value, rect, 1, kind))


def info(view, stage_id="intro", allow_first=False):
    from .jobs import button, ensure

    stage = selected(view)
    if stage is None or stage.id != stage_id:
        raise Manual("当前关卡与所选关卡不符，请打开咖啡工坊的日常营业")
    ensure(view)
    button(view, f"达到{stage.goal}营收", 575, 377)
    button(view, "历史最高营收额", 571, 254)

    def get(k):
        return unique(h.text for h in view.hits if h.icon == k)

    balance, cost = get("schedule"), get("coffee_cost")
    # Two readings of the same PT field must agree if both are available.
    scores = {
        h.text.replace(".PT", "PT")
        for h in view.hits
        if inside(h, (883, 255), 25, 13)
        and h.score >= 0.87
        and re.fullmatch(r"\d{1,5}\.?PT", h.text)
    }
    labels = [
        h
        for h in view.hits
        if h.text == "开始制作"
        and not h.icon
        and h.score >= 0.87
        and inside(h, (1036, 616), 20, 12)
    ]
    no_score = any(
        not h.icon
        and h.text == "暂无记录"
        and h.score > 0.9
        and inside(h, (883, 255), 35, 15)
        for h in view.hits
    )
    first = not scores and no_score and get("coffee_best") == "暂无记录"
    if (
        len(labels) != 1
        or get("coffee_start") != "开始制作"
        or not balance
        or cost != str(stage.reward)
        or (
            not first
            and (len(scores) != 1 or no_score or get("coffee_best") == "暂无记录")
        )
    ):
        raise Manual("关卡解锁状态、行程余额、领奖标价或历史营收不明确")
    score = None if first else int(scores.pop()[:-2])
    have = int(balance.split("/")[0])
    if have > 300:
        raise Manual("行程读数或历史营收不符合要求")
    if score is None or score < stage.goal:
        if get("coffee_unlocked") != stage.id:
            raise Manual("未确认关卡已解锁，请核对列表和开始按钮")
        if allow_first is not True:
            raise Manual("此关尚未通关，请核对所选关卡并勾选「允许首通」")
    return {
        "item": stage.name,
        "have": have,
        "cost": stage.reward,
        "score": score,
        "goal": stage.goal,
    }, labels[0].point


def shop_anchor(view):
    # The sign projects higher for a shorter character. It also appears
    # several seconds after the city HUD on a cold load.
    return (
        view.scene == "home"
        and not view.in_menu
        and any(
            h.text == "咖啡工坊"
            and h.score >= 0.92
            and (inside(h, (759, 380), 64, 25) or inside(h, (559, 249), 84, 92))
            for h in view.hits
        )
    )


def route_to_shop(runner, first):
    """An independent visit need not have a still-open season mission."""
    from . import screens as s
    from . import warrant
    from .jobs import button, stable

    if first.scene in warrant.PAGES:
        runner.return_home(first)
        first = runner.observe()
    if first.scene == "home" and not first.in_menu:
        if shop_anchor(first):
            return first
        runner.press(first, "menu", "菜单")
        first = runner.until(
            {"home"},
            runner.timing.page_seconds,
            "未打开游戏菜单",
            check=lambda f: f.in_menu,
        )
    for scene, label, x, y, dest in (
        ("home", "城中动向", 215, 413, "city_events"),
        ("city_events", "万能事务", 640, 326, "city_tasks"),
        ("city_tasks", "咖啡工坊", 183, 566, "coffee_map"),
    ):
        if first.scene != scene:
            continue

        def item(f, scene=scene, label=label, x=x, y=y):
            if f.scene != scene or (scene == "home" and not f.in_menu) or s.overlay(f):
                raise Manual("工坊入口已变化，没有继续点击")
            return scene, button(f, label, x, y, 24, 14)

        _, pt = stable(runner, item)
        runner.wait(0)
        runner.device.tap(*pt)
        runner.log("已点击" + label)
        runner.wait(1.0)
        first = runner.until(
            {dest}, max(30, runner.timing.page_seconds), "未确认" + label + "页面"
        )
    return first


def prepare(runner, stage):
    from .jobs import button, stable

    first = route_to_shop(runner, runner.observe())
    if first.scene == "coffee_map":

        def travel(f):
            if f.scene != "coffee_map" or any(
                re.search("消耗|领取|购买|确认", h.text) for h in f.hits
            ):
                raise Manual("请核对咖啡工坊的快速移动入口")
            return f.scene, button(f, "快速移动", 995, 663)

        _, pt = stable(runner, travel)
        runner.device.tap(*pt)
        runner.log("正在前往临河区 · 等待咖啡工坊招牌")
        runner.wait(2)
        first = runner.until(
            {"home", "coffee_menu"},
            80,
            "请走到咖啡工坊前",
            check=lambda view: view.scene == "coffee_menu" or shop_anchor(view),
        )
    if first.scene == "home":

        def near(f):
            return any(
                h.text == "咖啡工坊" and h.score > 0.9 and inside(h, (759, 380), 64, 25)
                for h in f.hits
            )

        if not near(first):

            def landmark(f):
                if f.scene != "home" or f.in_menu or near(f):
                    raise Manual("请走近咖啡工坊")
                return f.scene, button(f, "咖啡工坊", 559, 249, 84, 92)

            origin = None
            for step in range(2):
                _, sign = stable(runner, landmark)
                if origin is not None and not (
                    520 <= sign[0] <= 575
                    and 156 <= sign[1] <= 177
                    and 10 <= origin[1] - sign[1] <= 40
                ):
                    raise Manual("工坊招牌未按预期靠近，已停止移动")
                origin = sign
                runner.log(f"正在靠近咖啡工坊 · 第 {step + 1} 段")
                runner.wait(0)
                runner.device.gesture(226, 569, 226, 469, 430)
                runner.wait(1.4)
                page = runner.until(
                    {"home"},
                    10,
                    "等待咖啡工坊交互入口",
                    check=lambda f, approach=step == 0 and sign[1] <= 205: (
                        near(f) or (approach and shop_anchor(f))
                    ),
                )
                if near(page):
                    break

        def enter(f):
            if f.scene != "home" or f.in_menu or not near(f):
                raise Manual("请走到咖啡工坊旁并打开日常营业")
            return f.scene, button(f, "咖啡工坊", 759, 380, 64, 25)

        _, pt = stable(runner, enter)
        runner.device.tap(*pt)
        runner.log("已到柜台，正在读取日常营业")
        first = runner.until({"coffee_menu"}, 40, "请打开咖啡工坊的日常营业")

    if first.scene != "coffee_menu":
        raise Manual("请从工坊门口、活动地图或日常营业页开始")
    if selected(first) != stage:

        def target(f):
            if f.scene != "coffee_menu":
                raise Manual("请打开日常营业")
            hits = [
                h.point
                for h in f.hits
                if h.score >= 0.90
                and h.text.replace("?", "？") == stage.name
                and inside(h, stage.menu, 24, 14)
            ]
            if len(hits) != 1:
                raise Manual(f"请将「{stage.name}」滚动到列表初始位置，或手动选中它")
            return stage.id, hits[0]

        _, pt = stable(runner, target)
        runner.device.tap(*pt)
        runner.wait(0.8)


def exit_menu(runner):
    """Close an idle order list. Never leave an in-progress order or settlement."""
    from .jobs import button, ensure, stable

    def close(f):
        icon = f.single("close")
        if f.scene != "coffee_menu" or not icon or not inside(icon, (1185, 42), 12, 10):
            raise Manual("未确认工坊关卡页关闭按钮")
        ensure(f)
        return f.scene, icon.point

    def leave(f):
        if f.scene != "coffee_exit":
            raise Manual("未确认退出工坊的提示")
        ensure(f)
        return f.scene, button(f, "退出", 782, 443)

    _, pt = stable(runner, close)
    runner.device.tap(*pt)
    runner.wait(0.8)
    page = runner.until({"coffee_exit", "home"}, 15, "等待工坊退出提示")
    if page.scene == "coffee_exit":
        _, pt = stable(runner, leave)
        runner.device.tap(*pt)
        runner.wait(1)
        runner.until({"home"}, 60, "等待返回城市")
    runner.log("已离开咖啡工坊")


def config(options):
    if not isinstance(options, dict) or options.keys() - {
        "reserve",
        "stage",
        "allowFirst",
    }:
        raise ValueError("工坊选项无效")
    key = options.get("stage", "intro")
    reserve = options.get("reserve", 0)
    if (
        not isinstance(key, str)
        or key not in STAGES
        or type(options.get("allowFirst", False)) is not bool
        or type(reserve) != int
        or not 0 <= reserve <= 300
    ):
        raise ValueError("请选择受支持的工坊关卡和行程下限")
    return STAGES[key], reserve


def run(runner, book, task, mode, options, row):
    from .jobs import stable

    stage, reserve = config(options)
    if mode in ("run", "preview"):
        prepare(runner, stage)
    before, point = stable(
        runner, lambda view: info(view, stage.id, options.get("allowFirst", False))
    )
    if before["have"] < reserve:
        raise Manual("空闲行程低于设置的下限，已停止")
    if mode in ("run", "preview"):
        record = "首次挑战" if before["score"] is None else f"历史 {before['score']} PT"
        row = book.preview(
            "coffee",
            task,
            before,
            f"{stage.name} · {record} · 行程 {before['have']}/300 · 跳过 {stage.reward} 点奖励",
            options,
            replay=task == REPLAY,
        )
        if mode == "preview":
            return
    if row["before"] != before:
        raise Manual("关卡、余额或历史营收有变化，请重新预览")
    pending = book.boundary(
        row, runner, point, f"已记录行程与标价 · {stage.name} · 目标 {stage.goal} PT"
    )
    try:
        play(runner, book, pending, inspect_items=mode != "run")
    except FocusLost:
        interrupted(book, pending["id"])
        raise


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


def play(runner, book, pending, *, inspect_items=True):
    from .orders import serve

    runner.until({"coffee_beans"}, 60, "请核对营业状态")
    deadline = runner.clock() + 260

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

    served = serve(
        runner,
        submitted,
        pending["before"]["goal"],
        heat=pending.get("options", {}).get("stage") in {"bold", "challenge"},
    )
    pending = book.save(
        pending, "pending", f"已提交 {served} 份订单 · 等待自动结算", orders=served
    )
    runner.until(
        {"coffee_result"},
        max(12, round(deadline - runner.clock())),
        "未识别到营业结果，不会再次挑战",
    )
    leave(runner, book, pending, inspect_items=inspect_items)


def settlement(view, price=4):
    from .jobs import button
    from .mission import coffee_buttons

    if view.scene != "coffee_result" or not any(
        "需要耗费空闲行程领取" in h.text and h.score >= 0.9 for h in view.hits
    ):
        raise Manual("未核对到营业结算与行程提示")
    cost = unique(h.text for h in view.hits if h.icon == "coffee_cost")
    balance = unique(h.text for h in view.hits if h.icon == "schedule")
    if cost != str(price) or not balance or int(balance.split("/")[0]) > 300:
        raise Manual("结算标价或行程不明，请核对")
    point = (
        button(view, "跳过", 427, 663)
        if coffee_buttons(view) == "skip"
        else button(view, "跳过并退出", 357, 663)
    )
    return {"have": int(balance.split("/")[0]), "rewardCost": int(cost)}, point


def leave(runner, book, row, *, inspect_items=True):
    from .jobs import stable

    end, pt = stable(runner, lambda f: settlement(f, row["before"]["cost"]))
    if row.get("after") and row["after"] != end:
        raise Manual("已核对过的行程余额有变化，请手动退出")
    row = book.save(
        row,
        "verified",
        f"营业完成 · 空闲行程 {row['before']['have']} → {end['have']} · 仅跳过奖励",
        after=end,
    )
    runner.device.tap(*pt)
    screen = runner.until(
        {"coffee_menu", "home", "coffee_clear"}, 35, "请手动返回关卡列表"
    )
    if screen.scene == "coffee_clear":
        if inspect_items:
            inspect_clear(runner, book, row)
        else:
            _, exit_point = stable(runner, clear_cards)
            runner.device.tap(*exit_point)
            runner.until({"coffee_menu", "home"}, 30, "未能返回工坊")


def finish_replay(runner, book, row):
    """Do not open or update the season log for an independent café round."""
    if row["state"] != "verified" or "after" not in row:
        raise Manual(
            f"请在结算页或「{row['before']['item']}」的日常营业页核对，不会重开"
        )
    current = runner.observe()
    if current.scene == "coffee_menu":
        balance = unique(h.text for h in current.hits if h.icon == "schedule")
        if not balance:
            raise Manual("请等待关卡列表显示空闲行程后再次核对")
        value = int(balance.split("/")[0])
        if value > 300:
            raise Manual("请复核工坊余额")
        row = {**row, "after": {**row["after"], "have": value}}
    elif current.scene != "home":
        raise Manual("请回到工坊列表核对结果")
    before = row["before"]
    last = next(
        (
            e["sales"]
            for e in reversed(row.get("receipts", []))
            if e.get("sales") is not None
        ),
        None,
    )
    sales = f"最近营收 {last} PT" if last is not None else "营业完成"
    book.save(
        row,
        "complete",
        f"{before['item']} · {sales} · 行程 {before['have']} → {row['after']['have']}",
    )


def reconcile_menu(runner, book, row):
    """Read-only recovery for an interrupted independent round whose result was missed."""
    from .jobs import stable

    if not row.get("replay") or row["state"] != "pending" or row["task"] != REPLAY:
        raise Manual("请在原任务核对结果")
    stage, _ = config(row["options"])
    before = row["before"]
    if before["item"] != stage.name or before["cost"] != stage.reward:
        raise Manual("记录的关卡或标价不匹配")
    now, _ = stable(runner, lambda f: info(f, stage.id, True))
    if before["score"] is not None and (
        now["score"] is None or now["score"] < before["score"]
    ):
        raise Manual("历史营收低于开始前，请确认账号和关卡")
    best = "暂无记录" if now["score"] is None else f"{now['score']} PT"
    book.save(
        row,
        "complete",
        f"{stage.name} · 行程 {before['have']} → {now['have']} · 历史最高 {best} · 本局结算未确认",
        after={"have": now["have"], "score": now["score"]},
        settlementSeen=False,
    )


def clear_cards(view):
    """Only inspect automatic first-clear drops after verifying the paid skip."""
    from .jobs import button

    if view.scene != "coffee_clear":
        raise Manual("请回到首通结算页")
    marks = sorted(
        h.point[0]
        for h in view.hits
        if h.text == "首通" and h.score >= 0.90 and 295 <= h.point[1] <= 315
    )
    cards = []
    for x in marks:
        values = [
            h
            for h in view.hits
            if h.score >= 0.93
            and re.fullmatch(r"\d{1,3}", h.text)
            and inside(h, (x - 35, 415), 10, 8)
        ]
        if len(values) != 1 or int(values[0].text) == 0 or not 485 <= x - 35 <= 795:
            raise Manual("首通物品数量不明确，请手动核对")
        cards.append((x - 35, int(values[0].text)))
    if (
        not 1 <= len(cards) <= 3
        or abs((marks[0] + marks[-1]) / 2 - 675) > 8
        or any(abs(b - a - 120) > 7 for a, b in itertools.pairwise(marks))
    ):
        raise Manual("未识别首通物品卡片")
    # Use the centred slot locations so an OCR shift of a pixel is harmless.
    return tuple(
        (640 + (2 * i - len(cards) + 1) * 60, n) for i, (_, n) in enumerate(cards)
    ), button(view, "退出", 427, 664)


def crystal_info(view):
    from .jobs import ensure, field

    ensure(view)
    count = field(view, (379, 435, 35, 12), r"(\d{1,7})")
    if view.scene != "coffee_item" or not count:
        raise Manual("未核对到反应釜晶体持有量")
    return int(count), (1046, 115)


def inspect_clear(runner, book, row):
    from .jobs import stable

    if (
        row["state"] != "verified"
        or row.get("after", {}).get("rewardCost") != row["before"]["cost"]
    ):
        raise Manual("上次跳过奖励的记录未确认，停止操作")
    if runner.observe().scene == "coffee_item":
        if not row.get("inspecting"):
            raise Manual("请先关闭物品详情")
        _, pt = stable(runner, crystal_info)
        runner.device.tap(*pt)
        runner.until({"coffee_clear"}, 8, "请回到首通结果页")
    cards, exit_point = stable(runner, clear_cards)
    owned = None
    amounts = []
    for x, amount in cards:
        row = book.save(
            row,
            "verified",
            f"首通自动发放 · 核对第 {len(amounts) + 1} 份物品",
            inspecting=True,
        )
        runner.device.tap(x, 356)
        runner.until({"coffee_item"}, 7, "首通物品未识别，请核对详情")
        stock, close = stable(runner, crystal_info)
        if owned is not None and stock != owned:
            raise Manual("首通详情持有量不一致")
        owned = stock
        amounts.append(amount)
        runner.device.tap(*close)
        runner.until({"coffee_clear"}, 8, "首通结果页已变化，请手动复核")
        current, exit_point = stable(runner, clear_cards)
        if current != cards:
            raise Manual("首通物品已变化，停止操作")
    if sum(amounts) > owned:
        raise Manual("首通数量与持有量不符")
    book.save(
        row,
        "verified",
        f"自动结算 · 反应釜晶体 +{sum(amounts)} · 当前 {owned}",
        inspecting=False,
        drops=amounts,
        after={**row["after"], "crystals": owned},
    )
    runner.device.tap(*exit_point)
    runner.until({"coffee_menu", "home"}, 30, "请返回工坊或游戏主界面")
