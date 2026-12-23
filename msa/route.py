"""A short approach only while the named gate is already visible."""

from . import screens as s
from .dungeons import GROUP_BY_NAME, GROUPS
from .flow import Manual
from .states import State, identify


def landmark(view, name):
    """The name and the category must belong to one floating gate label."""
    group = GROUPS[GROUP_BY_NAME[name]]["label"]
    matches = [
        h
        for h in view.hits
        if not h.icon
        and h.text == name
        and h.score >= 0.82
        and 300 <= h.point[0] < 1040
        and 55 <= h.point[1] < 395
        and s.at(view, group, h.point[0], h.point[1] + 22, 22, 8, 0.82)
    ]
    return matches[0].point if len(matches) == 1 else None


def reveal_clock(runner, arrival, name):
    """A tall clock can clip its name at the top immediately after fast travel."""
    from .combat import read

    def clipped(v):
        if (not v.pc or identify(v).key != "home" or not v.single("menu") or s.overlay(v)
                or any(h.text in ("开启历练", "对话", "领取奖励", "F")
                       or h.text in GROUP_BY_NAME and h.text != name for h in v.hits)):
            return None
        return s.at(v, "行装整顿", 540, 21, 20, 8, .94)

    if (getattr(runner.device, "is_pc", False) is not True
            or name != "乱党的骚动" or not (first := clipped(arrival))):
        return
    runner.wait(.3)
    second = clipped(read(runner))
    if not second or max(abs(a - b) for a, b in zip(first.point, second.point)) > 6:
        return
    # A partial label can justify one upward tilt only. Walking still needs
    # two complete observations of the requested name and its category.
    runner.log("入口名称被画面上沿截断，抬高视角核实")
    runner.wait(0)
    runner.device.turn(0, -2600, 360)
    runner.wait(.7)


def seek_gate(runner, name):
    from .combat import read
    from .combat_nav import open_gate, stable_tap, wait_for, world_motion

    # After direct travel the label may appear slightly later than the HUD.
    # No tracking pins, camera sweeps or detours. Never walk on a stale label.
    previous = None
    steps = 0
    deadline = runner.clock() + 28
    while runner.clock() < deadline:
        runner.wait(0.25)
        view = read(runner)
        if identify(view).key != "home" or s.overlay(view) or not view.single("menu"):
            if runner.last_state.mode == "manual":
                raise Manual(runner.last_state.summary + "，已停止移动")
            previous = None
            continue
        if open_gate(view):
            stable_tap(runner, view, open_gate, "开启历练")
            return wait_for(runner, {"battle_stage"}, 22)
        if view.pc and s.at(view, "开启历练", 732, 375, 20, 12, .80):
            # The prompt already puts us within range, even when a quest
            # marker obscures the key. Wait in place for a verifiable F.
            previous = None
            continue
        if steps >= 4:
            break
        point = landmark(view, name)
        if not point:
            if steps and any(h.text == name for h in view.hits):
                # The name is visible but the category is inconsistent.
                break
            previous = None
            # The floating name slides behind the minimap before the
            # interaction prompt appears. Wait in place for the new HUD.
            continue
        if not previous or max(abs(a - b) for a, b in zip(point, previous)) > 12:
            previous = point
            continue
        x, y = point
        if not steps:
            deadline = runner.clock() + 18
        steps += 1
        runner.report(State("battle_gate", f"正在靠近{name}沙漏", "wait"))
        runner.wait(0)
        # A full keyboard stride can pass through the interaction radius.
        # Recheck the F prompt and the named landmark after each short step.
        duration = 1180 if y >= 156 else 660
        if view.pc:
            # The tall equipment clock scrolls its name off the top just
            # before F appears. Keep its original first step at that distance.
            clock = GROUP_BY_NAME[name] == "equipment" and y < 156 and steps == 1
            duration = 660 if clock else 440
        world_motion(
            runner.device,
            225,
            570,
            225 + max(-88, min(88, round((x - 553) * 0.26))),
            438,
            duration,
        )
        previous = None
        runner.wait(1.15)
    raise Manual(f"未确认「{name}」入口，请靠近沙漏或打开难度页后运行")
