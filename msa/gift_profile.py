"""Locate a chosen visitor in Side Profiles. No story unlock or invitation inputs."""

import json
import re
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from . import screens
from .gift_profile_entry import (
    NoCompanion,
    open_companion,
    open_role_list,
    open_role_menu,
    profile_blocked,
    stop_locked,
)
from .gift_profile_view import (
    _pc_profile,
    android_body,
    condition,
    enrich_page,
    grid,
    grid_back,
    grid_name,
    identity,
    identity_name,
    locked,
    matching_body,
    name,
    pc_gift_entry,
    role_grid,
)
from .pc_ultrawide import tap_left
from .ui_stability import near, stable_pair
from .warrant import inside

# Keep page readers available to the mission, gift and vision entry points.
__all__ = [
    "COLUMNS", "MIN_ANCHOR_SCORE", "MIN_LEAD", "MIN_SCORE", "PANEL", "PATCH_SIZES",
    "PC_COLUMNS", "PC_ROWS", "PEAK_FLOOR", "PORTRAITS", "ROW_PITCH", "ROW_TOLERANCE",
    "SAMPLES", "SIZE", "TEMPLATE_DIR",
    "Avatar", "Candidate", "NoCompanion", "_pc_profile",
    "align_rows", "android_body", "choose", "condition", "enrich", "grid", "identity",
    "identity_hint", "identity_name", "locate", "locate_panel", "locked", "matching_body",
    "name", "open_profile", "open_profile_recipient", "pc_gift_entry", "peaks",
    "portrait_name", "portrait_templates", "resolve", "role_grid", "roster_panel",
    "same_panel", "selection", "stop_locked", "templates_for",
]

# Colour samples are used only to locate a candidate on the visible grid.
# A portrait match alone never authorizes visiting or gifting.
SAMPLES = ((-26, -24), (13, -22), (-10, 6), (26, 10), (-28, 30), (10, 33))
# Each name owns a list of skin palettes, shared with the desktop picker.
PORTRAITS = json.loads(
    (Path(__file__).resolve().parents[1] / "assets" / "gift_portraits.json").read_text(
        "utf-8"
    )
)


def portrait_name(samples):

    names = set()
    for who, skins in PORTRAITS.items():
        for palette in skins:
            delta = np.abs(samples - palette)
            if delta.mean() < 12 and delta.max() < 38:
                names.add(who)
                break
    return names.pop() if len(names) == 1 else ""


PC_COLUMNS = (68, 164, 260, 356)
PC_ROWS = (118, 228, 339, 449)


def _pc_grid(view, rgb):

    from .vision import Hit

    # The portraits have the same artwork as mobile, at 80% scale. The
    # offsets are measured from the artwork, excluding the level footer.
    # Map the visible PC grid into the existing profile template space.
    # PC (68,118) maps to (59,68) at 640x360, with row pitch 69.
    x0, y0, x1, y1 = PANEL
    scale = .8 * 2
    box = tuple(round(origin + (edge - anchor) * scale) for origin, edge, anchor in (
        (PC_COLUMNS[0], x0, COLUMNS["profile"][0]), (PC_ROWS[0], y0, 68),
        (PC_COLUMNS[0], x1, COLUMNS["profile"][0]), (PC_ROWS[0], y1, 68),
    ))
    left, top, right, bottom = box
    view.gift_roster = Image.fromarray(rgb[top:bottom, left:right]).resize(
        (x1 - x0, y1 - y0), Image.Resampling.LANCZOS
    )
    for y in PC_ROWS:
        for x in PC_COLUMNS:
            points = [(x + round(.8 * dx), y + round(.8 * dy)) for dx, dy in SAMPLES]
            samples = np.array([rgb[j-4:j+4, i-4:i+4].mean((0, 1)) for i, j in points])
            box = (x - 40, y - 40, 80, 80)
            if who := portrait_name(samples):
                view.hits.append(Hit(who, box, 1, "profile_candidate"))
            if all((rgb[y-28:y+33, k-1:k+2].min(2) > 170).any(axis=1).sum() >= 54
                   for k in (x-44, x+44)):
                view.hits.append(Hit("选中", box, 1, "profile_selected"))


def enrich(view, screen, read):
    """Read the current page before looking for portrait candidates on its roster."""
    from .vision import Hit

    roster = enrich_page(view, screen, read, PORTRAITS)
    if roster is None:
        return
    rgb, roles = roster
    if view.pc:
        _pc_grid(view, rgb)
        return
    if screen.size == screens.BASE:
        view.gift_roster = roster_panel(screen)
    offset = 6 if roles else 0
    for row in range(4):
        y = 136 + offset + 138 * row
        for col in range(4):
            x = 118 + offset + 120 * col
            samples = np.array(
                [
                    rgb[y + dy - 5 : y + dy + 5, x + dx - 5 : x + dx + 5].mean((0, 1))
                    for dx, dy in SAMPLES
                ]
            )
            if who := portrait_name(samples):
                view.hits.append(
                    Hit(who, (x - 50, y - 50, 100, 100), 1, "profile_candidate")
                )
            if all(
                (rgb[y - 40 : y + 40, col - 1 : col + 2].min(2) > 170).sum() >= 65
                for col in (x - 55, x + 55)
            ):
                view.hits.append(
                    Hit("选中", (x - 50, y - 50, 100, 100), 1, "profile_selected")
                )


SIZE = (640, 360)
# Only the Android left scroll viewport; do not match the animated 3D preview.
PANEL = (30, 34, 272, 316)
COLUMNS = {"profile": (59, 119, 179, 239), "identity": (62, 122, 182, 242)}
PATCH_SIZES = (18, 19, 20, 23, 24, 27, 28)
ROW_PITCH = 69
ROW_TOLERANCE = 10
MIN_SCORE = .72
MIN_ANCHOR_SCORE = .82
MIN_LEAD = .08
PEAK_FLOOR = MIN_SCORE - MIN_LEAD


@dataclass(frozen=True)
class Avatar:
    character_id: str
    character: str
    skin: str
    image: Image.Image

    @cached_property
    def patches(self):
        # Templates contain only the central artwork, without the card frame.
        return tuple(np.asarray(self.image.resize((n, n), Image.Resampling.LANCZOS))
                     for n in PATCH_SIZES)


@dataclass(frozen=True)
class Candidate:
    character_id: str
    character: str
    skin: str
    center: tuple[int, int]
    column: int
    score: float


TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "assets" / "templates" / "gift"


@lru_cache(maxsize=1)
def portrait_templates():
    try:
        import cv2  # noqa: F401 - optional in the standard build
    except ImportError:
        return ()
    templates = []
    for path in sorted(TEMPLATE_DIR.glob("*/*.png")):
        role, character = path.parent.name.split("-", 1)
        with Image.open(path) as image:
            templates.append(Avatar(role, character, path.stem, image.convert("RGB")))
    return tuple(templates)


def templates_for(target):
    templates = portrait_templates()
    return templates if any(t.character == target for t in templates) else ()


def identity_hint(label):
    """A unique skin name can locate a portrait but cannot confirm a recipient."""
    templates = portrait_templates()
    if any(t.character == label for t in templates):
        return ""
    names = {t.character for t in templates if t.skin == label}
    return next(iter(names)) if len(names) == 1 else ""


def peaks(panel, templates, columns):
    import cv2

    x0, y0, _, y1 = PANEL
    neighborhood = np.ones((7, 7), np.uint8)
    for avatar in templates:
        for patch in avatar.patches:
            if not np.any(patch.std(axis=(0, 1)) > 5):
                continue
            scores = cv2.matchTemplate(panel, patch, cv2.TM_CCOEFF_NORMED)
            maxima = cv2.dilate(scores, neighborhood)
            ys, xs = np.nonzero((scores >= PEAK_FLOOR) & (scores == maxima))
            for y, x in zip(ys, xs):
                cx = x0 + int(x) + patch.shape[1] // 2
                cy = y0 + int(y) + patch.shape[0] // 2
                column = min(range(len(columns)), key=lambda i: abs(cx - columns[i]))
                if abs(cx - columns[column]) > 9 or not (y0 + 22 <= cy < y1 - 22):
                    continue
                yield Candidate(avatar.character_id, avatar.character, avatar.skin,
                                (cx, cy), column, float(scores[y, x]))


def align_rows(candidates):
    def distance(hit, phase):
        return abs((hit.center[1] - phase + ROW_PITCH // 2) % ROW_PITCH - ROW_PITCH // 2)

    anchors = [hit for hit in candidates if hit.score >= MIN_ANCHOR_SCORE]
    if len(anchors) < 2:
        return sorted(candidates, key=lambda hit: (hit.center[1], hit.column))
    # Once scrolled, the rows retain their pitch but their origin changes.
    # Infer the most-supported origin rather than reusing the first screen's y.
    phase = min(
        range(ROW_PITCH),
        key=lambda p: (
            -sum(distance(hit, p) <= ROW_TOLERANCE for hit in anchors),
            sum(min(ROW_TOLERANCE, distance(hit, p)) for hit in anchors),
        ),
    )
    aligned = [hit for hit in candidates if distance(hit, phase) <= ROW_TOLERANCE]
    return sorted(aligned, key=lambda hit: (round((hit.center[1] - phase) / ROW_PITCH), hit.column))


def resolve(votes):
    groups = []
    for vote in sorted(votes, key=lambda v: -v.score):
        # The winning center defines the cluster; do not chain nearby votes
        # between rows. Only the column is fixed; y follows the scroll offset.
        for group in groups:
            best = group[0]
            if vote.column == best.column and abs(vote.center[1] - best.center[1]) <= 20:
                group.append(vote)
                break
        else:
            groups.append([vote])
    found = []
    for best, *others in groups:
        runner_up = next((v.score for v in others if v.character_id != best.character_id), None)
        if best.score >= MIN_SCORE and (runner_up is None or best.score - runner_up >= MIN_LEAD):
            found.append(best)
    return align_rows(found)


def roster_panel(image):
    if image.width < SIZE[0] or abs(image.width * 9 - image.height * 16) > 16:
        raise ValueError("需要 16:9 横屏模拟器截图，至少 640×360")
    return image.convert("RGB").resize(SIZE, Image.Resampling.LANCZOS).crop(PANEL)


def same_panel(first, second):
    # Ignore minor effects/recording noise; do not use the animated 3D model.
    a = np.asarray(first, dtype=np.int16)
    b = np.asarray(second, dtype=np.int16)
    return np.mean(np.max(np.abs(a - b), axis=2) > 20) <= .01


def selection(panel, layout):
    """Return the only visible paired bright card borders, in half-scale coordinates."""
    rgb = np.asarray(panel)
    gray = rgb.min(axis=2)
    x0, y0, *_ = PANEL
    markers = []
    for column in COLUMNS[layout]:
        x = column - x0
        left = gray[:, max(0, x - 29):x - 25].max(axis=1) > 162
        right = gray[:, x + 25:x + 30].max(axis=1) > 162
        windows = np.convolve(left & right, np.ones(36, dtype=np.uint8), mode="valid")
        starts = np.flatnonzero(windows >= 32)
        for group in np.split(starts, np.flatnonzero(np.diff(starts) > 1) + 1):
            if group.size:
                y = y0 + (int(group[0]) + int(group[-1]) + 36) // 2
                markers.append((column, y))
    return markers[0] if len(markers) == 1 else None


def locate_panel(panel, templates, layout):
    return resolve(peaks(np.asarray(panel), templates, COLUMNS[layout]))


def locate(image, templates, layout="profile"):
    return locate_panel(roster_panel(image), templates, layout)


_ROSTER_LAYOUTS = {"gift_roles": "identity", "gift_grid": "profile"}
_ROSTER_SCROLL_LIMIT = 6


def _cell(point, *, roles=False, pc=False):
    """Compare grid identities, leaving the latest observed centre for input."""
    offset = 6 if roles else 0
    xs = PC_COLUMNS if pc else [2 * x for x in COLUMNS["identity" if roles else "profile"]]
    ys = PC_ROWS if pc else [136 + offset + 138 * n for n in range(4)]
    return next(((i, j) for i, x in enumerate(xs) for j, y in enumerate(ys)
                 if near(point, (x, y), 4)), None)


def _roster_visible(view, scene):
    return (not view.pc and view.scene == scene and view.gift_roster is not None
            and not view.transition and not screens.overlay(view))


def _portrait_selected(view, scene, candidate):
    if not _roster_visible(view, scene):
        return False
    layout = _ROSTER_LAYOUTS[scene]
    selected = selection(view.gift_roster, layout)
    # The detected border includes the level footer; its centre is below the art.
    return bool(selected and selected[0] == COLUMNS[layout][candidate.column]
                and abs(selected[1] - candidate.center[1]) <= 20)


def _settled_roster(runner, scene, first=None):
    from .flow import Manual

    def sample(index):
        current = first if index == 0 and first is not None else runner.observe()
        if current.pc or current.size != screens.BASE or profile_blocked(current):
            raise Manual("角色列表已变化，未切换角色")
        if current.dark or current.transition or current.scene == "unknown":
            return None
        if current.scene != scene:
            raise Manual("已离开角色列表，未切换角色")
        return current if _roster_visible(current, scene) else None

    pair = stable_pair(runner.wait, sample, lambda a, b: same_panel(a.gift_roster, b.gift_roster),
                       attempts=5, interval=.35)
    if pair:
        return pair[1]
    raise Manual("角色列表未停稳或页面已变化，未切换角色")


def _select_portrait(runner, first, target):
    """Find, but do not authorize, a named Android recipient candidate."""
    from .flow import Manual

    scene = first.scene
    if not target or scene not in _ROSTER_LAYOUTS or not _roster_visible(first, scene):
        return None
    templates = templates_for(target)
    if not templates:
        return None
    layout = _ROSTER_LAYOUTS[scene]

    def find(view):
        candidates = locate_panel(view.gift_roster, templates, layout)
        hits = [hit for hit in candidates if hit.character == target]
        if len(hits) > 1:
            raise Manual(f"「{target}」的头像有多个匹配，未切换角色")
        return hits[0] if hits else None

    current = _settled_roster(runner, scene, first)
    hit = find(current)
    if hit is None:
        # The game may reopen part-way down. Search forward, then toward the top.
        for start, end in ((520, 250), (250, 520)):
            for _ in range(_ROSTER_SCROLL_LIMIT):
                before = current.gift_roster
                runner.device.gesture(284, start, 284, end, 680)
                runner.wait(.7)
                current = _settled_roster(runner, scene)
                if same_panel(before, current.gift_roster):
                    break
                hit = find(current)
                if hit is not None:
                    break
            if hit is not None:
                break
    if hit is None:
        raise Manual(f"滚动角色列表后未唯一识别「{target}」，请手动选好角色")
    if not _portrait_selected(current, scene, hit):
        point = tuple(2 * axis for axis in hit.center)
        runner.device.tap(*point)
        runner.wait(.7)
        # The list can be visible before it accepts a selection. Retry only
        # if the same roster is still in place and the border did not move.
        fresh = _settled_roster(runner, scene)
        if (not _portrait_selected(fresh, scene, hit)
                and same_panel(current.gift_roster, fresh.gift_roster)
                and (again := find(fresh)) and near(again.center, hit.center, 2)):
            runner.device.tap(*(2 * axis for axis in again.center))
            runner.wait(.7)
    runner.log(f"赠礼 · 头像候选 {target}，等待游戏内姓名确认")
    return hit


def open_profile(runner, first, target):
    return open_profile_recipient(runner, first, target)[0]


def open_profile_recipient(runner, first, target):
    """Open a profile and return the verified name for the remaining gift flow."""
    from .flow import Manual
    from .jobs import stable
    from .warrant import PAGES

    hint = ""

    def recipient(view):
        who = identity_name(view)
        if not target or who == target:
            return who
        # A template only locates a candidate. A title must pair the request
        # with the same real name independently verified by the nameplate.
        if hint and who == hint and not view.pc and screens.at(
            view, re.escape(f"{who}·{target}"), 180, 53, 68, 12, .90
        ):
            return who
        return ""

    if first.scene in PAGES or (first.pc and first.scene in {"gift_roles", "gift_identity"}):
        runner.return_home(first)
        first = runner.until({"home"}, 18, "未返回主界面")
    if first.scene == "home":
        open_role_menu(runner, first)
        if first.pc:
            # PC has a separate companion shortcut. The identity page has no
            # labelled 同谋 button and its top bar is a different character list.
            first = runner.until({"profile_gift", "gift_locked"}, 35, "未确认同谋侧写")
            if first.scene == "gift_locked":
                stop_locked(runner, first, leave=True)
            return first, target
        first = runner.until({"gift_identity"}, 30, "未打开角色身份页")

    if first.scene == "gift_identity" and target and identity_name(first) != target and not first.pc:
        hint = identity_hint(target)

    if first.scene == "gift_identity" and target and not recipient(first):
        first = open_role_list(runner)
    if first.scene == "gift_roles":
        portrait = _select_portrait(runner, first, target)
        if portrait is None and target and _roster_visible(first, "gift_roles"):
            candidate_name = hint or identity_hint(target)
            if candidate_name:
                portrait = _select_portrait(runner, first, candidate_name)
                if portrait is not None:
                    hint = candidate_name
        if portrait is not None:
            def selected(view):
                if view.pc or view.scene != "gift_roles" or profile_blocked(view):
                    raise Manual("角色列表已变化，未进入同谋")
                if _portrait_selected(view, "gift_roles", portrait):
                    return target, (666, 160)
                return None
        else:
            def card(view):
                found = [
                    h
                    for h in view.hits
                    if h.icon == "profile_candidate" and h.text == target
                ]
                active = view.single("profile_selected")
                if (
                    view.scene != "gift_roles" or view.pc or view.size != screens.BASE
                    or len(view.find("profile_selected")) > 1
                ):
                    raise Manual("未确认唯一的角色选框，请先选好收礼人")
                if target and len(found) > 1:
                    raise Manual(f"「{target}」的头像有多个匹配，未切换角色")
                if not active:
                    return None
                # A skin can change the portrait. Closing the list is reversible.
                # Only the two matching names on the identity page authorize 同谋.
                point = found[0].point if target and found else active.point
                old, new = _cell(active.point, roles=True), _cell(point, roles=True)
                if old is None or new is None:
                    raise Manual("未确认唯一的角色选框，请先选好收礼人")
                return (old, new), point

            (old, new), point = stable(runner, card, blocked=profile_blocked)
            if old != new:
                runner.device.tap(*point)
                runner.wait(0.8)
            else:
                runner.log("赠礼 · 已定位当前选框，返回身份页核对姓名")

            def selected(view):
                if (view.scene != "gift_roles" or view.pc or profile_blocked(view)
                        or len(view.find("profile_selected")) > 1):
                    raise Manual("角色列表或选框已变化，未进入同谋")
                found = [
                    h
                    for h in view.hits
                    if h.icon == "profile_candidate" and h.text == target
                ]
                marker = view.single("profile_selected")
                if target and len(found) > 1:
                    raise Manual(f"「{target}」的头像有多个匹配，未切换角色")
                if not marker:
                    return None
                active = _cell(marker.point, roles=True)
                if active not in (old, new):
                    raise Manual("选中角色已变化，未进入同谋")
                if active != new or (old != new and not found):
                    return None
                if found and _cell(found[0].point, roles=True) != new:
                    raise Manual("角色头像位置已变化，未进入同谋")
                # Tapping the empty area outside the list reveals the identity and name.
                return target, (666, 160)

        _, outside = stable(runner, selected, attempts=10, blocked=profile_blocked)
        runner.wait(0.5)
        runner.device.tap(*outside)
        # A character entrance animation may consume the outside tap.
        # Only close the list again if the same card is still selected.
        runner.wait(.7)
        first = runner.observe()
        if first.scene != "gift_identity":
            if first.scene == "gift_roles":
                def still_selected(index):
                    current = runner.observe() if index else first
                    return selected(current) if current.scene == "gift_roles" else None

                pair = stable_pair(runner.wait, still_selected,
                                   lambda a, b: a[0] == b[0] and near(a[1], b[1], 4), attempts=2)
                if pair:
                    runner.device.tap(*pair[1][1])
            first = runner.until({"gift_identity"}, 12, "未返回角色身份页")
        current_name = identity_name(first)
        if target and current_name and not recipient(first):
            raise Manual(f"当前角色为「{current_name}」，未确认「{target}」，未赠礼")

    if first.scene != "gift_identity":
        return first, target
    return open_companion(runner, target, recipient)


def _pc_portrait(view, target):
    """Use templates for missing palettes only, never to override a different name."""
    if view.gift_roster is None or not (templates := templates_for(target)):
        return None
    hits = [c for c in locate_panel(view.gift_roster, templates, "profile")
            if c.character == target]
    if len(hits) != 1:
        return None
    hit = hits[0]
    row = round((hit.center[1] - 68) / ROW_PITCH)
    if not 0 <= row < len(PC_ROWS) or abs(hit.center[1] - 68 - row * ROW_PITCH) > ROW_TOLERANCE:
        return None
    point = PC_COLUMNS[hit.column], PC_ROWS[row]
    if any(h.icon == "profile_candidate" and h.text != target and near(h.point, point, 4)
           for h in view.hits):
        return None
    return point


def choose(runner, first, target):
    from .flow import Manual
    from .jobs import stable

    def profile(view):
        who = name(view)
        mark = view.single("profile_grid")
        if (view.pc != first.pc or view.size != first.size or view.scene != "profile_gift"
                or len(view.find("profile_grid")) > 1):
            raise Manual("侧写页面已变化，未切换")
        body = android_body(view) if not view.pc else None
        if (who and who != name(first)) or (body and body.text != name(first)):
            raise Manual("侧写角色名已变化，未切换")
        if not who or not mark or not matching_body(view, who):
            return None
        if not inside(mark, (1073, 40) if view.pc else (1186, 664), 4, 4):
            raise Manual("未确认侧写角色或角色列表入口，未切换")
        return who, mark.point

    def leave_grid(point):
        if first.pc:
            runner.device.back()
        else:
            runner.device.tap(*point)

    def check_grid(view):
        if (view.pc != first.pc or view.size != first.size or view.scene != "gift_grid"
                or len(view.find("profile_selected")) > 1 or len(view.find("profile_back")) > 1):
            raise Manual("角色列表或选框已变化，未切换")

    expected_cell = previous_cell = None

    def card(view):
        check_grid(view)
        candidates = [
            h for h in view.hits if h.icon == "profile_candidate" and h.text == target
        ]
        selected = view.single("profile_selected")
        back = grid_back(view)
        if len(candidates) > 1:
            raise Manual(f"未唯一识别「{target}」，请在侧写中选好角色")
        point = candidates[0].point if candidates else None
        if view.pc and not point:
            point = _pc_portrait(view, target)
        if not selected or not back or not point:
            return None
        active = _cell(selected.point, pc=view.pc)
        cell = _cell(point, pc=view.pc)
        if not active or not cell or (expected_cell and cell != expected_cell):
            raise Manual("角色列表位置已变化，未切换")
        if expected_cell and active != expected_cell:
            if active == previous_cell:
                return None  # The selection border has not moved yet.
            raise Manual("选中的角色已变化，未继续操作")
        return (active, cell), point

    if first.pc and first.scene == "profile_gift" and not name(first):
        first = runner.until({"profile_gift"}, 10, "未确认当前角色侧写姓名", check=name)
    switched = first.scene == "profile_gift" and bool(target) and name(first) != target
    if switched:
        _, pt = stable(runner, profile, blocked=profile_blocked)
        runner.log(f"赠礼 · 正在角色列表中查找{target}")
        runner.device.tap(*pt)
        first = runner.until({"gift_grid"}, 12, "未识别侧写角色列表")
    if first.scene == "gift_grid" and not target:
        def current(view):
            check_grid(view)
            selected = view.single("profile_selected")
            back = grid_back(view)
            who = grid_name(view, r"[\u4e00-\u9fff·]{1,10}")
            if not selected or not who or not back:
                return None
            slot = _cell(selected.point, pc=view.pc)
            if slot is None:
                raise Manual("未确认选中的角色位置")
            return (who, slot), back.point

        (who, _), back = stable(runner, current, blocked=profile_blocked)
        leave_grid(back)
        first = runner.until(
            {"profile_gift", "gift_locked"}, 25, "未确认当前角色侧写",
            check=lambda f: locked(f) or name(f) == who,
        )
    elif first.scene == "gift_grid":
        portrait = _select_portrait(runner, first, target)
        if portrait is None:
            (previous_cell, expected_cell), pt = stable(runner, card, blocked=profile_blocked,
                                                        left_panel=True)
            if previous_cell != expected_cell:
                tap_left(runner.device, pt)
                if not first.pc:
                    runner.wait(0.7)

        def same_name(view):
            return grid_name(view, r"[\u4e00-\u9fff·]{1,10}") == target

        def checked_back(view):
            check_grid(view)
            who = grid_name(view, r"[\u4e00-\u9fff·]{1,10}")
            if who and who != target:
                raise Manual("选中头像与角色名不符")
            selected = (_portrait_selected(view, "gift_grid", portrait) if portrait is not None
                        else card(view) is not None)
            back = grid_back(view)
            return (target, back.point) if who and selected and back else None

        runner.until({"gift_grid"}, 12, "未识别选中角色的姓名", check=same_name)
        _, back = stable(runner, checked_back, blocked=profile_blocked)
        leave_grid(back)
        first = runner.until(
            {"profile_gift", "gift_locked"},
            25,
            "未确认所选角色侧写",
            check=lambda f: locked(f) or name(f) == target,
        )
    if first.scene == "gift_locked":
        stop_locked(runner, first, leave=switched)
    return first
