"""PC case rewards in the completed arena. No spending inputs live here."""

import re

from . import pc_hud, screens
from .flow import Manual
from .states import State, identify
from .ui_stability import observation_epoch

ORB_STAGE = "永恒与瞬息"
FURNACE = "告别与焚毁"
ORB_STAGES = (ORB_STAGE, FURNACE)


def result_exit(view):
    """A weekly result without a repeat option still needs a unique free exit."""
    if (
        not view.pc or view.guard or view.transition or view.dark
        or not screens.at(view, "获得", 639, 189)
        or any(
            re.search(
                "取消|是否|支付|购买|补充|领取|重试|再来|双倍|失败|复苏|消耗|晶体|稳定剂|付费|不足|充值|精力|花费",
                h.text,
            )
            for h in view.hits if not h.icon
        )
    ):
        return None
    # The amounts and order vary by case and tier. Require two distinct
    # quantity labels on the five-card row before accepting a lone 确认.
    if any("确认" in h.text for h in view.hits):
        button = screens.at(view, "确认", 640, 658, 12, 7, .96)
        if (
            not button or not screens.at(view, "历练成功", 639, 159, 23, 10, .84)
            or sum(screens.at(view, r"[1-9]\d{2,5}", x, 454, 16, 9, .90) is not None
                   for x in (437, 535, 633, 731, 830)) < 2
            or any(
                "确认" in h.text or "退出" in h.text or 490 < h.point[1] < 688
                for h in view.hits if h is not button and not h.icon
            )
        ):
            return None
        return button
    if (not screens.at(view, "历练成功", 639, 159, 23, 10, .90)
            or sum(h.text == "退出历练" for h in view.hits) != 1):
        return None
    return (screens.at(view, "退出历练", 640, 658, 16, 8, .96)
            or screens.at(view, "退出历练", 469, 658, 16, 8, .96))


def returned_balance(view, row):
    """Evidence of a direct return with both the expected debit and quota change."""
    from .energy import balance

    before = row["before"]
    name = row["task"]["name"].rpartition("·")[0]
    if (not view.pc or view.scene != "battle_stage" or screens.overlay(view)
            or view.transition or name not in ORB_STAGES or screens.stage_name(view) != name
            or not screens.entrance(view, screens.tier(view), name)
            or before.get("cost") != 60 or before.get("weekly") not in (1, 2, 3)
            or screens.weekly_left(view) != before["weekly"] - 1):
        return None
    have = screens.energy(view)
    if have and balance(before["have"]) - balance(have) in (59, 60):
        return have, before["weekly"] - 1
    return None


def orb(image):
    """Find the white core, blue-white wings and vertical shaft of a luminous orb."""
    import numpy as np
    from PIL import Image, ImageFilter

    if image.size != screens.BASE:
        return None
    rgb = np.asarray(image.convert("RGB"))
    light = rgb.min(axis=2)
    field = Image.fromarray(light)
    core = np.asarray(field.filter(ImageFilter.BoxBlur(4)))
    halo = np.asarray(field.filter(ImageFilter.BoxBlur(25)))
    score = core.astype(np.int16) + halo
    # Exclude the objective, team portraits, health bar and the screen edges.
    score[:103] = score[510:] = 0
    score[:, :100] = score[:, 1180:] = 0
    score[:211, :205] = 0
    matches = []
    for _ in range(5):
        y, x = map(int, np.unravel_index(score.argmax(), score.shape))
        if score[y, x] < 386:
            break
        score[y - 77:y + 78, x - 98:x + 99] = 0
        if core[y, x] < 233 or halo[y, x] < 148:
            continue
        # A finishing attack can have an equally bright core in a red flame.
        glow = rgb[y - 46:y + 47, x - 73:x + 74]
        bright_glow = glow[glow.min(axis=2) > 145]
        if not len(bright_glow) or bright_glow[:, 2].mean() < bright_glow[:, 0].mean() + 5:
            continue
        wing = light[y - 48:y + 49]
        if any((wing[:, a:b] > 186).sum() < 26
               for a, b in ((x - 89, x - 36), (x + 36, x + 89))):
            continue
        # A narrow luminous line extends both above and below the core.
        # Check contrast against both sides, excluding the bright ring itself.
        beam = light[y - 98:y + 99, x - 48:x + 49].astype(np.int16)
        centre = beam[:, 31:66].max(axis=1)
        sides = (beam[:, :16].mean(axis=1) + beam[:, -16:].mean(axis=1)) / 2
        bright = (centre >= 88) & (centre - sides >= 22)
        if min(bright[:62].sum(), bright[-62:].sum()) < 22:
            continue
        matches.append((x, y))
    return matches[0] if len(matches) == 1 else None


def furnace_orb(image):
    """The far end of the furnace shows only a small white ring among orange embers."""
    import numpy as np
    from PIL import Image, ImageFilter

    if image.size != screens.BASE:
        return None
    rgb = np.asarray(image.convert("RGB"))
    light = rgb.min(axis=2)
    cool = rgb[:, :, 2].astype(np.int16) - rgb[:, :, 0]
    field = Image.fromarray(light)
    core = np.asarray(field.filter(ImageFilter.BoxBlur(1)))
    halo = np.asarray(field.filter(ImageFilter.BoxBlur(5)))
    score = core.astype(np.int16) + halo
    score[(cool < -12) | (core < 195) | (halo < 146)] = 0
    score[:115] = score[485:] = 0
    score[:, :105] = score[:, 1175:] = 0
    score[:210, :215] = 0
    matches = []
    white = (light > 155) & (cool >= -13)
    for _ in range(8):
        y, x = map(int, np.unravel_index(score.argmax(), score.shape))
        if score[y, x] < 350:
            break
        score[y - 65:y + 66, x - 98:x + 99] = 0
        patch = white[y - 6:y + 7, x - 6:x + 7]
        if patch.sum() < 35:
            continue
        # Look for both horizontal wings at the same scale. Hot sparks,
        # wall lights and isolated reflections lack this pair.
        for radius in (34, 22, 14, 9, 6):
            band = white[y - radius:y + radius + 1]
            wings = (band[:, x - 2 * radius:x - radius], band[:, x + radius:x + 2 * radius])
            if all(w.sum() >= max(4, radius // 2) for w in wings):
                matches.append((x, y, radius))
                break
    if len(matches) == 2:
        # The polished floor mirrors the orb. Keep only a brighter, larger
        # white core directly above a dim reflection, never two distinct orbs.
        (x, y, size), (rx, ry, rsize) = matches
        if (abs(x - rx) <= 38 and 65 <= ry - y <= 210 and size >= 22 and size >= rsize
                and core[y, x] >= 235 and int(core[y, x]) - int(core[ry, rx]) > 18):
            return matches[0]
    return matches[0] if len(matches) == 1 else None


def _wing_width(image, x, y):
    """A centred orb grows on approach even when neither it nor the wall shifts."""
    import numpy as np

    patch = image.crop((x - 118, y - 48, x + 118, y + 48)).convert("RGB")
    rgb = np.asarray(patch, dtype=np.int16)
    white = (rgb.min(2) > 165) & (rgb[:, :, 2] >= rgb[:, :, 0] - 9)
    return int((white.sum(0) >= 3).sum())


def _target(view, image, stage):
    if not pc_hud.completed_trial(view):
        return None
    if prompt := screens.world_reward_label(view):
        return ("prompt", *prompt.point)
    if stage == FURNACE:
        # When a step carries the camera under the orb, only its broad
        # blue-white ribbon remains overhead. Never treat it as a prompt.
        import numpy as np

        top = np.asarray(image.crop((230, 0, 1100, 135)).convert("RGB"), dtype=np.int16)
        ribbon = (top.min(2) >= 170) & (top[:, :, 2] - top[:, :, 0] > 5)
        if (ribbon.sum(0) >= 4).sum() >= 400:
            return ("overhead", 0, 0)
        # Up close the wings and their reflection are individually bright.
        # Prefer the core with a full vertical beam over the distant glow.
        if point := orb(image):
            return ("orb", *point)
        if point := furnace_orb(image):
            x, y, radius = point
            return ("far" if radius < 22 else "orb", x, y)
        return ("search", 0, 0)
    if stage != ORB_STAGE:
        return None
    if point := orb(image):
        return ("orb", *point)
    return ("search", 0, 0)


def approach(runner):
    """Return True only after opening a separate offer via a verified F prompt."""
    from .combat_nav import _background_changed, _turn_background, wait_for

    stage = runner.battle_name
    if (getattr(runner.device, "is_pc", False) is not True
            or screens.GROUP_BY_NAME.get(stage) != "cases"
            or not getattr(runner, "weekly_arena", False)):
        raise Manual("未确认重案回顾完成，未移动")
    # The objective changes during the last attack. Do not steer towards its
    # white flashes while the boss and combat key legends are disappearing.
    runner.wait(3.5)
    end = runner.clock() + 80
    last = background = previous = None
    epoch = observation_epoch()
    scans = turns = steps = missed = stalls = width = 0
    uncovered = backed_up = False
    while runner.clock() < end:
        runner.wait(.2)
        image = runner.device.screenshot()
        if epoch != observation_epoch():
            epoch = observation_epoch()
            last = background = previous = None
            missed = stalls = width = 0
        view = runner.vision.read(image)
        state = identify(view)
        if state.key == "weekly_claim":
            runner.report(state)
            return False
        goal = _target(view, image, stage)
        if not goal:
            last = None
            missed += 1
            # A fading "|领取奖励" without the F key is a partial overlay.
            # Wait passively for two complete frames before sending any input.
            if view.guard or missed >= 12:
                raise Manual("未确认历练完成画面或领取提示，停止定位周奖励")
            continue
        missed = 0
        kind, x, y = goal
        threshold = 7 if kind == "prompt" else 28
        if (not last or last[0] != kind
                or max(abs(x - last[1]), abs(y - last[2])) > threshold):
            last = goal
            continue
        last = None
        runner.wait(0)
        if runner.clock() >= end:
            break
        if kind == "prompt":
            runner.report(State("weekly_arrived", "已到周奖励点，按 F 打开领取页", "wait"))
            runner.device.interact()
            runner.wait(.85)
            wait_for(runner, {"weekly_claim"}, 10)
            return True
        current = _turn_background(image)
        span = _wing_width(image, x, y) if kind in ("far", "orb") else 0
        if background is not None:
            # At long range the floor moves while the far wall is nearly
            # stationary. The confirmed orb itself must also be stationary
            # before counting a missed movement.
            moved = (previous[0] != kind
                     or span >= width + 5
                     or max(abs(x - previous[1]), abs(y - previous[2])) >= 5
                     or _background_changed(background, current, low_contrast=True))
            stalls = 0 if moved else stalls + 1
            if stalls >= 2:
                raise Manual("周奖励点视角没有变化，已停止移动")
        background, width = current, span
        if kind == "overhead":
            if backed_up:
                raise Manual("已在周奖励光球下方，未发现稳定的领取提示")
            backed_up = True
            previous = goal
            runner.log("已走到光球下方，短退一步重新确认领取提示")
            runner.device.walk(0, 110, 210)
            runner.wait(.48)
            continue
        if kind == "search":
            if (steps and not uncovered and previous and previous[0] == "orb"
                    and previous[1] < 565):
                # The avatar can hide the white core. Pan away from the
                # shoulder once, then require two fresh sightings to walk.
                uncovered = True
                previous = goal
                runner.log("角色遮住光球，转动视角重新确认")
                runner.device.turn(-2800, 0, 360)
                runner.wait(.48)
                continue
            previous = goal
            if scans >= 16 or turns or steps:
                raise Manual("未找到稳定的白色光球，停止移动，请靠近周奖励点")
            scans += 1
            runner.report(State("weekly_search", "环视寻找周奖励光球", "wait", str(scans)))
            runner.device.turn(-6100 if stage == FURNACE else 6200, 0, 450)
            runner.wait(.48)
            continue
        previous = goal
        aim = 615 if kind == "far" or stage == FURNACE else 565
        if abs(x - aim) > (90 if kind == "far" else 55):
            if turns >= 9:
                raise Manual("未能对准周奖励光球，已停止移动")
            turns += 1
            amount = min(5100, round(abs(x - aim) * 11))
            runner.log(f"周奖励光球 ({x}, {y}) · 调整视角")
            runner.device.turn(amount if x > aim else -amount, 0, 380)
        else:
            if steps >= (18 if stage == FURNACE else 12):
                raise Manual("未到达周奖励点，停止移动")
            steps += 1
            runner.log(f"周奖励光球 ({x}, {y}) · W 短步靠近")
            duration = 950 if kind == "far" else 520
            runner.device.walk(0, -110, 210 if stage == FURNACE and y < 240 else duration)
        runner.wait(.48)
    raise Manual("周奖励点定位超时，未领取")
