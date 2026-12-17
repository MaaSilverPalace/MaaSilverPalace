"""Select and revalidate a planned stage, navigate to its gate and follow its reward."""

from __future__ import annotations

import re

from . import screens as s
from .combat import line, read
from .dungeons import GROUP_BY_NAME, GROUPS, catalogue, energy_cost
from .flow import GUIDE_PAGES, Manual
from .states import State, identify
from .vision import as_bgr


def training(runner):
    page = runner.open_page("guide", "待办事项", GUIDE_PAGES)
    if page.scene != "training" and not page.single("training"):
        page = runner.until(
            GUIDE_PAGES,
            runner.timing.page_seconds,
            "等待历练入口超时",
            check=lambda v: v.scene == "training" or v.single("training"),
            transition="待办事项",
        )
    if page.scene != "training":
        runner.press(page, "training", "历练")
        page = runner.until(
            {"training"},
            runner.timing.page_seconds,
            "未进入历练目录",
            check=lambda v: bool(
                s.energy(v) and sum(bool(v.single(key)) for key in GROUPS) >= 4
            ),
            transition="历练目录",
        )
    return page


def wait_for(runner, keys, seconds=15, *, check=None):
    end = runner.clock() + seconds
    stop = end + min(2 * seconds, 120)
    progress = 0
    while runner.clock() < end:
        runner.wait(0.35)
        view = read(runner)
        state = runner.last_state
        if state.key in keys and (not check or check(view)):
            return view
        if state.key == "world_loading" and state.progress and seconds >= 25:
            percent = float(state.progress.rstrip("%"))
            if progress < percent <= 100:
                progress = percent
                end = min(stop, runner.clock() + seconds)
        if state.mode == "manual" and state.key not in ("battle_stage", "battle_map"):
            raise Manual(state.summary + "，已停止")
    raise Manual(f"未核实目标页面，已停止 · {runner.last_state.summary}")


def stable_tap(runner, first, which, label, *, settling=None):
    def checked(view):
        if view.size != s.BASE or view.dark or view.guard or s.overlay(view):
            raise Manual("未确认" + label + "，没有点击")
        return which(view)

    a = checked(first)
    # Only an explicitly recognised loading panel may extend the read window.
    # The tap itself is never retried.
    for attempt in range(9 if settling else 1):
        runner.wait(0.22)
        view = read(runner)
        b = checked(view)
        if a and b and max(abs(x - y) for x, y in zip(a.point, b.point)) <= 8:
            runner.wait(0)
            runner.device.tap(*b.point)
            runner.log("已点击" + label)
            runner.wait(1.45)
            return
        if not settling or not settling(view):
            break
        if not attempt:
            runner.log(label + "尚未稳定，等待连续两帧确认")
        a = b
    raise Manual("未确认" + label + "，没有点击")


def card(view, name):
    """Join a single title, cost and button within the same catalogue card."""
    group = GROUP_BY_NAME[name]
    if view.scene != "training" or catalogue(view).group != group or s.overlay(view):
        return None
    titles = [
        h
        for h in view.hits
        if not h.icon
        and h.score >= 0.87
        and h.text == name
        and h.point[0] > 294
        and 155 < h.point[1] < 575
    ]
    if len(titles) != 1:
        return None
    x, y = titles[0].point
    if GROUPS[group]["layout"] == "grid":
        cx, cy, bx, by = x - 58, y + 114, x + 22, y + 114
    else:
        cx, cy, bx, by = x + 122, y, x + 50, y + 430
    if by > 630 or not s.at(view, str(energy_cost(name)), cx, cy, 36, 18, 0.83):
        return None
    return s.at(view, "前往", bx, by, 45, 22, 0.92)


def select_stage(runner, page, name):
    group = GROUP_BY_NAME[name]
    if identify(page).key != group:
        if not page.single(group):
            runner.wait(0.55)
            page = read(runner)
        runner.press(page, group, GROUPS[group]["label"])
        page = wait_for(runner, {group})
    if not card(page, name):
        runner.wait(0.52)
        page = read(runner)
    if (
        group == "potential"
        and not card(page, name)
        and not s.overlay(page)
        and identify(page).key == group
    ):
        # The third row is clipped in the initial view. Scrolling a menu is
        # permitted only after two observations of the same catalogue.
        fresh = read(runner)
        if identify(fresh).key == group and not s.overlay(fresh):
            if name == "腐化实验":
                runner.device.scroll_training(fresh.size)
            else:
                runner.device.gesture(704, 340, 704, 553, 400)
            runner.wait(1.2)
            page = wait_for(runner, {group})
    stable_tap(runner, page, lambda v: card(v, name), name + " · 前往")
    return wait_for(runner, {"battle_map", "battle_stage"}, 22)


def travel_to(runner, view, name):
    action = s.map_action(view, name)
    if not action:
        raise Manual(f"地图未匹配「{name}」及标价，未移动")
    if action.text != "快速移动":
        raise Manual(f"「{name}」没有快速移动，请靠近目标沙漏或在该副本难度页重新运行")

    def settling(v):
        return s.map_target(v, name) and not any(
            h.text in ("追踪", "取消追踪", "前往") for h in v.hits
        )

    def same(v):
        hit = s.map_action(v, name)
        return hit if hit and hit.text == action.text and settling(v) else None

    stable_tap(runner, view, same, name + " · 快速移动", settling=settling)
    runner.report(State("battle_travel", "等待到达" + name, "wait"))
    wait_for(runner, {"home"}, 55)
    if name == s.DRILL:
        return approach(runner)
    from .route import seek_gate

    return seek_gate(runner, name)


def open_gate(view):
    if identify(view).key == "home" and view.single("menu"):
        return s.at(view, "开启历练", 756, 379, 14, 9, 0.95)


def gate_step(runner, image, view):
    if identify(view).key != "home" or s.overlay(view) or not view.single("menu"):
        return None
    if open_gate(view):
        return "gate"
    for name, box1, box2 in (
        ("far", (522, 229, 590, 249), (523, 250, 589, 270)),
        ("near", (491, 193, 571, 216), (490, 217, 570, 240)),
    ):
        if (
            line(runner.vision, image, box1) == "实战锻炼"
            and line(runner.vision, image, box2) == "日常筹备"
        ):
            return name
    return None


def approach(runner):
    # Only the two calibrated camera positions immediately after fast travel.
    # Never replay a movement if the next landmark is missing.
    steps = {"far": (225, 460, 400), "near": (218, 460, 465)}
    allowed = set(steps)
    for _ in range(3):
        previous = None
        for _ in range(5):
            runner.wait(0.38)
            img = runner.device.screenshot()
            view = runner.vision.read(img)
            key = gate_step(runner, img, view)
            if key and previous == key:
                break
            previous = key
        else:
            raise Manual("未定位到实战锻炼沙漏，请手动靠近")
        if key == "gate":
            stable_tap(runner, view, open_gate, "开启历练")
            return wait_for(runner, {"battle_stage"})
        if key not in allowed:
            break
        runner.report(State("battle_gate", "正在靠近实战锻炼沙漏", "wait"))
        runner.wait(0)
        runner.device.gesture(225, 570, *steps[key])
        allowed = {"near"} if key == "far" else set()
        runner.wait(0.7)
    raise Manual("沙漏位置未按预期变化，已停止移动")


def locate(runner, tier=0, *, settings=None):
    from .route import landmark, seek_gate

    target = runner.battle_name
    view = read(runner)
    if (
        view.scene == "home"
        and not open_gate(view)
        and view.single("menu")
        and not s.overlay(view)
        and landmark(view, target)
    ):
        runner.log(f"已在「{target}」入口附近，直接靠近沙漏")
        view = seek_gate(runner, target)
    if view.scene == "home" and open_gate(view):
        stable_tap(runner, view, open_gate, "开启历练")
        view = wait_for(runner, {"battle_stage"})
        if s.stage_name(view) and s.stage_name(view) != target:
            runner.log(
                "附近入口为「"
                + s.stage_name(view)
                + "」，返回目录查找「"
                + target
                + "」"
            )
            view = close_difficulty(runner, s.stage_name(view), s.tier(view))
    if view.scene in GUIDE_PAGES or view.scene == "home":
        page = training(runner)
        if settings and s.energy(page) and not s.overlay(page):
            from . import energy

            have = s.energy(page)
            remaining = getattr(runner, "battle_budget", energy.budget(settings))
            current = energy.balance(have)
            if not energy.choose(
                settings, current, remaining, energy_cost(target) == 60
            ) and not energy.can_restore(
                settings, current, remaining, runner.stabilizer_used
            ):
                # Avoid travelling when we already know there's no playable round.
                runner.wait(0.25)
                fresh = read(runner)
                if (
                    fresh.scene != "training"
                    or s.overlay(fresh)
                    or s.energy(fresh) != have
                ):
                    raise Manual("精力读数变化，尚未前往历练")
                raise energy.Insufficient(
                    f"精力 {have} · 预留 {settings.reserve} · 不足一局，未前往"
                )
        view = select_stage(runner, page, target)
    if view.scene == "battle_map":
        view = travel_to(runner, view, target)
    if type(tier) is not int or tier not in range(7):
        raise Manual("阶数无效，未进入历练")

    def level_of(page):
        if s.stage_name(page) != target:
            raise Manual(
                f"计划为「{target}」，当前副本「{s.stage_name(page) or '未识别'}」，未进入"
            )
        if page.scene != "battle_stage" or not page.unlocked_tier:
            raise Manual("难度页未稳定，未确认最高已解锁阶数")
        if tier > page.unlocked_tier:
            raise Manual(f"{s.TIERS[tier]}尚未解锁，未进入其他难度")
        return tier or page.unlocked_tier

    level = level_of(view)
    name = s.TIERS[level]
    if s.tier(view) != name:

        def choice(page):
            if level_of(page) == level and s.tier(page) == s.tier(view):
                return s.at(
                    page,
                    re.escape(target) + r"·?" + name,
                    173,
                    s.tier_row(target, level),
                    38,
                    14,
                    0.81,
                )

        stable_tap(runner, view, choice, name)

        # The game may render the old difficulty for multiple frames after
        # accepting the change. Never re-tap or accept a different target.
        def switched(page):
            if s.stage_name(page) != target or s.overlay(page):
                raise Manual("切换阶数时副本或页面发生变化，未进本")
            return (
                s.tier(page) == name
                and page.unlocked_tier
                and s.entrance(page, name, target)
            )

        view = wait_for(runner, {"battle_stage"}, check=switched)
    if level_of(view) != level or not s.entrance(view, name, target):
        raise Manual(f"未确认{target}{name}，未进入历练")
    runner.battle_tier = name
    runner.log(f"{target} · 最高已解锁{s.TIERS[view.unlocked_tier]} · 选择{name}")
    return f"已定位{target}{name} · {s.energy(view)} · 尚未进入"


def close_difficulty(runner, stage=None, tier=None):
    name = stage or runner.battle_name
    selected = tier or runner.battle_tier

    def button(view):
        close = view.single("close")
        if (
            view.scene == "battle_stage"
            and s.entrance(view, selected, name)
            and close
            and abs(close.point[0] - 1185) <= 12
            and abs(close.point[1] - 42) <= 10
        ):
            return close

    stable_tap(runner, read(runner), button, "关闭" + name + "难度页")
    return wait_for(runner, {"home", "menu", "training", "growth", *GROUPS}, 25)


def refill(runner):
    # No positive dialog button. Only the two known option tiles and Cancel.
    def check(view, pattern):
        return (
            identify(view).key == "energy_refill"
            and s.at(view, pattern, 640, 399, 23)
            and s.at(view, "确认", 782, 544, 16)
            and s.at(view, "取消", 495, 544, 16)
            and s.energy(view)
            and not view.guard
        )

    for _ in range(2):
        page = read(runner)
        if (
            page.scene != "training"
            or s.overlay(page)
            or not s.energy(page)
            or not s.at(page, r"\d+/240[+＋]", 1007, 39, 16)
        ):
            raise Manual("请从历练目录预览补充方式")
        runner.wait(0.15)
    runner.device.tap(1049, 41)
    runner.wait(0.95)
    info = []
    for i, pattern in enumerate(
        ("消耗1稳定剂补充60精力", "消耗60反应釜晶体补充60精力")
    ):
        for _ in range(2):
            view = read(runner)
            if not check(view, pattern):
                raise Manual("补充方式未核实，已停止，不会点击确认")
            runner.wait(0.15)
        info.append(s.refill_detail(view))
        runner.device.tap(
            *((700, 281) if i == 0 else s.at(view, "取消", 495, 544, 16).point)
        )
        runner.wait(0.85)
    if read(runner).scene != "training":
        raise Manual("未确认返回历练目录，未点补充")
    return "仅预览，已取消 · " + " / ".join(info)


def prize_edges(vision, image, x, y, w, h):
    import numpy as np
    from PIL import Image, ImageFilter

    from .vision import USER

    def edge(icon):
        gray = icon.convert("L")
        a = np.asarray(gray, dtype=np.float32)
        low = np.asarray(gray.filter(ImageFilter.GaussianBlur(2)), dtype=np.float32)
        detail = (a - low)[3:-3, 3:-3].flatten()
        return detail - detail.mean()

    if min(w, h) < 14:
        return False
    if not hasattr(vision, "prize_reference"):
        try:
            with Image.open(USER / "templates" / "battle_prize.png") as source:
                vision.prize_reference = edge(source) if source.size == (w, h) else None
        except OSError:
            return False
    a = vision.prize_reference
    b = edge(image.crop((x, y, x + w, y + h)))
    return (
        a is not None
        and a.size == b.size
        and np.dot(a, b) > 0.84 * np.linalg.norm(a) * np.linalg.norm(b)
    )


def marker(vision, image):
    from maa.pipeline import JRecognitionType, JTemplateMatch

    if image.size != s.BASE or "battle_prize" not in vision.templates:
        return None
    matches = vision.recognize(
        JRecognitionType.TemplateMatch,
        JTemplateMatch(
            template=["battle_prize.png"],
            threshold=[0.46],
            roi=(95, 65, 1090, 525),
            order_by="Score",
        ),
        as_bgr(image),
    )
    viable = [
        m for m in matches[:12] if m.score >= 0.80 or prize_edges(vision, image, *m.box)
    ]
    if len(viable) == 1:
        x, y, w, h = viable[0].box
        return x + w // 2, y + h // 2


def waypoint(vision, img, view):
    button = s.reward_button(view)
    if button:
        return ("arrived", *button.point, 0)
    if (
        identify(view).key != "home"
        or view.in_menu
        or not view.single("menu")
        or s.overlay(view)
        or s.at(view, "开启历练", 756, 379)
    ):
        return None
    center = marker(vision, img)
    if not center:
        return None
    x, y = center
    if 310 <= x <= 970 and 505 <= y <= 574:
        return ("behind", x, y, 0)
    if 195 <= y <= 505 and (x >= 1070 or x <= 210):
        return ("rotate", x, y, 1 if x > 640 else -1)
    # A projected reward icon can sit just below the minimap, between the
    # side arrow and the central distance label. Only adjust the camera here.
    if 150 <= y <= 340 and (210 < x < 300 or 980 < x < 1070):
        return ("align", x, y, 1 if x > 640 else -1)
    if 300 <= x <= 980 and 90 <= y <= 340:
        hit = s.at(view, r"\d{1,2}m", x, y + 26, 12, 9, 0.80)
        text = hit.text if hit else line(vision, img, (x - 24, y + 15, x + 24, y + 39))
        if re.fullmatch(r"[1-9]\d?m", text) and int(text[:-1]) <= 30:
            return ("walk", x, y, int(text[:-1]))
        if y <= 128 and 430 <= x <= 850:
            return ("near", x, y, 0)
        # A marker projected onto the top/side of the screen may have no
        # metres label. Only use it for bounded approach after verified victory.
        if y <= 250:
            return ("bearing", x, y, 0)
    return None


def confirm_distance(runner, goal):
    """Recheck an apparent lost tens digit without moving or clicking."""
    _, x, y, n = goal
    for _ in range(2):
        runner.wait(0.22)
        image = runner.device.screenshot()
        fresh = waypoint(runner.vision, image, runner.vision.read(image))
        if (
            not fresh
            or fresh[0] != "walk"
            or fresh[3] != n
            or abs(fresh[1] - x) > 9
            or abs(fresh[2] - y) > 9
        ):
            return False
    return True


def follow(runner):
    deadline = runner.clock() + 100
    last = None
    rotations = near = stalls = 0
    bearings = 0
    tilted = False
    aligned = False
    corrected = False
    backwards = 0
    distance = 31
    steps = 0
    while runner.clock() < deadline and steps < 18:
        runner.wait(0.22)
        img = runner.device.screenshot()
        view = runner.vision.read(img)
        goal = waypoint(runner.vision, img, view)
        if not goal:
            state = identify(view)
            if state.mode == "manual" and state.key not in (
                "battle_goal",
                "battle_hud",
            ):
                raise Manual(state.summary + "，未继续寻路")
            last = None
            runner.report(State("battle_search", "正在寻找历练奖励标记", "wait"))
            continue
        if (
            not last
            or goal[0] != last[0]
            or goal[3] != last[3]
            or max(abs(goal[i] - last[i]) for i in (1, 2)) > 9
        ):
            last = goal
            continue
        last = None
        kind, x, y, n = goal
        runner.wait(0)
        if kind == "arrived":
            runner.report(identify(view))
            runner.device.tap(x, y)
            runner.wait(1.45)
            wait_for(runner, {"battle_claim"}, 8)
            return
        if kind == "align":
            if aligned:
                break
            aligned = True
            runner.report(State("battle_turn", "微调视角，重新确认奖励标记", "wait"))
            runner.device.gesture(735, 309, 735 + n * 93, 309, 365)
        elif kind == "behind":
            backwards += 1
            if backwards > 3:
                break
            runner.report(State("battle_turn", "奖励标记在身后，调整方向", "wait"))
            runner.device.gesture(
                225,
                570,
                225 + max(-116, min(116, round((x - 640) * 0.42))),
                678,
                1350 if backwards == 1 else 1860,
            )
            if tilted and (backwards >= 2 or abs(x - 640) >= 115):
                runner.wait(0.35)
                runner.device.gesture(730, 448, 730, 271, 460)
                tilted = False
        elif kind == "near" and near >= 1 and not tilted:
            runner.report(State("battle_turn", "俯视确认奖励点方向", "wait"))
            runner.device.gesture(714, 219, 713, 478, 480)
            tilted = True
        elif kind == "rotate" or abs(x - 640) > 250:
            rotations += 1
            if rotations > 3:
                break
            runner.report(State("battle_turn", "转向奖励标记", "wait"))
            shift = n * 291 if kind == "rotate" else round((x - 640) * 0.21)
            runner.device.gesture(735, 309, 735 + shift, 309, 570)
        else:
            if kind == "bearing":
                bearings += 1
                if bearings > 5:
                    break
                duration = 1050
            elif kind == "near":
                near += 1
                if near > 5:
                    break
                duration = 900 if near <= 2 else 510
            else:
                stalls = stalls + 1 if n >= distance else 0
                if stalls >= 2:
                    break
                # A leading 1 can disappear in the glow. For a centred
                # marker only, confirm twice more and take one short step.
                if n > distance + 1:
                    if not (
                        not corrected
                        and distance < 10 <= n < 20
                        and 7 <= n - distance <= 10
                        and abs(x - 640) <= 150
                        and confirm_distance(runner, goal)
                    ):
                        break
                    corrected = True
                    runner.log(f"奖励距离 {distance} → {n} 米，复核后小步靠近")
                    duration = 480
                else:
                    duration = (
                        1650
                        if n >= 15
                        else 1850
                        if n >= 10
                        else 1100
                        if n >= 6
                        else 480
                    )
                distance = n
            runner.report(
                State(
                    "battle_walk",
                    "正在靠近奖励点",
                    "wait",
                    f"{n} 米" if n else "近距离",
                )
            )
            runner.wait(0)
            runner.device.gesture(
                225, 570, 225 + round((x - 640) * 0.17), 460, duration
            )
        steps += 1
        runner.wait(0.75)
    raise Manual("未能确认奖励位置，已停止移动，不会重开")
