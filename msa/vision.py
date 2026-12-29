"""Local recognition on a supplied frame. Maa never receives an input-capable controller."""

from __future__ import annotations

import json
import os
import re
import sys
from contextlib import contextmanager
from dataclasses import replace
from time import perf_counter

from PIL import Image, ImageStat

from . import (
    android_mail,
    diagnostics,
    failure_trace,
    gifting,
    pc_ui,
    profiling,
    screens,
    training_grid,
    vision_fields,
    warrant,
)
from .dungeons import GROUPS
from .page_readiness import check_content
from .ui_stability import near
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
                    if key == "close" and not pc and min(icon.size) >= 38:
                        # On translucent pages the background shows through the
                        # outer arms. Keep the central 21 × 22 of the stock 45 × 46.
                        pad = round(min(icon.size) * .26)
                        core = pattern[pad:-pad, pad:-pad].copy()
                        if self.resource.override_image("estate_close_core.png", core):
                            self._patterns["estate_close_core.png"] = core

    def _recover_close(self, view, screen, data, params):
        """Locate a single bright centre, then verify the full cross at that location."""
        from maa.pipeline import JRecognitionType

        estate = view.scene == "estate"
        if estate:
            if not screens.income(view):
                return None
        elif view.scene == "gift_bag":
            # Only the idle bag. The footer changes when a gift is selected.
            if (view.size != screens.BASE or screens.overlay(view) or screens.free_claim_blocked(view)
                    or not screens.at(view, "赠送礼物", 163, 44)
                    or not screens.at(view, "请选择要赠送的礼物", 1120, 670)
                    or any(h.icon == "gift_mark" or h.text in {"清空选择", "赠送"} for h in view.hits)):
                return None
        else:
            return None
        name = "estate_close_core.png"
        if name not in self._patterns or "close" not in self.edges:
            return None
        # Sunlit rooftops show through the estate cross. Its centre remains
        # distinct, but the surrounding outline can fall to .788.
        threshold = .90 if estate else RULES["template_score"]
        core = replace(params, template=[name], threshold=[threshold])
        matches = self.recognize(JRecognitionType.TemplateMatch, core, data)
        if len(matches) != 1 or matches[0].score < threshold:
            return None
        x, y, w, h = matches[0].box
        center = (x + w // 2, y + h // 2)
        if not near(center, (1185, 42), 12):
            return None
        left, top, right, bottom = self.templates["close"][:4]
        width, height = right - left, bottom - top
        x, y = center[0] - width // 2, center[1] - height // 2
        edge = self.edges["close"]
        if edge.size != 2 * width * height:
            return None
        outline = icon_edges(screen.crop((x, y, x + width, y + height)))
        if float(edge @ outline) < (.74 if estate else .80):
            return None
        return Hit.template("close", (x, y, width, height), matches[0].score)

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
        view = self._profiled_read(image)
        failure_trace.observed(image, view)
        return view

    def _profiled_read(self, image: Image.Image) -> View:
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
        from maa.pipeline import JOCR, JRecognitionType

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

        def read_lines(box, threshold, *, source=data):
            return self.recognize(
                JRecognitionType.OCR, JOCR(roi=box, only_rec=True, threshold=threshold), source
            )

        def read_field(box, threshold=0.94, *, source=data):
            rows = read_lines(box, threshold, source=source)
            return re.sub(r"\s+", "", rows[0].text) if len(rows) == 1 else ""

        def detect(region=(0, 0, 0, 0), *, line=False, source=data):
            if line:
                texts = read_lines(region, .90, source=source)
            else:
                texts = self.recognize(JRecognitionType.OCR, JOCR(roi=region, threshold=0.5), source)
            return [Hit(re.sub(r"\s+", "", t.text), raw(t.box), t.score) for t in texts]

        hits = detect()
        view = View(image.size, hits, pc=pc)
        if pc and "msa_wide_bgr" in screen.info and any(h.text in ("侧写", "赠送礼物") for h in hits):
            from .pc_gift import recover_panel

            recover_panel(view, screen, detect)
        vision_fields.recover_scene_cues(view, screen, read_lines)
        vision_fields.recover_navigation_labels(view, screen, raw, read_lines, RULES)
        if not pc and view.size == screens.BASE:
            estate_fields(view, read_field)
        mail_ambiguous = self._match_templates(view, screen, data, raw)

        result = View(image.size, hits, pc=pc)
        if (
            screen.size == (1280, 720)
            and not result.pc
            and result.in_menu
            and not result.guard
            and result.single("close")
        ):
            vision_fields.recover_menu_labels(result, raw, read_lines)
            if not mail_ambiguous and (envelope := self.menu_mail(result, data)):
                hits.append(envelope)
        if result.size == screens.BASE:
            self._read_base_fields(result, screen, read_field)
        self._read_activity_fields(result, screen, read_lines, read_field)

        # Stage crops use the normalized screen even on a scaled source frame.
        if screen.size == screens.BASE:
            vision_fields.recover_stage_labels(result, read_field)
        if result.scene == "battle_stage":
            result.unlocked_tier = screens.unlocked_tier(result, screen)
        if result.size == screens.BASE and (
            result.scene == "battle_stage" or (not result.pc and result.scene == "training")
        ):
            verify_stage_energy(result, read_field, screen)
        if result.scene == "energy_refill":
            result.stabilizer_selected = screens.stabilizer_selected(screen, pc=result.pc)
            vision_fields.recover_refill_stock(result, screen, read_lines)
        if result.scene == "training" and screen.size == (1280, 720):

            def read_control(rect):
                rows = read_lines(rect, 0.94)
                if len(rows) == 1 and rows[0].score >= 0.94:
                    return Hit(rows[0].text.strip(), rect, rows[0].score)

            if not training_grid.recover(result, read_control) and not result.pc:
                split_training_buttons(result, read_control)
                vision_fields.recover_training_costs(result, scale, raw, read_control, read_lines)
        if not pc and screen.size == screens.BASE and (
            result.scene == "mailbox" or (result.scene == "unknown" and result.find("mail_context"))
        ):
            android_mail.recover(result, detect)
        if result.scene == "mailbox":
            self.check_empty_mail(result, image)
        from .entry import mark_home_button
        mark_home_button(result, screen)
        return check_content(result, screen)

    def _match_templates(self, view, screen, data, raw) -> bool:
        """Append unique template hits and report an ambiguous mail icon."""
        from maa.pipeline import JRecognitionType, JTemplateMatch

        hits = view.hits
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
            if (key == "close" and not results and not view.pc and pre_scene in {"estate", "gift_bag"}
                    and (close := self._recover_close(view, screen, data, params))):
                hits.append(close)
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
        return mail_ambiguous

    @staticmethod
    def _read_base_fields(result, screen, read_field):
        """Read controls with positions calibrated on a native 1280x720 frame."""
        hits = result.hits
        if result.pc:
            from .pc_hud import enrich

            pc_ui.enrich(result, screen, read_field)
            enrich(result)
            if any(h.text == "营业完成" for h in hits):
                from .pc_coffee import recover_coin_amount

                recover_coin_amount(result, read_field)
            if any(h.text == "领取奖励" for h in hits):
                verify_pc_reward_energy(result, read_field)
        else:
            vision_fields.recover_event_sidebar(result, screen, read_field)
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
            # Only amounts have two matching local reads at screens.amount's threshold.
            pc_ui.estate_fields(result, read_field, screen, read_amount=lambda box: read_field(box, .87))
            if result.scene in ("gift_talk", "gift_bag", "gift_selected"):
                from . import pc_gift

                pc_gift.verify_name(result, read_field)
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

    @staticmethod
    def _read_activity_fields(result, screen, read_lines, read_field):
        """Keep the digit reader separate from text labels that remove internal spaces."""
        if result.scene in warrant.PAGES or result.scene in (
            "gift_bag",
            "gift_selected",
            "coffee_menu",
            "coffee_peak",
            "coffee_result",
            "coffee_clear",
        ):

            def digits(rect, **kwargs):
                results = read_lines(rect, 0.87, **kwargs)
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

    @staticmethod
    def check_empty_mail(view, image):
        """Compare verified labels so a dim overlay cannot masquerade as disabled mail."""
        if view.find("mail_empty"):
            return
        if view.pc:
            target = view.single("mail_all", bottom=.85)
            ref = next(
                (h for h in view.hits if h.text == "删除已读" and h.point[1] > .85 * image.height),
                None,
            )
            if (not target or not ref or not .19 < target.point[0] / image.width < .37
                    or abs(ref.point[1] - target.point[1]) > image.height * .025):
                return
        else:
            footer = android_mail.footer(view)
            target, ref = footer.claim, footer.reference
            if not target or not ref:
                return

        def level(hit):
            x, y, w, h = hit.box
            values = sorted(image.crop((x, y, x + w, y + h)).convert("L").tobytes())
            return values[int(0.975 * len(values))] if values else 0

        if level(target) < 150:
            if level(ref) >= 190:
                view.hits.append(Hit("领取全部不可用", target.box, 1.0, "mail_empty"))
            elif not view.pc:
                view.mail_issue = "领取按钮偏暗，缺少亮度对照"
