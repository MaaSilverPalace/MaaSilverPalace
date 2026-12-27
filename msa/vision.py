"""Local recognition on a supplied frame. Maa never receives an input-capable controller."""

from __future__ import annotations

import json
import os
import re
import sys
import unicodedata
from contextlib import contextmanager
from dataclasses import replace
from time import perf_counter

from PIL import Image, ImageStat

from . import diagnostics, gifting, pc_ui, profiling, screens, warrant
from .dungeons import GROUPS
from .viewport import upscaled_from
from .vision_data import (
    ASSETS,
    EVENT_NAMES,
    ICONS,
    RULES,
    SCENE_TEMPLATES,
    SCENES,
    USER,
)
from .vision_engine import _load_resource, _provider_candidates, build_engine
from .vision_helpers import (
    as_bgr,
    bright_sky_home,
    daylight_match,
    estate_fields,
    fortnight_arrows,
    has_home_anchors,
    icon_edges,
    normalized,
    opening_arrows,
    pc_sign_sidebar,
    resampled_edges,
    split_training_buttons,
    transition_card,
    valid_menu_fallback,
    verify_pc_reward_energy,
    verify_stage_energy,
)
from .vision_view import Hit, View

__all__ = [
    "ASSETS",
    "EVENT_NAMES",
    "ICONS",
    "RULES",
    "SCENES",
    "SCENE_TEMPLATES",
    "USER",
    "Hit",
    "View",
    "Vision",
    "_load_resource",
    "_provider_candidates",
    "as_bgr",
    "bright_sky_home",
    "daylight_match",
    "estate_fields",
    "fortnight_arrows",
    "has_home_anchors",
    "icon_edges",
    "normalized",
    "opening_arrows",
    "resampled_edges",
    "save_icon",
    "split_training_buttons",
    "transition_card",
    "valid_menu_fallback",
    "verify_pc_reward_energy",
    "verify_stage_energy",
]


def save_icon(frame: Image.Image, key: str, box: list[int], *, pc=False):
    if key not in ICONS or len(box) != 4 or not all(type(n) is int for n in box):
        raise ValueError("无效的模板类型或范围。")
    x, y, w, h = box
    if not (
        0 <= x < x + w <= frame.width
        and 0 <= y < y + h <= frame.height
        and w >= 12
        and h >= 12
        and w * h <= frame.width * frame.height / 6
    ):
        raise ValueError("请仅框选目标图标或按钮，至少 12 × 12 像素。")
    if frame.width <= frame.height:
        raise ValueError("请使用横屏游戏画面校准。")
    image = normalized(frame)
    scale = image.height / frame.height
    roi = [round(a * scale) for a in (x, y, x + w, y + h)]
    cropped = image.crop(roi)
    if min(cropped.size) < 10 or ImageStat.Stat(cropped.convert("L")).stddev[0] < 12:
        raise ValueError("画面特征太少，请重新框选清晰的图标。")
    folder = USER / ("templates-pc" if pc else "templates")
    folder.mkdir(parents=True, exist_ok=True)
    cropped.save(folder / (key + ".png"))
    (folder / (key + ".json")).write_text(
        json.dumps([*roi, *image.size]), encoding="utf-8"
    )


class Vision:
    def _disable_batch(self, error):
        # Native inference bindings expose several unrelated exception types.
        # Surface programming errors rather than silently hiding them.
        module = type(error).__module__.split(".")[0]
        if module not in {"cv2", "onnx", "onnxruntime", "google"} and not isinstance(
            error, (ImportError, OSError, RuntimeError, ValueError)
        ):
            raise error
        diagnostics.exception(error, "快速识别初始化失败，回退 MaaFramework")
        self._batch = None
        self.fallback = type(error).__name__
        profiling.bump(
            "recognize.fallback",
            platform="PC" if getattr(self, "pc", False) else "Android",
            reason=type(error).__name__,
        )

    @staticmethod
    def _engine(provider):
        return build_engine(provider)

    def _load_batch(self):
        try:
            from .batch_ocr import BatchOCR

            return BatchOCR(ASSETS / "resource" / "model" / "ocr")
        except Exception as exc:  # noqa: BLE001 - filtered by _disable_batch
            self._disable_batch(exc)
            return None

    @contextmanager
    def timed_ocr(self):
        """Use the optional batch reader only for the timed part of a task."""
        if not self._auto_batch or self._batch is not None or self.fallback:
            yield
            return
        self._batch = self._standby_batch or self._load_batch()
        try:
            yield
        finally:
            # A failed reader disables itself during recognition. Never restore it.
            self._standby_batch, self._batch = self._batch, None

    def __init__(self, *, provider: str | None = None, pc=False):
        self.pc = pc
        self._read_depth = 0
        self.tasker, self.resource, self.provider = self._engine(provider)
        self._line_engine = None
        self._batch = None
        self._patterns = {}
        self.fallback = ""
        # The packaged worker has its own fast/standard build switch. Respect
        # explicit providers, including "auto", in the source desktop worker.
        self._standby_batch = None
        self._auto_batch = (
            not pc and provider is None and "MSA_VISION_EP" not in os.environ
            and bool(os.getenv("MSA_DESKTOP_PID")) and not getattr(sys, "frozen", False)
        )
        mode = (provider or os.getenv("MSA_VISION_EP", "auto")).strip().lower()
        if mode == "fast":
            self._batch = self._load_batch()
        from .capabilities import resolve_template

        self.templates = {}
        self.template_sources = {}
        self.edges = {}
        self.menu_icons = {}
        self.mail_parts = []
        for key in ICONS:
            resolved = resolve_template(
                key, pc=pc, user_root=USER, builtin_root=ASSETS
            )
            if resolved is None:
                continue
            path, rect, source = resolved
            with Image.open(path) as icon:
                pattern = as_bgr(icon)
                if self.resource.override_image(path.name, pattern):
                    self._patterns[path.name] = pattern
                    self.templates[key] = rect
                    self.template_sources[key] = source
                    if (
                        key
                        in (
                            "home_anchor",
                            "bag",
                            "menu",
                            "mail",
                            "events",
                            "close",
                            "warrant_book",
                            "warrant_log",
                        )
                        and min(icon.size) >= 10
                    ):
                        self.edges[key] = icon_edges(icon)
                        if key in ("home_anchor", "bag", "menu"):
                            self.menu_icons[key] = icon.copy()
                    if key == "mail" and min(icon.size) >= 16:
                        # Keep both folds of the envelope. The top right
                        # corner changes when an unread indicator appears.
                        w, h = icon.size
                        for name, crop_rect in (
                            ("mail_left.png", (0, 0, round(w * 0.70), h)),
                            ("mail_bottom.png", (0, round(h * 0.38), w, h)),
                        ):
                            if self.resource.override_image(
                                name, as_bgr(icon.crop(crop_rect))
                            ):
                                self.mail_parts.append((name, crop_rect[1]))

    def menu_mail(self, view, data):
        """Recover one calibrated envelope on an independently identified menu."""
        from maa.pipeline import JRecognitionType, JTemplateMatch

        if (
            len(self.mail_parts) != 2
            or view.size != screens.BASE
            or view.find("mail")
            or not view.in_menu
            or view.scene != "home"
            or not view.single("close")
            or screens.overlay(view)
            or not (view.single("guide") or view.single("estate"))
        ):
            return None
        x, y, right, bottom, w, h = self.templates["mail"]
        if (w, h) != view.size or not (
            4 <= x < right <= w - 4 and 4 <= y < bottom <= h - 4
        ):
            return None
        width, height = right - x, bottom - y
        origins = []
        scores = []
        for name, offset in self.mail_parts:
            matches = self.recognize(
                JRecognitionType.TemplateMatch,
                JTemplateMatch(
                    template=[name],
                    roi=(x - 4, y - 4, width + 8, height + 8),
                    threshold=[RULES["template_score"]],
                ),
                data,
            )
            if len(matches) != 1:
                return None
            match = matches[0]
            u, v = match.box[:2]
            if max(abs(u - x), abs(v - offset - y)) > 4:
                return None
            origins.append((u, v - offset))
            scores.append(match.score)
        if origins[0] != origins[1]:
            return None
        u, v = origins[0]
        if data[v : v + height, u : u + width].max() < 185:
            return None
        return Hit.template("mail", (u, v, width, height), min(scores))

    def daylight_menu(self, screen, hits, raw):
        # In direct sunlight the fill changes drastically but the three outlines
        # remain in their calibrated positions. Never match a single loose icon.
        if screen.size != (1280, 720) or any(
            h.icon in ("menu", "mail", "events", "close", "battle_exit") for h in hits
        ):
            return
        limits = {"home_anchor": 0.62, "bag": 0.72, "menu": 0.62}
        if not limits.keys() <= self.edges.keys():
            return
        import numpy as np

        scores = {}
        for key in limits:
            x, y, r, b, w, h = self.templates[key]
            if (w, h) != screen.size or not (
                0 <= x < r <= w and 0 <= y < b <= h and 10 <= min(r - x, b - y)
            ):
                return
            crop = screen.crop((x, y, r, b))
            edge = self.edges[key]
            if (
                edge.size != 2 * (r - x) * (b - y)
                or np.percentile(np.asarray(crop.convert("L")), 95) < 211
            ):
                return
            scores[key] = float(edge @ icon_edges(crop))
        view = View(screen.size, hits)
        if view.guard:
            return
        reward = bool(screens.world_reward_label(view))
        if not daylight_match(scores, reward=reward) and not bright_sky_home(
            screen, scores, view
        ):
            height = upscaled_from(screen)
            if not reward or not height or not limits.keys() <= self.menu_icons.keys():
                return
            # Only the non-spending world label qualifies for this second pass.
            # Keep all three position, brightness and similarity requirements.
            scores = {
                key: float(
                    resampled_edges(self.menu_icons[key], height)
                    @ icon_edges(screen.crop(self.templates[key][:4]))
                )
                for key in limits
            }
            if not daylight_match(scores, reward=True):
                return
        x, y, r, b, *_ = self.templates["menu"]
        hits.append(
            Hit.template("menu", raw((x, y, r - x, b - y)), scores["menu"])
        )

    @property
    def backend(self):
        return "fast" if self._batch is not None else self.provider

    def recognize(self, kind, params, data):
        if getattr(self, "_read_depth", 0) or not profiling.enabled():
            return self._recognize(kind, params, data)
        started = perf_counter()
        try:
            return self._recognize(kind, params, data)
        finally:
            profiling.record(
                "recognize.partial",
                (perf_counter() - started) * 1000,
                platform="PC" if getattr(self, "pc", False) else "Android",
                backend=self.backend,
            )

    def _recognize(self, kind, params, data):
        from maa.pipeline import JOCR, JTemplateMatch

        left = top = 0
        if (
            isinstance(params, (JTemplateMatch, JOCR))
            and isinstance(params.roi, tuple)
            and len(params.roi) == 4
            and not any(params.roi_offset)
        ):
            x, y, w, h = params.roi
            if 0 <= x < x + w <= data.shape[1] and 0 <= y < y + h <= data.shape[0]:
                # Pass only the pixels requested by the caller across the
                # native boundary. Return matches in original frame coordinates.
                left, top = x, y
                data = data[y : y + h, x : x + w].copy()
                params = replace(params, roi=(0, 0, 0, 0))
        matches = None
        if self._batch is not None:
            try:
                if isinstance(params, JOCR) and params == JOCR(
                    only_rec=params.only_rec, threshold=params.threshold
                ):
                    matches = self._batch.read(
                        data, line=params.only_rec, threshold=params.threshold
                    )
                elif (
                    isinstance(params, JTemplateMatch)
                    and len(params.template) == 1
                    and params.method == 5
                    and not params.green_mask
                    and params.roi == (0, 0, 0, 0)
                    and (pattern := self._patterns.get(params.template[0])) is not None
                ):
                    matches = self._batch.match(data, pattern, params.threshold[0])
            except Exception as exc:  # noqa: BLE001 - filtered by _disable_batch
                # Recover on the same frame. Never reuse a previous result or
                # leave a partially read list of controls after a device loss.
                self._disable_batch(exc)
        if matches is None:
            matches = self._maa(kind, params, data)
        if left or top:
            for match in matches:
                x, y, w, h = match.box
                match.box = [left + x, top + y, w, h]
        return matches

    def _maa(self, kind, params, data):
        from maa.pipeline import JOCR

        tasker = self.tasker
        if isinstance(params, JOCR) and params.only_rec and self.provider != "cpu":
            # Keep the GPU's single-line input shape independent of the
            # variable batches created by full-screen text detection.
            if self._line_engine is None:
                try:
                    self._line_engine = self._engine(self.provider)
                except RuntimeError:
                    self._line_engine = (self.tasker, self.resource, self.provider)
            tasker = self._line_engine[0]
        job = tasker.post_recognition(kind, params, data).wait()
        try:
            result = job.get()
            if not result or not result.nodes or not result.nodes[0].recognition:
                raise RuntimeError("MaaFramework 未返回识别结果。")
            return result.nodes[0].recognition.filtered_results
        finally:
            tasker.clear_cache()

    def read(self, image: Image.Image) -> View:
        if not profiling.enabled():
            return self._read(image)
        started = perf_counter()
        self._read_depth += 1
        try:
            return self._read(image)
        finally:
            self._read_depth -= 1
            profiling.record(
                "recognize.full",
                (perf_counter() - started) * 1000,
                platform="PC" if getattr(self, "pc", False) else "Android",
                backend=self.backend,
            )

    def _read(self, image: Image.Image) -> View:
        from maa.pipeline import JOCR, JRecognitionType, JTemplateMatch

        screen = normalized(image)
        data = as_bgr(screen)
        pc = getattr(self, "pc", False)
        if int(data[:, :, 1].max()) < 21 and screen.convert("L").getextrema()[1] < 12:
            return View(image.size, [], True, pc=pc)
        if transition_card(screen):
            return View(image.size, [], transition=True, pc=pc)
        scale = image.height / screen.height

        def raw(box):
            return tuple(round(n * scale) for n in box)

        texts = self.recognize(JRecognitionType.OCR, JOCR(threshold=0.5), data)
        hits = [Hit(re.sub(r"\s+", "", t.text), raw(t.box), t.score) for t in texts]
        view = View(image.size, hits, pc=pc)
        if not view.pc and image.size == screens.BASE and (hint := screens.reward_energy_hint(view)):
            box = (1106, 26, 72, 30)
            lines = self.recognize(
                JRecognitionType.OCR, JOCR(roi=box, only_rec=True, threshold=0.96), data
            )
            if len(lines) == 1 and lines[0].text.strip() == hint.text[:-1]:
                hits[hits.index(hint)] = Hit(hint.text[:-1], box, lines[0].score)
        if image.size == screens.BASE and screens.blue_intro(view):
            import numpy as np

            # Only the first page has a bright right arrow and a dim left one.
            def bright(x):
                return (
                    np.asarray(screen.crop((x - 8, 296, x + 8, 314))).min(2) > 148
                ).sum()

            if 20 < bright(1034) < 100 and bright(246) < 12:
                hits.append(Hit("下一页", (1026, 296, 16, 18), 1, "blue_next"))
        if (
            view.guide_header
            and not view.single("training")
            and screen.size == (1280, 720)
        ):
            # The icon beside this word is sometimes joined to the text by full-frame OCR.
            roi = (438, 146, 41, 28) if view.pc else tuple(RULES["guide"]["training_roi"])
            for match in self.recognize(
                JRecognitionType.OCR, JOCR(roi=roi, only_rec=True, threshold=0.92), data
            ):
                if match.text.strip() == "历练":
                    hits.append(Hit("历练", raw(roi), match.score))
        # The spaced English letters are often split or missed by the text detector.
        # Read this region directly, only after confirming the title menu.
        if view.pc and view.on_title and view.size == screens.BASE and not view.guard:
            # The PC prompt uses spaced letters and a higher baseline. A
            # full-screen detector often returns only "LI", "C" and "K".
            roi = pc_ui.START_ROI
            prompt = self.recognize(
                JRecognitionType.OCR, JOCR(roi=roi, only_rec=True, threshold=0.89), data
            )
            if (len(prompt) == 1 and not pc_ui.title_prompts(view.find("start")) and not screens.overlay(view)
                    and re.sub(r"\s+", "", prompt[0].text).upper() == "CLICKTOSTART"):
                hits.append(Hit("CLICKTOSTART", roi, prompt[0].score, "start"))
        elif view.on_title and not view.single("start") and screen.width >= 820:
            x, y, w, h = RULES["title"]["start_roi"]
            roi = (x + (screen.width - 1280) // 2, y, w, h)
            prompt = self.recognize(
                JRecognitionType.OCR, JOCR(roi=roi, only_rec=True, threshold=0.84), data
            )
            for match in prompt:
                text = unicodedata.normalize(
                    "NFKC", re.sub(r"\s+", "", match.text)
                ).upper()
                if text == RULES["title"]["expected"]:
                    hits.append(Hit(text, raw(match.box), match.score, "start"))
        # The translucent menu can lose contrast in daylight. Only relax that
        # one template, after independently recognizing both home anchors.
        mail_ambiguous = False
        pre_scene = view.scene
        allowed_templates = SCENE_TEMPLATES.get(pre_scene)
        for key in sorted(self.templates, key=lambda k: k == "menu"):
            if key == "battle_prize":
                continue  # Scanned in the world, only after this run reached 10/10.
            if allowed_templates is not None and key not in allowed_templates:
                continue
            x1, y1, x2, y2, width, height = self.templates[key]
            if screen.size != (width, height):
                continue
            left, top = max(0, x1 - 64), max(0, y1 - 48)
            roi = (left, top, min(width, x2 + 64) - left, min(height, y2 + 48) - top)
            threshold = RULES["template_score"]
            if key == "menu" and has_home_anchors(hits):
                threshold = RULES["anchored_menu"]["min_score"]
            params = JTemplateMatch(
                template=[key + ".png"],
                roi=roi,
                threshold=[threshold],
                order_by="Score",
            )
            results = self.recognize(JRecognitionType.TemplateMatch, params, data)
            if key == "mail" and len(results) > 1:
                mail_ambiguous = True
            if len(results) == 1:
                match = results[0]
                if match.score < RULES["template_score"] and not (
                    key == "menu"
                    and valid_menu_fallback(hits, match.score, match.box, (x1, y1))
                ):
                    continue
                hits.append(Hit.template(key, raw(match.box), match.score))
        if allowed_templates is None and not view.pc:
            self.daylight_menu(screen, hits, raw)
        result = View(image.size, hits, pc=getattr(self, "pc", False))
        if (
            screen.size == (1280, 720)
            and not result.pc
            and result.in_menu
            and not result.guard
            and result.single("close")
        ):
            for key, label, region in (
                ("estate", "地产", (946, 404, 48, 24)),
                ("guide", "待办事项", (259, 302, 91, 26)),
            ):
                if result.single(key):
                    continue
                matches = self.recognize(
                    JRecognitionType.OCR,
                    JOCR(roi=region, only_rec=True, threshold=0.94),
                    data,
                )
                if len(matches) == 1 and matches[0].text == label:
                    hits.append(Hit(label, raw(region), matches[0].score))
            if not mail_ambiguous and (envelope := self.menu_mail(result, data)):
                hits.append(envelope)
        if result.size == screens.BASE:

            def read_field(box, threshold=0.94):
                rows = self.recognize(
                    JRecognitionType.OCR,
                    JOCR(roi=box, only_rec=True, threshold=threshold),
                    data,
                )
                return re.sub(r"\s+", "", rows[0].text) if len(rows) == 1 else ""

            if result.pc:
                from .pc_hud import enrich

                pc_ui.enrich(result, screen, read_field)
                enrich(result)
                if any(h.text == "领取奖励" for h in hits):
                    verify_pc_reward_energy(result, read_field)
            # On PC the gold crest obscures the final glyph after the fade.
            if (
                result.pc and not result.guard
                and screens.at(result, "获得", 639, 189)
                and screens.at(result, "再来一次", 809, 657, 16, 7, .95)
                and screens.at(result, "退出历练", 469, 658, 16, 7, .95)
                and not screens.at(result, "历练成功", 639, 159, 23, 10, .84)
            ):
                for rect in ((592, 146, 96, 28), (591, 145, 98, 30)):
                    if read_field(rect, .84) == "历练成功":
                        hits.append(Hit("历练成功", rect, .84))
                        break
            if (
                result.pc and not result.guard and not screens.map_name(result)
                and screens.at(result, "快速移动", 1083, 657, 18, 10, .94)
                and screens.at(result, "可获得奖励[：:]?", 964, 513, 32, 12)
                and screens.at(result, r"消耗精力[：:]\d+", 1083, 613, 25, 12, .88)
                and not any(h.text in screens.GROUP_BY_NAME and abs(h.point[0] - 984) <= 44
                            and abs(h.point[1] - 42) <= 13 for h in hits)
            ):
                # Full-frame OCR can drop 手 from 凶手的执意 even at 99%.
                # Only accept an exact catalogue match in both title crops.
                rect = (945, 28, 106, 27)
                name = read_field(rect)
                if name in screens.GROUP_BY_NAME and read_field((943, 27, 111, 29)) == name:
                    hits.append(Hit(name, rect, .94))
            if not result.pc and result.single("menu") and not result.guard:
                rect = (720, 366, 80, 28)
                if not screens.at(result, "开启历练", 756, 379, 14, 9, .95) and read_field(rect) == "开启历练":
                    hits.append(Hit("开启历练", rect))
            if result.pc and result.single("menu") and not result.guard:
                # Small floating gate titles can lose a character in full-frame OCR.
                # Anchor the crop to the category and require an exact catalogue entry.
                for h in tuple(hits):
                    x, y = h.point
                    if h.icon or h.score < .85 or not (300 <= x < 1040 and 78 <= y <= 405):
                        continue
                    group = next((g for g in GROUPS.values() if h.text == g["label"]), None)
                    if not group or any(t.text in group["stages"] and abs(t.point[0]-x) < 24
                                        and abs(t.point[1]-y+20) < 10 for t in hits):
                        continue
                    for rect in ((x-37,y-26,76,18),(x-38,y-27,80,21)):
                        label = read_field(rect, threshold=.84)
                        if label in group["stages"]:
                            hits.append(Hit(label,rect))
                            break
            event = result.event_name
            if result.pc and event:
                pc_sign_sidebar(result, read_field)
            if event == "fortnight" and not result.guard:
                fortnight_arrows(result, screen)
            elif event == "opening" and not result.guard:
                opening_arrows(result, screen)
            if result.scene == "guide":
                from .roam import mark_chests
                mark_chests(result, screen)
            if result.pc:
                pc_ui.estate_fields(result, read_field, screen)
                if result.scene in ("gift_talk", "gift_bag", "gift_selected"):
                    from . import pc_gift

                    pc_gift.verify_name(result, read_field)
            else:
                estate_fields(result, read_field)
            if any(h.text in ("侧写", "选择角色", "角色身份", "角色列表") for h in result.hits):
                from . import gift_profile

                gift_profile.enrich(result, screen, read_field)
            if result.scene == "item_received":
                from .free_rewards import read_center_count

                read_center_count(result, screen, read_field)
                if not result.reward_rgb:
                    from .warrant_rewards import read_drops

                    read_drops(result, screen, read_field)
            elif result.scene == "reward":
                from .warrant_rewards import read_drops

                read_drops(result, screen, read_field)
            elif result.scene in ("item_detail", "coffee_item"):
                from . import warrant_items

                warrant_items.enrich(result, screen)
        if result.scene in warrant.PAGES or result.scene in (
            "gift_bag",
            "gift_selected",
            "coffee_menu",
            "coffee_peak",
            "coffee_result",
            "coffee_clear",
        ):

            def digits(rect):
                results = self.recognize(
                    JRecognitionType.OCR,
                    JOCR(roi=rect, only_rec=True, threshold=0.87),
                    data,
                )
                return results[0].text.strip() if len(results) == 1 else ""

            if result.scene in ("coffee_menu", "coffee_peak", "coffee_result", "coffee_clear"):
                from .coffee import add_fields

                add_fields(result, digits, screen)
            elif result.scene in ("gift_bag", "gift_selected"):
                gifting.add_fields(result, screen, digits)
            else:
                warrant.enrich(result, screen, digits)
                if result.scene == "warrant_book" and result.size == screens.BASE:
                    from . import warrant_rewards

                    warrant_rewards.enrich(result, screen, read_field)
        if (
            screen.size == screens.BASE
            and (name := screens.stage_name(result))
            and screens.enemies(result)
            and screens.at(result, "进入历练", *((1112, 657) if result.pc else (1038, 663)))
        ):
            # A gold divider and the energy icon often split the selected title
            # and price. A cropped OCR read must corroborate the panel title.
            def region(box):
                rows = self.recognize(
                    JRecognitionType.OCR,
                    JOCR(roi=box, only_rec=True, threshold=0.84),
                    data,
                )
                return re.sub(r"\s+", "", rows[0].text) if len(rows) == 1 else ""

            if not screens.tier(result):
                regions = ((963, 68, 160, 27), (963, 66, 168, 30)) if result.pc else (
                    (853, 77, 175, 30), (847, 75, 183, 33)
                )
                for rect in regions:
                    label = region(rect)
                    if re.fullmatch(re.escape(name) + r"·?[一二三四五六]阶", label):
                        hits.append(Hit(label, rect))
                        break
            if not result.pc and not screens.stage_price(result):
                title = screens.at(
                    result, r"消耗[：:][.。·]?\d+", 1039, 617, 20, 10, 0.79
                )
                price = region((1067, 606, 27, 24))
                if title and price in ("30", "60") and re.fullmatch(
                    r"消耗[：:][.。·]?" + price, title.text
                ):
                    hits.remove(title)
                    hits.append(Hit("消耗：" + price, title.box))
            if screens.tier(result):
                for i, level in enumerate(screens.TIERS[1:], 1):
                    y = screens.tier_row(name, i, pc=result.pc)
                    rect = (65, y - 12, 103, 23) if result.pc else (115, y - 15, 128, 29)
                    if not screens.at(
                        result, re.escape(name) + r"·?" + level, 107 if result.pc else 173, y, 38, 14, 0.81
                    ):
                        label = region(rect)
                        if re.fullmatch(re.escape(name) + r"·?" + level, label):
                            hits.append(Hit(label, rect))
        if result.scene == "battle_stage":
            result.unlocked_tier = screens.unlocked_tier(result, screen)
        if result.size == screens.BASE and (
            result.scene == "battle_stage" or (not result.pc and result.scene == "training")
        ):
            verify_stage_energy(result, read_field, screen)
        if result.scene == "energy_refill":
            result.stabilizer_selected = screens.stabilizer_selected(screen, pc=result.pc)
        if result.scene == "training" and screen.size == (1280, 720):

            def read_control(rect):
                rows = self.recognize(
                    JRecognitionType.OCR,
                    JOCR(roi=rect, only_rec=True, threshold=0.94),
                    data,
                )
                if len(rows) == 1 and rows[0].score >= 0.94:
                    return Hit(rows[0].text.strip(), rect, rows[0].score)

            split_training_buttons(result, read_control)
            # On weekly cards the energy icon can merge with the cost in full-frame OCR.
            if not result.pc and not result.guard and not screens.overlay(result):
                for title in list(hits):
                    x, y = title.point
                    if (title.icon or title.score < .87 or not (294 < x < 1100 and 155 < y < 200)
                            or screens.GROUP_BY_NAME.get(title.text) != "cases"):
                        continue
                    if any(h.text.isdecimal() and abs(h.point[0]-x-122) < 36
                           and abs(h.point[1]-y) < 18 for h in hits):
                        continue
                    cost = read_control((x + 118, y - 11, 30, 24))
                    if cost and cost.text == str(screens.energy_cost(title.text)):
                        hits.append(cost)
            # The energy icon sometimes merges with the amount. Retry just the digits.
            for button in [
                t
                for t in hits
                if t.text == "前往"
                and 170 < t.point[1] / scale < 600
                and t.score > 0.85
            ]:
                bx, by = [round(n / scale) for n in button.point]
                if any(
                    t.text.isdecimal()
                    and t.score >= 0.78
                    and abs(t.point[0] / scale - (bx - 78)) < 30
                    and abs(t.point[1] / scale - by) < 17
                    for t in hits
                ):
                    continue
                roi = (bx - 97, by - 11, 37, 25)
                if roi[0] < 0:
                    continue
                for match in self.recognize(
                    JRecognitionType.OCR,
                    JOCR(roi=roi, only_rec=True, threshold=0.90),
                    data,
                ):
                    if re.fullmatch(r"[1-9]\d{0,2}", match.text):
                        hits.append(Hit(match.text, raw(roi), match.score))
        if result.scene == "mailbox":
            self.check_empty_mail(result, image)
        from .entry import mark_home_button
        mark_home_button(result, screen)
        return result

    @staticmethod
    def check_empty_mail(view, image):
        """Compare adjacent controls so a dim overlay cannot masquerade as disabled mail."""
        target = view.single("mail_all", bottom=0.85)
        ref = next(
            (
                t
                for t in view.hits
                if t.text == "删除已读" and t.point[1] > 0.85 * image.height
            ),
            None,
        )
        if not target or not ref or not 0.19 < target.point[0] / image.width < 0.37:
            return
        if abs(ref.point[1] - target.point[1]) > image.height * 0.025:
            return

        def level(hit):
            x, y, w, h = hit.box
            values = sorted(image.crop((x, y, x + w, y + h)).convert("L").tobytes())
            return values[int(0.975 * len(values))]

        if level(ref) >= 190 and level(target) < 150:
            view.hits.append(Hit("领取全部不可用", target.box, 1.0, "mail_empty"))
