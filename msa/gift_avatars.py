"""Local avatar art locates candidates; the gift flow must verify their names."""

import json
import logging
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

SIZE = (640, 360)
# Only the Android left scroll viewport; do not match the animated 3D preview.
PANEL = (30, 34, 272, 316)
COLUMNS = {"profile": (59, 119, 179, 239), "identity": (62, 122, 182, 242)}
SCALES = (30, 33, 36, 39, 42, 45, 48)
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


@dataclass(frozen=True)
class Candidate:
    character_id: str
    character: str
    skin: str
    center: tuple[int, int]
    column: int
    score: float


def load_avatars(collection):
    collection = collection.resolve()
    rows = json.loads((collection / "manifest.json").read_text(encoding="utf-8"))
    for row in rows:
        path = collection / row["file"]
        with Image.open(path) as image:
            if image.size != (256, 256):
                raise ValueError(f"头像尺寸不符合预期：{row['file']!r}")
            yield Avatar(row["character_id"], row["character"], row["skin"], image.convert("RGB"))


@lru_cache(maxsize=4)
def _configured_atlas(path, revision):
    try:
        import cv2  # noqa: F401 - optional fast-image dependency

        return tuple(load_avatars(path))
    except (ImportError, KeyError, OSError, TypeError, ValueError) as exc:
        logging.getLogger(__name__).warning("Local gifting avatars unavailable: %s", type(exc).__name__)
        return ()


def _installed_atlases():
    from .vision import ASSETS, USER

    override = os.environ.get("MSA_GIFT_AVATARS")
    folders = (Path(override),) if override else (USER / "gift-avatars", ASSETS.parent / ".local" / "gift-wiki-avatars")
    for folder in folders:
        try:
            revision = (folder / "manifest.json").stat().st_mtime_ns
        except OSError:
            continue
        yield _configured_atlas(folder.resolve(), revision)


def configured_atlas(target):
    for atlas in _installed_atlases():
        if any(avatar.character == target for avatar in atlas):
            return atlas
    return ()


def identity_hint(label):
    """Return a unique search hint, never a verified recipient name."""
    avatars = tuple(avatar for atlas in _installed_atlases() for avatar in atlas)
    if any(avatar.character == label for avatar in avatars):
        return ""
    matches = {avatar.character for avatar in avatars if avatar.skin == label}
    return next(iter(matches)) if len(matches) == 1 else ""


def peaks(panel, atlas, columns):
    import cv2

    x0, y0, _, y1 = PANEL
    neighborhood = np.ones((7, 7), np.uint8)
    for avatar in atlas:
        for scale in SCALES:
            pixels = np.asarray(avatar.image.resize((scale, scale), Image.Resampling.LANCZOS))
            # The border varies with rarity, selection, notification and level.
            # Match the art inside the card, excluding the four icon corners.
            inset = round(scale * .21)
            patch = pixels[inset:-inset, inset:-inset]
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


def locate_panel(panel, atlas, layout):
    return resolve(peaks(np.asarray(panel), atlas, COLUMNS[layout]))


def locate(image, atlas, layout="profile"):
    return locate_panel(roster_panel(image), atlas, layout)
