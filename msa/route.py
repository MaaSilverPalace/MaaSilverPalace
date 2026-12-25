"""A short approach only while the named gate is already visible."""

from . import screens as s
from .dungeons import GROUP_BY_NAME, GROUPS
from .flow import Manual
from .states import State, identify


def landmark(view, name):
    """The name and the category must belong to one floating gate label."""
    group = GROUPS[GROUP_BY_NAME[name]]["label"]

    def in_world(hit):
        x, y = hit.point
        if 300 <= x < 1040 and 55 <= y < 395:
            return True
        # Android tall gates rise into the clear middle of the top edge as
        # we approach. The name must still fit in full above its category.
        return not view.pc and 420 <= x <= 690 and 20 <= y < 55 and hit.box[1] >= 4

    matches = [
        h
        for h in view.hits
        if not h.icon
        and h.text == name
        and h.score >= 0.82
        and in_world(h)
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
        or s.overlay(arrival)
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


def seek_gate(runner, name, *, after_travel=False):
    from .combat import read
    from .combat_nav import open_gate, stable_tap, wait_for, world_motion

    # After direct travel the label may appear slightly later than the HUD.
    # Never walk on a stale label or search the world by moving blindly.
    previous = None
    steps = 0
    raised_camera = False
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
        if steps >= (8 if after_travel and not view.pc else 4):
            break
        point = landmark(view, name)
        if not point:
            if steps and (view.pc or not after_travel) and any(h.text == name for h in view.hits):
                # Keep the strict early stop for a manual approach or PC.
                break
            previous = None
            # On Android after travel, the name and category can disappear on
            # different frames. Wait in place for the prompt or a complete label.
            continue
        if not previous or max(abs(a - b) for a, b in zip(point, previous)) > 12:
            previous = point
            continue
        x, y = point
        if not view.pc and not raised_camera and 420 <= x <= 690 and y < 65:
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
        runner.report(State("battle_gate", f"正在靠近{name}沙漏", "wait"))
        runner.wait(0)
        # Recheck the interaction prompt and the named landmark after each step.
        duration = 1180 if y >= 156 else 660
        if view.pc:
            # The tall equipment clock scrolls its name off the top just
            # before F appears. Keep its original first step at that distance.
            clock = GROUP_BY_NAME[name] == "equipment" and y < 156 and steps == 1
            duration = 660 if clock else 440
        elif y < 55:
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
