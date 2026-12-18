"""Select and revalidate a planned stage, navigate to its gate and follow its reward."""

from __future__ import annotations

import re

from . import screens as s
from .combat import line, read
from .dungeons import GROUP_BY_NAME, GROUPS, card_controls, catalogue, energy_cost
from .flow import GUIDE_PAGES, Manual
from .probes import world_controls_absent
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
            if which is open_gate and getattr(runner.device, "is_pc", False) is True:
                runner.device.interact()
            else:
                runner.device.tap(*b.point)
            runner.log(("已按 F " if which is open_gate and view.pc else "已点击") + label)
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
    cx, cy, bx, by = card_controls(view, GROUPS[group]["layout"], x, y)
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
        if getattr(view, "pc", False):
            from .pc_hud import interaction

            return interaction(view, "开启历练")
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


def world_motion(device, x, y, xx, yy, ms):
    """Only called after two matching world observations, never for UI scrolling."""
    if getattr(device, "is_pc", False) is not True:
        device.gesture(x, y, xx, yy, ms)
    elif (x, y) == (225, 570):
        device.walk(xx - x, yy - y, ms)
    else:
        device.turn(xx - x, yy - y, ms)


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
        world_motion(runner.device, 225, 570, *steps[key])
        allowed = {"near"} if key == "far" else set()
        runner.wait(0.7)
    raise Manual("沙漏位置未按预期变化，已停止移动")


def local_stage(runner, view, target):
    """Stay at the last cleared gate. Never dispatch a repeat to the map."""
    from .route import seek_gate

    if view.scene in GUIDE_PAGES:
        runner.return_home(view)
        view = wait_for(runner, {"home", "menu"}, 8)
    if view.scene == "home" and view.in_menu and view.pc:
        fresh = read(runner)
        if not fresh.pc or not fresh.in_menu or s.overlay(fresh):
            raise Manual("PC 菜单已变化，未按 Esc")
        runner.device.back()
        view = wait_for(runner, {"home"}, 10)
    elif view.scene == "home" and view.in_menu:

        def menu_close(page):
            button = page.single("close")
            if (
                identify(page).key == "menu"
                and page.in_menu
                and not s.overlay(page)
                and button
                and abs(button.point[0] - 1185) <= 12
                and abs(button.point[1] - 42) <= 10
            ):
                return button

        if not menu_close(view):
            view = wait_for(runner, {"menu"}, 6, check=menu_close)
        stable_tap(runner, view, menu_close, "关闭游戏菜单")
        view = wait_for(runner, {"home"}, 10)
    if view.scene == "home":
        view = seek_gate(runner, target)
    if view.scene != "battle_stage" or s.stage_name(view) != target:
        raise Manual(f"未核实原地「{target}」入口，未重新传送")
    runner.log(f"同关连刷 · 沿用「{target}」入口")
    return view


def locate(runner, tier=0, *, settings=None):
    from .route import landmark, seek_gate

    target = runner.battle_name
    view = read(runner)
    if getattr(runner, "repeat_stage", False):
        view = local_stage(runner, view, target)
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
                    107 if page.pc else 173,
                    s.tier_row(target, level, pc=page.pc),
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
            and abs(close.point[0] - (1230 if view.pc else 1185)) <= 12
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
            folder = "templates-pc" if getattr(vision, "pc", False) else "templates"
            path = USER / folder / "battle_prize.png"
            with Image.open(path) as source:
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


def _pc_prize_core(vision, image, x, y, w, h):
    """A clamped side marker can overlap the bright text of a tracked quest."""
    import numpy as np
    from PIL import Image

    from .vision import USER

    if getattr(vision, "pc", False) is not True or (w, h) != (28, 22):
        return False
    try:
        with Image.open(USER / "templates-pc" / "battle_prize.png") as source:
            if source.size != (w, h):
                return False
            ref = np.asarray(source.convert("L"))[3:-3, 3:-3]
    except OSError:
        return False
    crop = image.crop((x + 3, y + 3, x + w - 3, y + h - 3))
    live = np.asarray(crop.convert("L"))
    return bool(
        (ref > 191).sum() >= 100 and (ref < 80).sum() >= 80
        and (live[ref > 191] > 165).mean() > .82
        and (live[ref < 80] < 117).mean() > .70
        and np.corrcoef(ref.ravel(), live.ravel())[0, 1] > .78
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
        or (m.score >= 0.70 and _pc_prize_core(vision, image, *m.box))
    ]
    if len(viable) == 1:
        x, y, w, h = viable[0].box
        return x + w // 2, y + h // 2


def waypoint(vision, img, view):
    if getattr(view, "pc", False):
        from .pc_hud import interaction

        button = interaction(view, "领取奖励")
    else:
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
    offset = x - s.BASE[0] // 2
    if 505 <= y <= 574 and abs(offset) <= 330:
        return ("behind", x, y, 0)
    # A side indicator is clamped to the edge of the field. It can move
    # vertically while the camera turns, even when its x hardly changes.
    if abs(offset) > 340 and y < 505:
        return ("turn", x, y, 1 if offset > 0 else -1)
    if y < 505:
        gap = 20 if view.pc else 26
        hit = s.at(view, r"\d{1,2}m", x, y + gap, 12, 9, 0.80)
        text = hit.text if hit else line(vision, img, (x - 24, y + gap - 10, x + 24, y + gap + 12))
        if re.fullmatch(r"[1-9]\d?m", text) and int(text[:-1]) <= 30:
            return ("walk", x, y, int(text[:-1]))
        if y <= 128 and abs(offset) <= 210:
            return ("near", x, y, 0)
        if y <= 250:
            return ("bearing", x, y, 0)
        if abs(offset) > 180:
            return ("turn", x, y, 1 if offset > 0 else -1)
    return None


class RewardTurn:
    """Estimate camera response from successive confirmed positions, per approach."""

    def __init__(self):
        self.previous = None
        self.gain = 0.23
        self.reversals = 0
        self.turns = 0

    def adjust(self, x, y, *, tolerance=9):
        error = x - s.BASE[0] // 2
        if self.previous:
            old, old_y, shift = self.previous
            if abs(old - error) <= tolerance and abs(old_y - y) <= tolerance:
                # A frozen frame is not evidence that the camera moved.
                return 0
            if error * old < 0:
                self.reversals += 1
                self.gain = min(self.gain * 0.55, abs(shift / (old - error)) * 0.7)
            elif abs(error) < abs(old) - 9:
                # The pin has moved towards centre. Aim part-way there to
                # account for perspective and changes in camera sensitivity.
                self.gain = min(0.34, abs(shift / (old - error)) * 0.7)
            elif abs(error) > abs(old) + 9:
                self.gain *= 0.65
            else:
                # The direction arrow is still pinned to a side, but its
                # vertical movement confirms that the last turn registered.
                self.gain = min(0.34, self.gain * 1.15)
        if self.turns >= 8 or self.reversals >= 3:
            return 0
        amount = max(18, min(124, round(abs(error) * self.gain)))
        shift = amount if error > 0 else -amount
        self.previous = error, y, shift
        self.turns += 1
        return shift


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
    pc = getattr(runner.device, "is_pc", False) is True
    deadline = runner.clock() + 100
    recheck = 0
    last = None
    turn = RewardTurn()
    near = stalls = 0
    bearings = 0
    tilted = False
    corrected = False
    backwards = 0
    distance = 31
    steps = 0
    while runner.clock() < deadline and steps < 18:
        runner.wait(0.22)
        img = runner.device.screenshot()
        # During the victory animation no overworld controls are available.
        # A partial check can only prolong waiting, never count as either of
        # the two full reads required for a movement or reward interaction.
        if runner.clock() < recheck and world_controls_absent(runner.vision, img):
            continue
        recheck = 0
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
            if state.key in {
                "unknown",
                "battle_hud",
                "battle_goal",
            } and not view.single("menu"):
                recheck = runner.clock() + 0.8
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
            if getattr(runner.device, "is_pc", False) is True:
                runner.device.interact()
            else:
                runner.device.tap(x, y)
            runner.wait(1.45)
            wait_for(runner, {"battle_claim"}, 8)
            return
        # In PC exploration the character is left of centre. As the pin
        # approaches the player, aim closer to the shoulder and take short steps.
        aim = 535 if pc and kind in ("walk", "near", "bearing") else 640
        if kind == "turn" or (kind != "behind" and abs(x - aim) > (88 if pc else 180)):
            shift = turn.adjust(x + 640 - aim, y, tolerance=3 if pc else 9)
            if not shift:
                runner.log(f"奖励标记 ({x}, {y}) 未能继续对准，停止转动视角")
                break
            runner.report(State("battle_turn", "转向奖励标记", "wait"))
            if pc:
                # Relative mouse units differ from a finger drag. The side pin
                # stays clamped until the target enters the field of view.
                amount = 4200 if abs(x - 640) > 330 else min(3200, abs(shift) * 36)
                runner.log(f"奖励标记 ({x}, {y}) · 鼠标转向")
                runner.device.turn(amount if shift > 0 else -amount, 0, 560)
            else:
                runner.log(f"奖励标记 ({x}, {y}) · 视角横移 {shift:+d} 像素")
                world_motion(runner.device, 735, 309, 735 + shift, 309, 300 + abs(shift))
            steps += 1
            runner.wait(0.65)
            continue
        # Walking changes the projection independently of camera sensitivity.
        turn = RewardTurn()
        if kind == "behind":
            backwards += 1
            if backwards > 3:
                break
            runner.report(State("battle_turn", "奖励标记在身后，调整方向", "wait"))
            world_motion(
                runner.device,
                225,
                570,
                225 + max(-116, min(116, round((x - 640) * 0.42))),
                678,
                1350 if backwards == 1 else 1860,
            )
            if tilted and (backwards >= 2 or abs(x - 640) >= 115):
                runner.wait(0.35)
                world_motion(runner.device, 730, 448, 730, 271, 460)
                tilted = False
        elif kind == "near" and near >= 1 and not tilted and not pc:
            runner.report(State("battle_turn", "俯视确认奖励点方向", "wait"))
            world_motion(runner.device, 714, 219, 713, 478, 480)
            tilted = True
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
            dx = round((x - aim) * 0.17)
            if pc:
                duration = max(190, min(1150, 95 * (n - 2))) if n else 320
                runner.log(f"奖励标记 ({x}, {y}) · W 前进 {duration} 毫秒")
            else:
                runner.log(f"奖励标记 ({x}, {y}) · 摇杆偏移 {dx:+d} · 前进 {duration} 毫秒")
            world_motion(runner.device, 225, 570, 225 + dx, 460, duration)
        steps += 1
        runner.wait(0.75)
    raise Manual("未能确认奖励位置，已停止移动，不会重开")
