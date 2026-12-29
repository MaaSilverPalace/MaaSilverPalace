"""Reward marker and interaction evidence. These readers never send input."""

from __future__ import annotations

import re

from . import screens as s
from .pc_ultrawide import field_image
from .states import identify
from .vision import as_bgr


def prize_edges(vision, image, x, y, w, h, *, threshold=.84):
    import numpy as np
    from PIL import Image, ImageFilter

    from .vision import ASSETS, USER

    def edge(icon):
        gray = icon.convert("L")
        a = np.asarray(gray, dtype=np.float32)
        low = np.asarray(gray.filter(ImageFilter.GaussianBlur(2)), dtype=np.float32)
        return a - low

    def core(detail):
        inner = detail[3:-3, 3:-3].ravel()
        return inner - inner.mean()

    def phases(detail, axis):
        # A 1080p pin resampled to 720p can land halfway between pixels.
        # Only interpolate the template. The cropped border excludes wraparound.
        yield detail
        for direction in (-1, 1):
            yield (detail + np.roll(detail, direction, axis=axis)) * 0.5

    if min(w, h) < 14:
        return False
    if not hasattr(vision, "prize_reference"):
        try:
            folder = "templates-pc" if getattr(vision, "pc", False) else "templates"
            user_path = USER / folder / "battle_prize.png"
            path = user_path if user_path.is_file() else ASSETS / folder / "battle_prize.png"
            with Image.open(path) as source:
                if source.size != (w, h):
                    return False
                refs = np.stack([
                    core(shifted)
                    for row in phases(edge(source), 0)
                    for shifted in phases(row, 1)
                ])
                vision.prize_reference = refs / np.maximum(
                    1, np.linalg.norm(refs, axis=1, keepdims=True)
                )
        except OSError:
            return False
    a = vision.prize_reference
    b = core(edge(image.crop((x, y, x + w, y + h))))
    return (
        a.shape[1] == b.size
        and b.std() >= 10
        and (a @ b).max() > threshold * np.linalg.norm(b)
    )


def _pc_prize_core(vision, image, x, y, w, h):
    """A clamped side marker can overlap the bright text of a tracked quest."""
    import numpy as np
    from PIL import Image

    from .vision import ASSETS, USER

    if getattr(vision, "pc", False) is not True or (w, h) != (28, 22):
        return False
    try:
        user_path = USER / "templates-pc" / "battle_prize.png"
        prize_path = user_path if user_path.is_file() else ASSETS / "templates-pc" / "battle_prize.png"
        with Image.open(prize_path) as source:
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


def _pc_pin_on_bright_background(vision, image, params):
    """Look inside the icon first, then verify the original outline."""
    from dataclasses import replace

    from maa.pipeline import JRecognitionType
    from PIL import Image

    from .vision import ASSETS, USER

    if getattr(vision, "pc", False) is not True:
        return None
    key = "pc_prize_center.png"
    if not getattr(vision, "_prize_center_loaded", False):
        path = USER / "templates-pc" / "battle_prize.png"
        try:
            with Image.open(path if path.is_file() else ASSETS / "templates-pc" / "battle_prize.png") as source:
                if source.size != (28, 22):
                    return None
                core = source.convert("RGB").crop((4, 4, 24, 18))
                if not vision.resource.override_image(key, as_bgr(core)):
                    return None
        except OSError:
            return None
        vision._prize_center_loaded = True
    # Against a bright sky the inner mark scored .74 while the full outline
    # still exceeded .82. The crop only supplies candidates for the edge test.
    query = replace(params, template=[key], threshold=[.70])
    matches = vision.recognize(JRecognitionType.TemplateMatch, query, as_bgr(image))
    pins = []
    for match in matches:
        x, y, w, h = match.box
        if (w, h) == (20, 14) and prize_edges(
                vision, image, x - 4, y - 4, 28, 22, threshold=.78):
            pins.append((x + 10, y + 7))
    return pins


def reward_field(view):
    """Reject interruptions before a post-battle turn, step or interaction."""
    if (view.size != s.BASE or view.dark or view.transition or view.guard or s.unexpected_charge(view)
            or view.in_menu or s.energy(view)
            or any(h.icon in ("battle_exit", "battle_attack", "close", "inner_home")
                   or h.text in ("开启历练", "对话", "咖啡工坊", "战斗失败", "复苏", "重试")
                   for h in view.hits)):
        return False
    if view.pc:
        # An F prompt takes priority over 'home' in identify(). A partial
        # reward prompt must not fall through to steering by a pin.
        if s.overlay(view) or any(
            s.GOAL.fullmatch(h.text) or s.CLOCK.fullmatch(h.text) or s.health(h.text)
            or re.search("击败|放弃|支付|购买|消耗|补充精力|是否|重试", h.text)
            for h in view.hits if not h.icon and h.score >= .60
        ):
            return False
        state = identify(view).key
        if not view.single("menu"):
            # After combat, grass can mask the entire right control strip.
            # A wide camera search additionally checks the movement keys.
            return bool(state == "unknown"
                        and s.at(view, "(?i)alt", 1225, 68, 22, 12, .82)
                        and s.at(view, "(?i)(?:…|\\.{3})?enter", 84, 687, 27, 13, .88)
                        and not any(h.text in ("领取奖励", "化解", "闪避", "Esc", "Q", "E")
                                    for h in view.hits))
        if state == "battle_arrived":
            return bool(s.reward_button(view))
        return state == "home" and not any(h.text == "领取奖励" for h in view.hits)
    # A washed-out compass can leave the entire image unclassified. Only
    # veto other pages; never require an Android menu icon or a quest label.
    if identify(view).key not in ("unknown", "home", "battle_arrived"):
        return False
    return bool(s.world_reward_label(view)) or not (
        s.overlay(view) or any(re.search("放弃|支付|购买|消耗|补充精力", h.text) for h in view.hits)
    )


def clear_pc_field(view):
    if (not view.pc or not reward_field(view)
            or any(h.text in ("F", "领取奖励", "互动", "解锁训练") for h in view.hits)):
        return False
    # On pale stone the captions disappear. reward_field already requires
    # both Alt and Enter if the control strip could not be reconstructed.
    return bool(view.single("menu") or s.at(view, "(?i).{0,2}ctrl", 1213, 662, 32, 10, .90))


def pc_reward_glow(image, view):
    """Locate a single white orbit on an unobstructed PC field, never a prompt."""
    if (getattr(image, "size", None) != s.BASE or not hasattr(image, "crop")
            or not clear_pc_field(view)):
        return None
    import numpy as np

    # Track the same orbit across a pan. Measure the whole band together:
    # multiple scattered lights must not turn into separate steering targets.
    # On approach the centre rises from y=275 to y=200 and the orbit
    # grows from about 55 to 230 pixels. Keep the same shape at both scales.
    image = field_image(image)
    rgb = np.asarray(image.crop((100, 140, image.width - 112, 416)).convert("RGB"), dtype=np.int16)
    r, g, b = rgb.transpose(2, 0, 1)
    halo = (b >= 236) & (r > 160) & (g > 170) & (b - r > 13)
    y, x = np.nonzero(halo)
    if not 90 <= len(x) <= 11000:
        return None
    # Keep the full 90 px orbit but not its reflection 55 px below the core.
    # Competing lights in the same band must still invalidate the target.
    band = np.abs(y - np.median(y)) <= 48
    if band.mean() < .55 or band.sum() < 90:
        return None
    x, y = x[band], y[band]
    left, cx, right = np.percentile(x, (5, 50, 95))
    top, cy, bottom = np.percentile(y, (5, 50, 95))
    width, height = right - left, bottom - top
    if not (23 <= width <= 275 and 6 <= height <= 90 and width >= 1.65 * height
            and .09 <= len(x) / (width * height) <= .75):
        return None
    yy, xx = np.nonzero((b > 245) & (r > 217) & (g > 218))
    if np.count_nonzero((np.abs(xx - cx) <= 8) & (np.abs(yy - cy) <= 9)) >= 21:
        return 100 + round(cx) - (image.width - s.BASE[0]) // 2, 140 + round(cy)


def field_reward_button(view):
    if view.pc:
        return s.reward_button(view)
    if reward_field(view):
        return s.world_reward_label(view)


def _turn_background(image):
    """Sample scenery outside the character, corner controls and side pins."""
    if getattr(image, "size", None) != s.BASE or not hasattr(image, "crop"):
        return None
    import numpy as np
    from PIL import Image

    patch = image.crop((528, 108, 1008, 396)).convert("L")
    return np.asarray(patch.resize((60, 36), Image.Resampling.BOX), dtype=np.int16)


def _background_changed(before, after, *, low_contrast=False):
    if before is None or after is None:
        return False
    import numpy as np

    # Ignore overall brightness changes and small moving objects.
    delta = (after - before).reshape(3, 12, 3, 20)
    delta = delta - np.median(delta, axis=(1, 3), keepdims=True)
    if (np.mean(np.abs(delta) > 14, axis=(1, 3)) > 0.30).sum() >= 5:
        return True
    if not low_contrast:
        return False
    # A pan between dark furnace walls changes broad gradients. Subtract
    # one exposure shift before looking at local texture: per-tile centring
    # alone erased these turns. Small flames cannot move half the sample.
    change = after - before
    if np.median(np.abs(change - np.median(change))) > 7:
        return True

    # In the dim PC arena, panning changed the walls by only 7–12 grey
    # levels. Compare local texture rather than reducing the brightness
    # threshold globally. Static blocks stayed above .98 correlation.
    def blocks(sample):
        tiles = sample.reshape(3, 12, 3, 20).transpose(0, 2, 1, 3).reshape(9, -1)
        return tiles - tiles.mean(axis=1, keepdims=True)

    a, b = blocks(before), blocks(after)
    sa, sb = a.std(axis=1), b.std(axis=1)
    changed = ((sa >= 4) & (sb >= 4) & (np.abs(a - b).mean(axis=1) >= 6)
               & ((a * b).mean(axis=1) < .4 * sa * sb))
    return changed.sum() >= 6


def _pc_compass(image):
    """A small window around the PC compass, in the normalized viewport."""
    if getattr(image, "size", None) != s.BASE or not hasattr(image, "crop"):
        return None
    import numpy as np

    return np.asarray(image.crop((87, 55, 167, 135)).convert("L"), dtype=np.float32)


def _pc_pan_direction(before, after, *, moving_target=False):
    """Read the moving view cone, not the stationary player arrow. Zero is unknown."""
    if before is None or after is None:
        return 0
    import numpy as np

    delta = after - before
    y, x = np.mgrid[-40:40, -40:40]
    radius = np.hypot(x, y)
    # Only compare views from the same position. Terrain also moves while walking.
    if np.abs(delta[(radius >= 22) & (radius < 38)]).mean() > 2:
        return 0
    ring = (radius >= 9) & (radius < 17)
    rays = np.array([x[ring], y[ring]]) / radius[ring]
    edges = []
    faint = False
    for sign in (-1, 1):
        weight = np.clip(sign * delta[ring] - 10, 0, 60)
        strength = weight.sum()
        vector = rays @ weight
        length = np.linalg.norm(vector)
        # A small pan can leave one faint edge. Only a tracked world target
        # allows it, with tightly aligned pixels and a strong opposite edge.
        if strength < 180:
            if (not moving_target or faint or strength < 100 or length < .95 * strength
                    or np.count_nonzero(weight) < 6):
                return 0
            faint = True
        if length < .8 * strength:
            return 0
        edges.append(vector / length)
    # The receding and advancing edges subtend about 90 degrees. The
    # downward screen Y axis makes clockwise rotation positive.
    (x0, y0), (x1, y1) = edges
    cross = x0 * y1 - y0 * x1
    return (1 if cross > 0 else -1) if abs(cross) > .90 else 0


def _reward_minimap(image, *, pc=False):
    """Use the same terrain windows inside each platform's compass."""
    if getattr(image, "size", None) != s.BASE or not hasattr(image, "crop"):
        return None
    import numpy as np

    if pc:
        # Exclude the PC compass rim and its fixed cardinal labels.
        patch = image.crop((81, 49, 173, 141)).resize((104, 104))
        return np.asarray(patch.convert("L"), dtype=np.float32)
    return np.asarray(image.crop((139, 65, 243, 169)).convert("L"), dtype=np.float32)


def _minimap_shift(before, after):
    """Require three terrain patches to agree, excluding the player arrow and rim."""
    if before is None or after is None:
        return None
    import numpy as np

    shifts = []
    for y in (10, 66):
        for x in (10, 66):
            tile = before[y:y + 28, x:x + 28]
            template = tile - tile.mean()
            contrast = template.std()
            if contrast < 6:
                continue
            # A short approach step normally shifts the terrain by 1–3 pixels.
            region = after[y - 5:y + 33, x - 5:x + 33]
            windows = np.lib.stride_tricks.sliding_window_view(region, tile.shape)
            centered = windows - windows.mean(axis=(2, 3), keepdims=True)
            norm = np.sqrt((centered ** 2).mean(axis=(2, 3))) * contrast
            scores = (centered * template).mean(axis=(2, 3)) / np.maximum(norm, 1)
            row, col = np.unravel_index(scores.argmax(), scores.shape)
            best = scores[row, col]
            if best >= .86 and best - scores[5, 5] >= .05:
                shifts.append((int(col) - 5, int(row) - 5))
    for dx, dy in shifts:
        if sum(max(abs(x - dx), abs(y - dy)) <= 1 and x * dx + y * dy > 0
               for x, y in shifts) >= 3:
            return dx, dy
    return None
