"""Approach a nearby training gate, then check its difficulty page."""

from . import screens as s
from .dungeons import GROUP_BY_NAME, GROUP_LABELS, GROUPS
from .flow import Manual
from .states import State, identify
from .ui_stability import near, stable_pair


def landmark(view, name):
    """Android uses the floating label only for steering, never for identity."""
    if not view.pc:
        if view.in_menu or not view.single("menu") or s.overlay(view):
            return None
        positions = [
            (x, y - 22) for h in view.hits
            if not h.icon and h.text in GROUP_LABELS and h.score >= .82
            for x, y in [h.point]
            if (300 <= x < 1040 and 77 <= y < 417) or (420 <= x <= 690 and 42 <= y < 77)
        ]
        return positions[0] if len(positions) == 1 else None

    group = GROUPS[GROUP_BY_NAME[name]]["label"]
    matches = [
        h
        for h in view.hits
        if not h.icon
        and h.text == name
        and h.score >= 0.82
        and 300 <= h.point[0] < 1040 and 55 <= h.point[1] < 395
        and s.at(view, group, h.point[0], h.point[1] + 22, 22, 8, 0.82)
    ]
    return matches[0].point if len(matches) == 1 else None


def reveal_clock(runner, arrival, name):
    """A tall clock can clip its name at the top immediately after fast travel."""
    if (
        getattr(runner.device, "is_pc", False) is not True
        or not arrival.pc
        or name != "乱党的骚动"
        or identify(arrival).key != "home"
        or not arrival.single("menu")
        or s.overlay(arrival) or s.unexpected_charge(arrival)
        or any(
            h.text in ("开启历练", "对话", "领取奖励", "F")
            or (h.text in GROUP_BY_NAME and h.text != name)
            for h in arrival.hits
        )
        or not s.at(arrival, "行装整顿", 540, 21, 20, 8, .94)
    ):
        return
    runner.log("入口名称被画面上沿截断，抬高视角核实")
    runner.wait(0)
    runner.device.turn(0, -2600, 360)
    runner.wait(.7)


def _lit_gate(image, *, pc=False):
    """Locate the tall blue-white glow in front of a fast-travel landing."""
    if getattr(image, "size", None) != s.BASE or not hasattr(image, "crop"):
        return None
    import numpy as np

    # Ignore the minimap, side controls and the ground. A sky patch or a
    # horizontal reward glow doesn't span a narrow, tall column of the HUD.
    rgb = np.asarray(image.crop((390, 35, 710, 470)).convert("RGB"), dtype=np.int16)
    r, g, b = rgb.transpose(2, 0, 1)
    glow = (b >= 240) & (r > 165) & (g >= 187) & (b >= r + 4)
    # Daylight thins the two vertical edges on PC. The group caption
    # independently confirms this is a gate before using the lower count.
    rows = np.flatnonzero(glow.sum(axis=1) > (12 if pc else 20))
    cols = np.flatnonzero(glow.sum(axis=0) > 30)
    if (not 60 <= len(cols) <= 195 or len(rows) < max(150, 1.4 * len(cols))
            or cols[-1] - cols[0] > 220 or np.count_nonzero(glow) < 6500):
        return None
    return 390 + int(np.median(cols)), 35 + int(np.percentile(rows, 5))


def pc_gate_caption(view, image):
    """Recognize the world layout, never infer which stage was selected."""
    labels = [h for h in view.hits if not h.icon and h.text in GROUP_LABELS and h.score >= .90
              and 390 <= h.point[0] <= 710 and 15 <= h.point[1] <= 160]
    if len(labels) == 1 and (gate := _lit_gate(image, pc=True)):
        x, y = labels[0].point
        if abs(gate[0] - x) <= 42 and -12 <= gate[1] - y <= 95:
            return labels[0]


def _pc_arrival(runner, name):
    """The verified map travel faces the entrance. Check identity on the tier page."""
    from .combat import read
    from .combat_nav import open_gate, wait_for

    in_range = False

    def observe(_):
        nonlocal in_range
        view = read(runner)
        if (not view.pc or view.size != s.BASE or view.in_menu or s.overlay(view)
                or s.unexpected_charge(view)
                or any(h.text in ("对话", "领取奖励", "咖啡工坊", "解锁训练") for h in view.hits)):
            raise Manual("入口附近画面或交互变化，已停止移动")
        if view.dark or view.transition:
            return None
        if any(h.text in GROUP_BY_NAME and h.text != name and h.score >= .90
               and 300 <= h.point[0] <= 1040 and h.point[1] < 395 for h in view.hits):
            raise Manual("落地点副本与目标不符，已停止移动")
        if any(h.text == "开启历练" or h.text == "F" and 575 < h.point[0] < 690
               and 310 < h.point[1] < 435 for h in view.hits):
            in_range = True
        if view.scene == "unknown":
            return None
        if identify(view).key != "home" or not view.single("menu"):
            raise Manual("已离开传送落地点，停止移动")
        gate = open_gate(view)
        if gate:
            in_range = True
            return "gate", gate.point
        if not in_range:
            return "walk", view.single("menu").point

    for step in range(5):
        pair = stable_pair(runner.wait, observe,
                           lambda a, b: a[0] == b[0] and near(a[1], b[1], 8))
        if not pair:
            break
        runner.wait(0)
        if pair[1][0] == "gate":
            runner.device.interact()
            runner.log("已按 F 开启历练，等待核对副本")
            return wait_for(runner, {"battle_stage"}, 22)
        if step == 4:
            break
        runner.log(f"传送后靠近历练入口 · 第 {step + 1} 步")
        runner.device.walk(0, -132, 440)
        runner.wait(.8)
    raise Manual(f"未确认「{name}」入口，已停止移动")


def seek_gate(runner, name, *, after_travel=False):
    from .combat import read
    from .combat_nav import (
        open_gate,
        open_local_gate,
        stable_tap,
        wait_for,
        world_motion,
    )

    # Only travel_to supplies this context, after verifying the named map
    # action twice. A local approach or repeat needs a visible entrance.
    if after_travel and getattr(runner.device, "is_pc", False) is True:
        return _pc_arrival(runner, name)
    previous = None
    landing = after_travel
    clear_frames = 0
    steps = 0
    raised_camera = False
    deadline = runner.clock() + 28
    while runner.clock() < deadline:
        runner.wait(0.25)
        image = runner.device.screenshot()
        view = read(runner, image)
        if s.unexpected_charge(view):
            raise Manual("入口附近出现额外消耗或确认提示，已停止移动")
        if (identify(view).key != "home" or s.overlay(view) or not view.single("menu")
                or view.size != s.BASE or view.guard or view.dark or view.transition):
            if runner.last_state.mode == "manual":
                raise Manual(runner.last_state.summary + "，已停止移动")
            previous = None
            clear_frames = 0
            continue
        if not view.pc and any(h.text in ("对话", "领取奖励", "咖啡工坊", "解锁训练") for h in view.hits):
            raise Manual("入口附近有其他交互，已停止移动")
        # A partial Android prompt already puts the avatar within reach.
        # Stay put until the same control is readable twice, as on PC.
        if open_gate(view) or (not view.pc and any(h.text == "开启历练" for h in view.hits)):
            if not after_travel and not view.pc and not getattr(runner, "repeat_stage", False):
                return open_local_gate(runner, view, name)
            stable_tap(runner, view, open_gate, "开启历练")
            return wait_for(runner, {"battle_stage"}, 22)
        if view.pc and s.at(view, "开启历练", 732, 375, 20, 12, .80):
            # The prompt already puts us within range, even when a quest
            # marker obscures the key. Wait in place for a verifiable F.
            previous = None
            continue
        if steps >= (8 if after_travel and not view.pc else 4):
            break
        point = landmark(view, name)
        if not point and after_travel and not view.pc:
            point = _lit_gate(image)
        if not point:
            previous = None
            # Android lands facing the selected gate. The label can be above
            # the screen. Take at most two short steps, checking the prompt
            # after each one. Never resume this fallback after tracking a label.
            if landing and not view.pc and steps < 2:
                clear_frames += 1
                if clear_frames >= 2:
                    runner.report(State("battle_gate", f"沿用传送目标「{name}」，向前靠近入口", "wait"))
                    runner.wait(0)
                    world_motion(runner.device, 225, 570, 225, 438, 440)
                    steps += 1
                    clear_frames = 0
                    runner.wait(.8)
                continue
            clear_frames = 0
            if steps and (not after_travel or view.pc):
                break
            continue
        clear_frames = 0
        if not previous or not near(point, previous, 12):
            previous = point
            continue
        landing = False
        x, y = point
        if not view.pc and not after_travel and not raised_camera and 420 <= x <= 690 and y < 65:
            # Reframe a verified high gate before another step clips the name.
            # A camera-only gesture cannot authorize a subsequent movement.
            runner.log("历练门牌贴近画面上沿，抬高视角后重新核实")
            runner.wait(0)
            world_motion(runner.device, 714, 219, 714, 144, 360)
            raised_camera = True
            previous = None
            runner.wait(.7)
            continue
        deadline = runner.clock() + 18
        steps += 1
        runner.report(State("battle_gate", "正在靠近历练入口", "wait"))
        runner.wait(0)
        # Recheck the interaction prompt and the named landmark after each step.
        duration = 1180 if y >= 156 else 660
        if view.pc:
            # The tall equipment clock scrolls its name off the top just
            # before F appears. Keep its original first step at that distance.
            clock = GROUP_BY_NAME[name] == "equipment" and y < 156 and steps == 1
            duration = 660 if clock else 440
        elif y < 55 and not after_travel:
            # The top-edge label is already close. Avoid a full stride.
            duration = 260
        elif after_travel:
            # The landing HUD may be close to the gate already. Take finer
            # steps for higher (nearer) labels and recheck after each step.
            duration = 440 if y < 190 else 660
        world_motion(
            runner.device,
            225,
            570,
            225 + max(-88, min(88, round((x - 553) * 0.26))),
            438,
            duration,
        )
        previous = None
        runner.wait(0.8)
    raise Manual(f"未确认「{name}」入口，请靠近沙漏或打开难度页后运行")
