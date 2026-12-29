"""Steer towards a verified reward and open only the world interaction."""

from __future__ import annotations

from . import screens as s
from .combat_nav_controls import world_motion
from .combat_read import read
from .combat_reward_view import (
    _background_changed,
    _minimap_shift,
    _pc_compass,
    _pc_pan_direction,
    _reward_minimap,
    _turn_background,
    clear_pc_field,
    field_reward_button,
    pc_reward_glow,
)
from .flow import Manual
from .pc_ultrawide import wide_field
from .probes import world_controls_absent
from .states import State, identify
from .ui_stability import near, observation_epoch

REWARD_POLL = 0.4
PC_AIM = 535


def _on_reward_arc(x, y, image=None):
    """The HUD ellipse widens with the field. Its vertical extent stays fixed."""
    wide = wide_field(image)
    # Measured horizontal radius at 720px height: 468 on standard, 608 on 1720-wide.
    radius = 468 if wide is None else wide.shape[1] * .354
    radius_squared = ((x - 640) / radius) ** 2 + ((y - 320) / 202) ** 2
    return .94 <= radius_squared <= 1.06


class RewardTurn:
    """Estimate camera response from successive confirmed positions, per approach."""

    def __init__(self):
        self.previous = None
        self.gain = 0.23
        self.reversals = 0
        self.turns = 0
        self.background = None
        self.compass = None
        self.rechecking = False
        self.recovered = False
        self.side_pans = 0
        self.rear_arc = False

    def adjust(self, x, y, *, aim=640, tolerance=9, image=None, max_turns=8):
        """None requests another stable pair without moving. Zero stops steering."""
        error = x - aim
        background = _turn_background(image)
        compass = _pc_compass(image) if aim == PC_AIM else None
        recovery = False
        self.rear_arc = False
        if self.previous:
            old, old_y, shift = self.previous
            on_arc = _on_reward_arc(old + aim, old_y, image) and _on_reward_arc(x, y, image)
            # A rear pin moves with the camera turn, a visible prize against
            # it. Require two distinct, confirmed positions on the wide arc.
            self.rear_arc = (aim == PC_AIM and wide_field(image) is not None
                             and on_arc and abs(error - old) > 9 and (error - old) * shift > 0)
            if near((old, old_y), (error, y), tolerance):
                if not self.rechecking:
                    self.rechecking = True
                    return None
                # A pin can linger at any point on the arc as the camera
                # passes the far side. Compare scenery across the swipe,
                # not between the two stationary verification frames.
                drift = abs(old) - abs(error) >= 2 and old_y - y >= 2
                pan = _pc_pan_direction(self.compass, compass) if aim == PC_AIM else 0
                if pan * shift < 0:
                    return 0
                moved = bool(pan) or _background_changed(
                    self.background, background, low_contrast=aim == PC_AIM
                )
                # The HUD ellipse is centred at 640 on both platforms. The
                # PC shoulder offset is only for aiming, never for edge tests.
                side_drift = abs(x - 640) >= 330 and self.turns >= 2 and drift
                # On the PC rooftop the pin stayed within 3 px for two
                # consecutive pans. Require new scenery for *each* pan.
                side_pan = (aim == PC_AIM and moved and not self.reversals
                            and min(abs(old + aim - 640), abs(x - 640)) >= 330)
                if error * old <= 0 or not on_arc or not (moved or side_drift):
                    return 0
                if self.recovered and not (side_pan and self.side_pans == 1):
                    return 0
                if side_pan:
                    self.side_pans += 1
                recovery = self.recovered = True
            elif error * old < 0:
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
        if self.turns >= max_turns or self.reversals >= 3:
            return 0
        amount = max(18, min(124, round(abs(error) * self.gain)))
        if recovery:
            amount = min(90, max(36, round(abs(shift) * 1.3)))
        shift = amount if error > 0 else -amount
        self.background = background
        self.compass = compass
        self.rechecking = False
        self.previous = error, y, shift
        self.turns += 1
        return shift

    def pc_amount(self, x, y, shift):
        # Off-screen pins move along the HUD ellipse. On the far side their
        # horizontal error first grows even when turning in the right direction.
        # Use the side-pin step until the marker leaves that arc. Keep small
        # corrections after a reversal or a nearly stationary pair.
        side = abs(x - 640) > 330 or (y > 160 and abs(x - 640) >= 150 and _on_reward_arc(x, y))
        if (not self.recovered or self.side_pans) and not self.reversals and (side or self.rear_arc):
            # A marker below the horizontal midpoint is still behind us.
            # Across the first two 4200-unit turns it moved only 39 px.
            if y >= 290 and abs(x - 640) >= 360:
                return 7600
            return 4200
        return min(3200, abs(shift) * 36)


def _same_waypoint(first, second, tolerance=9):
    return (
        first is not None
        and first[0] == second[0]
        and near(first[1:], second[1:], tolerance)
    )


def _stop_follow(reason):
    raise Manual(f"{reason}，已停止移动，不会重开")


def confirm_field_reward(runner, image, view, deadline, *, gap):
    """Observe one frame. True confirms a pair, False keeps searching, None defers."""
    search = runner.reward_search
    # An unclassified skill cut-in can hide the HUD for over five seconds.
    # A real pin or prompt can still be paired, but never turn on that frame.
    obscured = view.scene == "unknown" and (gap < 6 or not view.hits)
    # The PC mouse is only steered towards a verified pin during approach.
    goal = search.observe(runner, image, view, deadline, allow_turn=not (obscured or view.pc))
    if goal:
        label = "现场领取提示" if goal[0] == "arrived" else "历练奖励标记"
        runner.log(f"未读到最终击败数 · 已连续两帧确认{label} {goal[1:]}")
        return True
    # A bare PC world screen never starts a sweep. Only a real pin or F
    # prompt can arm the next check. Return to combat recovery on a miss.
    if (obscured or view.pc) and not search.last:
        return None
    return False


def _open_reward(runner, goal):
    """Only the world interaction may be retried, never the energy confirmation."""
    pc = getattr(runner.device, "is_pc", False) is True
    epoch = observation_epoch()
    origin = goal
    for attempt in range(2):
        runner.wait(0)
        if pc:
            runner.device.interact()
        else:
            runner.device.tap(*goal[1:])
        start = runner.clock()
        runner.wait(1.45)
        previous = None
        retry = not attempt
        while runner.clock() - start < 8:
            runner.wait(0.35)
            page = read(runner)
            state = runner.last_state
            weekly = s.GROUP_BY_NAME.get(runner.battle_name) == "cases"
            if state.key == ("weekly_claim" if weekly else "battle_claim"):
                return
            charge = s.unexpected_charge(page)
            button = None if charge else field_reward_button(page)
            if not button or page.pc != pc:
                # The field prompt itself has manual mode. It may briefly
                # remain under a fading offer, but a different offer is final.
                covered_prompt = charge and state.key == "battle_arrived" and page.pc == pc
                if (state.mode == "manual" and not covered_prompt) or page.guard:
                    raise Manual(state.summary + "，未提交领奖")
                # A partial offer can precede the full prompt. Once it starts
                # appearing, only wait for the complete offer.
                if charge or s.overlay(page) or s.energy(page):
                    retry = False
                previous = None
                continue
            # The free prompt can flicker back during the approach animation.
            # Require two fresh, matching field prompts after the first input.
            goal = ("arrived", *button.point)
            if (
                retry and observation_epoch() == epoch and 3 <= runner.clock() - start < 8
                and _same_waypoint(origin, goal)
                and _same_waypoint(previous, goal)
            ):
                runner.log("仍在奖励点，已复核两帧，仅重试一次打开领奖页")
                break
            previous = goal
        else:
            raise Manual("等待历练领奖确认页超时，未提交领取，不会重开")


class _GlowGuide:
    """Short PC approach while the real pin is absent. Never grants interaction."""

    def __init__(self):
        self.last = self.pan = self.terrain = None
        self.frames = self.moves = 0
        self.empty = self.sweeps = 0
        self.scenery = None

    def direction(self, image, view, *, searching):
        """None waits, zero requests one short step, otherwise pan by this amount."""
        if self.moves >= 14:
            return None
        hint = pc_reward_glow(image, view)
        self.frames = self.frames + 1 if hint and self.last and near(self.last, hint, 12) else int(bool(hint))
        self.last = hint
        # The reward can spawn behind the shoulder camera, with no edge pin.
        # Only search in place before the first approach, on a clear field.
        if searching and not hint and not self.moves and self.sweeps < 8 and clear_pc_field(view):
            self.empty += 1
            if self.empty >= (2 if self.sweeps else 4):
                scenery = _turn_background(image)
                if scenery is not None and (not self.sweeps or _background_changed(
                        self.scenery, scenery, low_contrast=True)):
                    self.empty = 0
                    self.sweeps += 1
                    self.scenery = scenery
                    # Eight 4200-unit pans covered about half the plaza on PC.
                    return 7600
            return None
        self.empty = 0
        # The usual pin often arrives within the first three world frames.
        if not hint or self.frames < (2 if self.moves else 4):
            return None
        self.frames = 0
        x, y = hint
        if self.pan:
            old, amount, compass, background = self.pan
            dx = x - old[0]
            # A world target moves against the pan. Reject fixed lights,
            # backward motion and an unrelated orbit at a different height.
            if dx * amount >= 0 or abs(dx) < 12 or abs(y - old[1]) > 40:
                return None
            pan = _pc_pan_direction(compass, _pc_compass(image), moving_target=True)
            if pan * amount < 0 or not (pan or _background_changed(
                    background, _turn_background(image), low_contrast=True)):
                return None
        elif self.terrain is not None and not _minimap_shift(self.terrain, _reward_minimap(image, pc=True)):
            return None
        self.moves += 1
        error = x - PC_AIM
        if abs(error) > 88:
            amount = max(-2100, min(2100, 8 * error))
            self.pan = hint, amount, _pc_compass(image), _turn_background(image)
            return amount
        self.pan = None
        self.terrain = _reward_minimap(image, pc=True)
        return 0


def follow_to_reward(runner, search):
    """Walk to a verified reward prompt without opening the offer."""
    pc = getattr(runner.device, "is_pc", False) is True
    deadline = runner.clock() + 100
    recheck = 0
    search.reset_pair()
    turn = RewardTurn()
    previous_step = None
    walk_map = None
    stalls = backwards = 0
    tilted = False
    steps = aim_turns = 0
    turn_limit = 16 if pc else 8
    probe = None
    first_heading = True
    glow = _GlowGuide() if pc and search.verified_win else None
    epoch = observation_epoch()
    while runner.clock() < deadline:
        runner.wait(0.06 if pc else REWARD_POLL)
        img = runner.device.screenshot()
        if epoch != observation_epoch():
            epoch = observation_epoch()
            search.reset_pair()
            turn = RewardTurn()
            probe = walk_map = previous_step = None
            first_heading = True
            glow = _GlowGuide() if glow and not glow.moves and not glow.sweeps else None
            stalls = recheck = 0
        # During the victory animation no overworld controls are available.
        # A partial check can only prolong waiting, never count as either of
        # the two full reads required for a movement or reward interaction.
        if (runner.clock() < recheck and world_controls_absent(runner.vision, img)
                and (pc or all(high - low < 12 for low, high in img.getextrema()))):
            search.reset_pair()
            if glow:
                glow.last = None
                glow.empty = 0
            continue
        recheck = 0
        view = runner.vision.read(img)
        turns = search.turns
        goal = search.observe(runner, img, view, deadline)
        if goal and glow:
            # A bright background can hide the pin again during the approach.
            # Require new orbit evidence and never resume a blind camera sweep.
            glow.last = glow.pan = glow.terrain = None
            glow.frames = glow.empty = 0
        elif glow and search.last:
            # One flickering pin takes priority for this frame only.
            glow.last = None
            glow.empty = 0
        elif glow and (angle := glow.direction(img, view, searching=not (steps or aim_turns))) is not None:
            runner.wait(0)
            if runner.clock() >= deadline:
                break
            if angle:
                if glow.last:
                    runner.log(f"奖励光环 {glow.last} · 转向 {angle:+d} 后复核")
                else:
                    runner.log(f"未见奖励标记 · 原地转动视角搜索 {glow.sweeps}/8")
                runner.device.turn(angle, 0, 400)
            else:
                runner.log(f"奖励光环 {glow.last} · W 试走 230 毫秒")
                runner.device.walk(0, -110, 230)
            runner.wait(.22)
            continue
        if search.turns != turns:
            turn = RewardTurn()
            walk_map = previous_step = None
            stalls = 0
        if not goal:
            if search.last:
                continue
            state = identify(view)
            if state.mode == "manual" and state.key not in (
                "battle_goal",
                "battle_hud",
            ):
                raise Manual(state.summary + "，未继续寻路")
            if state.key in {
                "unknown",
                "battle_hud",
                "battle_goal",
            } and not view.single("menu"):
                recheck = runner.clock() + 0.8
            runner.report(State("battle_search", "正在寻找历练奖励标记", "wait"))
            continue
        kind, x, y = goal
        runner.wait(0)
        if runner.clock() >= deadline:
            break
        if kind == "arrived":
            runner.report(State("battle_arrived", "已到达历练奖励点", "manual", hint="尚未领取"))
            return goal
        # The last allowed step can itself bring up the interaction.
        if steps >= 18:
            _stop_follow("奖励寻路达到步数上限")
        # PC exploration uses a shoulder camera. Android steers the virtual
        # joystick relative to the centre of the screen.
        aim = PC_AIM if pc else 640
        # A rear pin can project to exactly the shoulder aim on the top
        # arc. Turn in place before the *first* step. On a left pan a
        # front pin moves right, whereas a rear pin follows the pan left.
        if pc and kind == "pin" and (first_heading or probe is not None):
            top = y <= 138 and _on_reward_arc(x, y, img) and abs(x - aim) <= 88
            if top and (probe is None or x - probe < 12):
                if aim_turns >= 2 or (probe is not None and abs(x - probe) < 12):
                    _stop_follow("顶部奖励标记方向未核实")
                probe = x
                runner.report(State("battle_turn", "原地核实顶部奖励标记方向", "wait"))
                runner.log(f"奖励标记 ({x}, {y}) · 原地左转核实前后方向")
                runner.device.turn(-2100, 0, 400)
                aim_turns += 1
                runner.wait(.18)
                continue
            probe = None
        first_heading = False
        if kind == "pin" and abs(x - aim) > (88 if pc else 180):
            # Turning is not a walking step. A PC approach with a rear
            # pin took five pans and fifteen verified steps in one arena.
            if aim_turns >= turn_limit:
                _stop_follow("奖励寻路达到转向上限")
            previous_step = None
            walk_map = None
            stalls = 0
            recovered, pans = turn.recovered, turn.side_pans
            shift = turn.adjust(
                x, y, aim=aim, tolerance=3 if pc else 9, image=img,
                max_turns=turn_limit,
            )
            if shift is None:
                runner.log(f"奖励标记 ({x}, {y}) · 位置变化较小，停步复核两帧")
                continue
            if not shift:
                _stop_follow(f"无法对准奖励标记 ({x}, {y})")
            if turn.recovered and (not recovered or turn.side_pans != pans):
                runner.log(f"奖励标记 ({x}, {y}) 贴边 · 已复核转向变化，同向修正一次")
            runner.report(State("battle_turn", "转向奖励标记", "wait"))
            aim_turns += 1
            if pc:
                amount = turn.pc_amount(x, y, shift)
                runner.log(f"奖励标记 ({x}, {y}) · 鼠标转向 {amount if shift > 0 else -amount:+d}")
                runner.device.turn(amount if shift > 0 else -amount, 0, 400)
            else:
                runner.log(f"奖励标记 ({x}, {y}) · 视角横移 {shift:+d} 像素")
                world_motion(runner.device, 735, 309, 735 + shift, 309, 300 + abs(shift))
            runner.wait(.18 if pc else .65)
            continue
        # A pin clamped to the HUD can stay fixed for several real steps.
        # Compare only across a forward input, never across a camera gesture.
        turn = RewardTurn()
        current_map = _reward_minimap(img, pc=pc) if kind == "pin" else None
        stalled = _same_waypoint(previous_step, goal, tolerance=3)
        if stalled and (shift := _minimap_shift(walk_map, current_map)):
            runner.log(f"奖励标记 ({x}, {y}) 位置未变 · 小地图位移 {shift} · 继续靠近")
            stalled = False
        # On PC a short step can move terrain by less than one pixel.
        # Keep the baseline for the second check, never for steering.
        if not pc or not stalled:
            walk_map = None
        stalls = stalls + 1 if stalled else 0
        if stalls >= 2:
            _stop_follow(f"奖励标记 ({x}, {y}) 连续未移动")
        previous_step = goal
        if kind == "behind":
            backwards += 1
            if backwards > 3:
                _stop_follow("奖励标记仍在身后")
            runner.report(State("battle_turn", "奖励标记在身后，小步调整", "wait"))
            dx = max(-116, min(116, round((x - 640) * 0.42)))
            world_motion(runner.device, 225, 570, 225 + dx, 678, 280 if pc else 360)
            steps += 1
        elif stalls and y <= 138 and not tilted and not pc:
            # The top-edge pin can be clamped. Change the view once instead
            # of walking blindly. Reconfirm the pin before the next step.
            runner.report(State("battle_turn", "俯视确认奖励点方向", "wait"))
            world_motion(runner.device, 714, 219, 713, 478, 480)
            tilted = True
        else:
            runner.report(State("battle_walk", "跟随奖励标记", "wait"))
            runner.wait(0)
            if walk_map is None:
                walk_map = current_map
            dx = round((x - aim) * 0.17)
            # A pin against the top of the HUD needs a finer correction.
            if pc:
                duration = 230 if y <= 138 else 430
                runner.log(f"奖励标记 ({x}, {y}) · W 前进 {duration} 毫秒")
            else:
                duration = 480 if y <= 138 else 780
                if y <= 138 and (backwards or (steps >= 5 and abs(x - aim) < 40)):
                    duration = 320
                runner.log(f"奖励标记 ({x}, {y}) · 摇杆偏移 {dx:+d} · 前进 {duration} 毫秒")
            world_motion(runner.device, 225, 570, 225 + dx, 460, duration)
            steps += 1
        runner.wait(.22 if pc else .75)
    _stop_follow("奖励寻路达到步数上限" if steps >= 18 else "等待奖励标记超时")
