"""Frame hit types and the scene-classifying `View`."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from PIL import Image

from . import mission, pc_ui, screens, warrant
from .dungeons import GROUPS
from .vision_data import EVENT_NAMES, ICONS, RULES


@dataclass(frozen=True)
class Hit:
    text: str
    box: tuple[int, int, int, int]
    score: float = 1.0
    icon: str = ""
    # Derived UI states also carry an icon key, but are not calibrated matches.
    template_match: bool = field(default=False, repr=False, compare=False)

    @classmethod
    def template(cls, key, box, score):
        return cls(ICONS[key], box, score, key, template_match=True)

    @property
    def point(self):
        x, y, w, h = self.box
        return x + w // 2, y + h // 2


@dataclass
class View:
    size: tuple[int, int]
    hits: list[Hit]
    dark: bool = False
    active_warrant: str = ""
    unlocked_tier: int = 0
    stabilizer_selected: bool = False
    transition: bool = False
    reward_rgb: bytes | None = field(default=None, repr=False, compare=False)
    rail_drops: tuple[tuple[int, bytes], ...] = field(
        default=(), repr=False, compare=False
    )
    detail_icons: tuple[bytes, ...] = field(default=(), repr=False, compare=False)
    pc: bool = False
    gift_roster: Image.Image | None = field(default=None, repr=False, compare=False)
    gift_origin: int = 123
    refill_plus: tuple[int, int] | None = None

    def find(self, key: str, *, partial=False, bottom=0.0) -> list[Hit]:
        test = re.search if partial else re.fullmatch
        return [
            h
            for h in self.hits
            if (
                h.icon == key
                if h.icon
                else h.score >= RULES["confidence"]
                and key in RULES["match"]
                and test(RULES["match"][key], h.text)
            )
            and h.point[1] >= bottom * self.size[1]
        ]

    def single(self, key: str, **kwargs) -> Hit | None:
        hits = self.find(key, **kwargs)
        # A dialog may leave the start text visible below its own button.
        if key == "start" and (
            (self.pc and self.size != screens.BASE) or (not self.pc and not self.on_title)
            or self.dark or self.transition or screens.overlay(self) or screens.free_claim_blocked(self)
        ):
            return None
        if self.pc and key == "start":
            # Keep an isolated central prompt visible to the entry guard.
            # Runner.press verifies the sidebar on both frames before input.
            hits = pc_ui.title_prompts(hits)
            if not hits:
                return pc_ui.title_start(self)
        if key == "start" and not self.pc:
            # Generic prompts also occur in event descriptions. Use the same
            # centered band as the local TAP TO START read and the title rail.
            _, y, width, height = RULES["title"]["start_roi"]
            scale = self.size[1] / 720
            hits = [
                hit for hit in hits
                if abs(hit.point[0] - self.size[0] / 2) <= width * scale / 2
                and abs(hit.point[1] - (y + height / 2) * scale) <= height * scale
            ]
        if self.pc and key in pc_ui.ENTRIES:
            return pc_ui.target(self, key, hits)
        if key == "mail_all":
            if self.find("mail_empty"):
                return None
            if self.pc:
                return pc_ui.mail_claim(self, hits)
            # A letter may quote the button label verbatim. Verify the same
            # bottom row that check_empty_mail uses to assess disabled text.
            if len(hits) != 1 or self.transition or screens.overlay(self):
                return None
            target = hits[0]
            delete = screens.at(self, "删除已读", 111, 661, 36, 22, .85)
            if (delete and screens.at(self, "邮件|邮箱|信箱|我的邮件", 118, 45, 50, 19, .85)
                    and target.score >= .9 and abs(target.point[0] - 338) <= 48
                    and abs(target.point[1] - 661) <= 22
                    and abs(target.point[1] - delete.point[1]) <= 16):
                return target
            return None
        if key in warrant.BUTTONS:
            if self.size != (1280, 720):
                return None
            point = warrant.button_position(self, key)
            hits = [
                h
                for h in hits
                if warrant.inside(h, point) and h.score >= 0.9
            ]
            return hits[0] if len(hits) == 1 else None
        if key in EVENT_NAMES:
            hits = [h for h in hits if h.point[0] < 0.25 * self.size[0]]
            if key == "opening" and len(hits) == 1:
                return replace(hits[0], text="开幕签到")
        if key == "training":
            if self.pc:
                return screens.at(self, "历练", 458, 160, 20, 12)
            hits = [
                h
                for h in hits
                if 0.23 * self.size[0] < h.point[0] < 0.39 * self.size[0]
                and 0.12 * self.size[1] < h.point[1] < 0.20 * self.size[1]
            ]
        if key in GROUPS:
            hits = [
                h
                for h in hits
                if 0.045 * self.size[0] < h.point[0] < 0.205 * self.size[0]
                and 0.22 * self.size[1] < h.point[1] < 0.87 * self.size[1]
                and h.score >= 0.90
            ]
        if key == "guide":
            hits = [
                h
                for h in hits
                if 0.20 * self.size[0] < h.point[0] < 0.28 * self.size[0]
                and 0.34 * self.size[1] < h.point[1] < 0.47 * self.size[1]
                and h.score >= 0.90
            ]
        if key == "estate":
            return (
                screens.at(self, "地产", 970, 414, 18, 10, 0.94)
                if self.in_menu
                else None
            )
        if key == "sign_take":
            hits = self.sign_targets
        if len(hits) == 1:
            return hits[0]
        if key == "events":
            icons = [h for h in hits if h.icon == "events"]
            if len(icons) == 1 and all(
                abs(h.point[0] - icons[0].point[0]) < self.size[0] * 0.11
                and abs(h.point[1] - icons[0].point[1]) < self.size[1] * 0.07
                for h in hits
            ):
                return icons[0]
        # An OCR label and the calibrated template may overlap on the same control.
        if hits and all(
            abs(h.point[0] - hits[0].point[0]) < 18
            and abs(h.point[1] - hits[0].point[1]) < 18
            for h in hits
        ):
            return max(hits, key=lambda h: h.score)
        return None

    @property
    def guard(self) -> str:
        # Multiple scene checks inspect the same frame. Hit objects are
        # frozen, but enrichment can append or replace any element.
        hits = tuple(self.hits)
        if hits != getattr(self, "_guard_hits", None):
            self._guard_reason = self._check_guard()
            self._guard_hits = hits
        return self._guard_reason

    def _check_guard(self):
        for key, reason in [
            ("agreement", "请手动阅读并处理用户协议与隐私政策"),
            ("login", "请在游戏中完成登录或身份验证"),
            ("download", "请等待游戏资源更新完成"),
            ("blocked", "发现需要手动确认的提示"),
        ]:
            if any(
                not h.icon
                and h.score >= 0.52
                and re.search(RULES["match"][key], h.text)
                for h in self.hits
            ):
                if key == "download":
                    percent = next(
                        (
                            h.text
                            for h in self.hits
                            if re.fullmatch(r"\d{1,3}(?:\.\d+)?%", h.text)
                        ),
                        "",
                    )
                    if percent:
                        return f"资源下载中 · {percent}，请完成后再运行"
                return reason
        return ""

    @property
    def event_name(self):
        names = [
            name
            for name in EVENT_NAMES
            if any(
                h.point[0] > self.size[0] * 0.43 and h.point[1] < self.size[1] * 0.33
                for h in self.find(name)
            )
        ]
        return names[0] if len(names) == 1 else ""

    @property
    def pending_sign(self):
        # The "tomorrow" ribbon belongs to a different card. A pending reward
        # inside today's event has priority over every older claimed card.
        name = self.event_name
        if not name or self.size != screens.BASE or not self.find("events"):
            return []
        return [
            h
            for h in self.hits
            if not h.icon
            and h.text == "待领取"
            and h.score >= 0.90
            and (
                name == "fortnight"
                and 650 < h.point[0] < 1220
                and min(abs(h.point[1] - y) for y in (385, 574)) <= 18
                or name == "opening"
                and 355 < h.point[0] < 1210
                and abs(h.point[1] - 629) <= 18
            )
        ]

    @property
    def sign_cost_score(self):
        return max((
            hit.score for hit in self.hits if not hit.icon and hit.score >= .5
            and (re.search(RULES["match"]["sign_cost"], hit.text)
                 or screens.dialog_label(hit, self.size))
        ), default=0)

    @property
    def sign_targets(self):
        if self.sign_cost_score:
            return []
        w, h = self.size
        name = self.event_name
        if not name:
            # A generic activity page needs an explicit daily label.
            return [
                t
                for t in self.find("sign_take", bottom=0.42)
                if t.icon
                or t.text
                in ("今日签到", "领取今日奖励", "今日可领", "今日可领取", "今日可签到")
            ]
        # Only accept buttons in the reward grid of the currently selected event.
        left, top = (0.50, 0.30) if name == "fortnight" else (0.28, 0.49)
        return self.pending_sign + [
            t
            for t in self.find("sign_take")
            if left * w < t.point[0] < 0.95 * w and top * h < t.point[1] < 0.92 * h
        ]

    @property
    def fortnight_grid(self):
        if self.event_name != "fortnight" or self.size != screens.BASE:
            return ()
        if self.single("fortnight_prev"):
            rows = ((385,(720,858,996,1134)), (574,(720,858,1065)))
        elif self.single("fortnight_next"):
            rows = ((385,(720,858,1065)), (574,(720,858,996,1134)))
        else:
            return ()
        return tuple(screens.value(self, "待签到|已领取|待领取", x, y, 24, 15, .82)
                     for y, cols in rows for x in cols)

    @property
    def opening_grid(self):
        if self.event_name != "opening" or self.size != screens.BASE:
            return ()
        if self.single("opening_next"):
            cols = (426, 563, 701, 838, 975, 1113)
        elif self.single("opening_prev"):
            cols = (458, 595, 733, 870, 1007, 1145)
        else:
            return ()
        return tuple(
            screens.value(self, "待签到|已领取|待领取", x, 629, 26, 16, 0.82)
            for x in cols
        )

    @property
    def sign_status(self):
        if risk := self.sign_cost_score:
            # Weak OCR is a reason to wait for clean frames, never a free offer.
            return "blocked" if risk >= RULES["confidence"] else "unknown"
        pending = [
            h for h in self.hits if not h.icon and h.score >= 0.5 and "待领取" in h.text
        ]
        if pending and (len(pending) != 1 or self.pending_sign != pending):
            return "ambiguous"
        if self.sign_targets:
            if self.find("sign_done") or not self.single("sign_take"):
                return "ambiguous"
            return "available"
        if self.find("sign_done") or (
            self.event_name and self.find("tomorrow") and self.find("taken")
        ):
            return "done"
        grid = self.fortnight_grid
        if grid and all(grid):
            if self.single("fortnight_prev") and grid.count("已领取") == 7:
                return "done"
            if grid.count("待签到") == 7 or grid.count("已领取") == 7:
                return "other_week"
        ogrid = self.opening_grid
        if ogrid and all(ogrid):
            if self.single("opening_prev") and ogrid.count("已领取") == 6:
                return "done"
            if ogrid.count("已领取") == 6 or ogrid.count("待签到") == 6:
                return "other_week"
        return "unknown"

    @property
    def loading_progress(self) -> str | None:
        """A missed percent sign is common on the small animated progress ring."""
        w, h = self.size
        if not any(
            t.point[0] < w * 0.23 and t.point[1] > h * 0.94 and "UID" in t.text.upper()
            for t in self.hits
        ):
            return None
        tip = any(
            t.box[0] < 0.10 * w
            and 0.85 * h < t.point[1] < 0.94 * h
            and len(t.text) >= 12
            and t.box[2] > 0.28 * w
            for t in self.hits
        )
        for t in self.hits:
            if not (
                0.89 * w < t.point[0] < 0.965 * w
                and 0.87 * h < t.point[1] < 0.965 * h
                and t.score >= 0.65
            ):
                continue
            match = re.fullmatch(r"(100|\d{1,2})([%％]?)", t.text)
            if match and (match[2] or tip):
                return match[1] + "%"
        return "" if tip else None

    @property
    def combat_article(self) -> bool:
        # The right panel plays a combat video. Only the two fixed headers
        # identify the encyclopedia, not the contents of the video or menu.
        w, h = self.size
        headers = {
            hit.text
            for hit in self.hits
            if not hit.icon
            and hit.score >= 0.80
            and 0.06 * w < hit.point[0] < 0.21 * w
            and 0.01 * h < hit.point[1] < 0.12 * h
        }
        return {"教程百科", "战斗"} <= headers

    @property
    def scene(self) -> str:
        inputs = (
            self.pc,
            self.size,
            self.dark,
            self.transition,
            self.active_warrant,
            self.unlocked_tier,
            self.stabilizer_selected,
            self.detail_icons,
            tuple(self.hits),
        )
        if inputs != getattr(self, "_scene_inputs", None):
            self._scene_name = self._classify()
            self._scene_inputs = inputs
        return self._scene_name

    def _classify(self):
        if self.guard:
            return "manual"
        if self.dark:
            return "black"
        if self.transition:
            return "world_loading"
        if self.size[0] <= self.size[1]:
            return "portrait"
        if self.combat_article:
            return "combat_article"
        if panel := screens.scene(self):
            return panel
        if self.pc and (lesson := pc_ui.practice_scene(self)):
            return lesson
        if (
            screens.at(self, "馨西亚二世", 187, 278, 28, 12, 0.91)
            and screens.at(self, "千金", 128, 252)
            and screens.at(self, "证人", 134, 344)
            and screens.at(self, "点击空白处继续", 646, 654, 28, 11, 0.95)
            and not screens.overlay(self)
        ):
            return "sign_showcase"
        if mission.coffee_result(self):
            return "coffee_result"
        if mission.coffee_clear(self):
            return "coffee_clear"
        if mission.coffee_failed(self):
            return "coffee_failed"
        if self.find("reward"):
            return "reward"
        if subpage := warrant.page(self):
            return subpage
        if destination := mission.scene(self):
            return destination
        if not self.pc and self.single("battle_exit"):
            if self.single("battle_attack") and any(
                h.text.startswith("蓄力攻击")
                and h.score >= 0.85
                and 230 < h.point[1] < 286
                and h.point[0] < 300
                for h in self.hits
            ):
                return "practice_hold"
            if self.single("practice_title") and self.single("battle_attack"):
                return "practice"
            if any(h.text == "解锁训练" for h in self.hits):
                return "practice_unlock"
            if any(h.text == "开启历练" for h in self.hits):
                return "practice_entry"
            return "battle_hud"
        if self.guide_header:
            # The same three tab labels are always visible. Read the active subtitle.
            for label, scene in (
                ("combat_guide", "tutorial"),
                ("training", "training"),
                ("roam", "guide"),
            ):
                if any(
                    t.point[0] < self.size[0] * 0.2
                    and t.point[1] < self.size[1] * 0.105
                    for t in self.find(label)
                ) and (
                    scene != "training"
                    or sum(bool(self.single(k)) for k in GROUPS) >= 2
                ):
                    return scene
            return "unknown"
        if any(t.text == "道具详情" for t in self.hits) and any(
            t.text == "获得途径" for t in self.hits
        ):
            return "item_detail"
        if any(h.text.startswith("动机数量") for h in self.hits) and any(
            h.text == "背包" for h in self.hits
        ):
            return "inventory"
        if (self.find("mail") or self.find("mail_context")) and (
            self.find("mail_all")
            or self.find("mail_empty")
            or (self.find("mail") and self.find("mail_context"))
        ):
            return "mailbox"
        sign_page = any(h.icon == "sign" for h in self.hits) or any(
            h.point[0] > self.size[0] * 0.32 for h in self.find("sign")
        )
        if self.event_name and self.find("events"):
            return "signin"
        if self.find("events") and (self.find("sign") or self.event_rows):
            return "event_list"
        if sign_page and (
            self.find("sign_context", partial=True)
            or self.find("sign_done")
            or self.find("sign_take", bottom=0.42)
        ):
            return "signin"
        if self.single("start") and (self.on_title or not self.find("home")):
            return "title"
        if self.on_title:
            return "title_loading"
        if self.pc:
            return "home" if self.in_menu or self.single("menu") else "unknown"
        if (
            any(h.icon in ("home_anchor", "menu", "mail", "events") for h in self.hits)
            or len({h.text for h in self.find("home")}) >= 2
            or (self.find("mail") and self.find("events"))
            or (self.find("menu") and self.find("home"))
        ):
            return "home"
        return "inner_page" if self.single("inner_home") else "unknown"

    @property
    def event_rows(self):
        """Only a complete, aligned sidebar can establish absent sign-in events."""
        if self.pc:
            return pc_ui.event_rows(self)
        if (self.transition or screens.overlay(self)
                or not screens.at(self, "城中大事", 167, 46, 36, 16)):
            return ()
        rows = sorted(
            (h for h in self.hits if not h.icon and h.score >= .5
             and 45 < h.point[0] < 290 and 115 < h.point[1] < 690),
            key=lambda h: h.point[1],
        )
        # Android tabs start at y=167, with an 89 px pitch. Require coverage
        # to the bottom of the sidebar or a visible end-of-list caption.
        footer = rows and re.fullmatch("没有更多了?|已到底部|已全部显示", rows[-1].text)
        if footer:
            end = rows.pop()
            if end.score < .85 or not rows or end.point[1] - rows[-1].point[1] > 110:
                return ()
        if not (3 if footer else 6) <= len(rows) <= 6:
            return ()
        for index, row in enumerate(rows):
            if (row.score < .85 or not 2 <= len(row.text) <= 16
                    or abs(row.point[1] - (167 + index * 89)) > 18
                    or not re.search(r"[\u4e00-\u9fff]", row.text)):
                return ()
            if re.search("签到|开幕|十四|四日|推演", row.text) and not (
                row in self.find("opening") or row in self.find("fortnight")
            ):
                return ()
        return tuple(rows)

    @property
    def guide_header(self):
        return any(
            t.point[0] < self.size[0] * 0.22 and t.point[1] < self.size[1] * 0.1
            for t in self.find("guide")
        )

    @property
    def in_menu(self):
        if self.pc:
            return pc_ui.menu(self)
        return any(h.icon in ("mail", "events") for h in self.hits) or (
            self.find("events") and len(self.find("home")) >= 2
        )

    @property
    def on_title(self):
        menu = set(RULES["title"]["right_menu"])
        found = {
            h.text
            for h in self.hits
            if h.score >= 0.78 and h.text in menu and h.point[0] > self.size[0] * 0.86
        }
        if self.pc:
            return "登出" in found and len(found) >= 4
        # The smaller Android rail can lose multiple short labels during a
        # fade. Its logout action or three separate labels establish context.
        return len(found) >= 3 or ("登出" in found and len(found) >= 2)
