"""Local recognition on a supplied frame. Maa never receives an input-capable controller."""

from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path
from time import perf_counter

from PIL import Image, ImageStat

from . import diagnostics, gifting, mission, pc_ui, profiling, screens, warrant
from .dungeons import GROUPS
from .viewport import upscaled_from

ASSETS = Path(__file__).resolve().parents[1] / "assets"
USER = Path(os.getenv("MSA_DATA", str(ASSETS.parent / "user")))
RULES = json.loads((ASSETS / "rules.json").read_text(encoding="utf-8"))
RULES["match"].update({key: re.escape(g["label"]) for key, g in GROUPS.items()})
RULES["match"]["warrant"] = "侦探行令"
RULES["match"]["estate"] = "地产"
RULES["match"].update({"warrant_" + k: name for k, name in warrant.TABS.items()})
# Each template describes a particular role, not a persistent click coordinate.
ICONS = {
    "home_anchor": "主界面 · 固定标志",
    "close": "内页 · 关闭",
    "bag": "主界面 · 背包标志",
    "menu": "主界面 · 菜单入口",
    "mail": "菜单 · 邮箱入口",
    "events": "菜单 · 活动入口",
    "warrant_log": "侦探行令 · 纪事页签",
    "warrant_book": "侦探行令 · 行录页签",
    "warrant_close": "侦探行令 · 关闭",
    "mail_context": "邮箱页 · 固定标志",
    "sign": "签到页 · 活动标题",
    "sign_take": "签到页 · 今日可领按钮",
    "start": "标题页 · 进入游戏",
    "battle_exit": "场内 · 退出标志",
    "battle_attack": "场内 · 普攻图标",
    "battle_prize": "历练 · 奖励标记",
    "practice_title": "侦探教学 · 普攻标题",
}
EVENT_NAMES = {"fortnight": "十四日推演", "opening": "开幕签到"}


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
        if self.pc and key == "start" and not hits:
            return pc_ui.title_start(self)
        if self.pc and key in pc_ui.ENTRIES:
            return pc_ui.target(self, key, hits)
        if self.pc and key == "mail_all":
            return pc_ui.mail_claim(self, hits)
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
    def sign_targets(self):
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
        if self.find("sign_cost", partial=True):
            return "blocked"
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
        if self.find("events") and self.find("sign"):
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
        return "登出" in found and len(found) >= 4


SCENES = {
    "sign_showcase": "十四日推演 · 馨西亚二世",
    "estate": "城市地产",
    "energy_refill": "精力补充",
    "battle_assist": "战斗 · 是否开启辅助化解",
    "battle_defeat": "历练 · 战斗失败",
    "world_loading": "加载游戏场景",
    "battle_map": "历练 · 地图",
    "battle_pin": "前往最近的思维图钉",
    "battle_stage": "历练 · 难度选择",
    "battle_goal": "战斗 · 击败所有敌人",
    **mission.LABELS,
    **{key: "侦探行令 · " + name for key, name in warrant.PAGES.items()},
    "practice": "侦探教学 · 普攻练习",
    "practice_hold": "角色教学 · 蓄力攻击",
    "practice_entry": "训练场 · 等待靠近沙漏",
    "practice_unlock": "训练场 · 等待解锁训练",
    "battle_hud": "场内 · 等待确认操作",
    "combat_article": "教程百科 · 战斗",
    "guide": "待办事项 · 城中漫游",
    "tutorial": "作战范式 · 教程关卡",
    "training": "待办事项 · 历练",
    "item_detail": "道具详情",
    "inventory": "背包",
    "title_loading": "标题页 · 等待开始提示",
    "manual": "等待手动处理",
    "black": "画面全黑",
    "portrait": "等待横屏",
    "reward": "奖励弹窗",
    "mailbox": "邮箱",
    "signin": "活动签到",
    "event_list": "活动列表",
    "home": "主界面或菜单",
    "monthly_card": "月卡每日奖励",
    "monthly_card_reward": "月卡奖励结果",
    "title": "游戏标题页",
    "unknown": "未识别页面",
}


def has_home_anchors(hits: list[Hit]) -> bool:
    return {"bag", "home_anchor"} <= {
        hit.icon for hit in hits if hit.score >= RULES["template_score"]
    }


def valid_menu_fallback(hits, score, box, origin) -> bool:
    cfg = RULES["anchored_menu"]
    return (
        score >= cfg["min_score"]
        and has_home_anchors(hits)
        and max(abs(a - b) for a, b in zip(box[:2], origin))
        <= cfg["position_tolerance"]
    )


def normalized(image: Image.Image) -> Image.Image:
    # Preserve the aspect ratio. 720 refers to the short side on landscape screens.
    scale = 720 / image.height if image.width > image.height else 1
    return (
        image.resize(
            (round(image.width * scale), round(image.height * scale)),
            Image.Resampling.LANCZOS,
        )
        if scale != 1
        else image
    )


# Templates relevant once full-frame OCR already identifies a specific scene.
# Scenes not listed here ("unknown", "home", combat HUD) still scan all templates.
SCENE_TEMPLATES: dict[str, frozenset[str]] = {
    "manual": frozenset(),
    "black": frozenset(),
    "world_loading": frozenset(),
    "portrait": frozenset(),
    "combat_article": frozenset(),
    "sign_showcase": frozenset(),
    "reward": frozenset(),
    "monthly_card": frozenset(),
    "monthly_card_reward": frozenset(),
    "item_received": frozenset(),
    "item_detail": frozenset(),
    "coffee_result": frozenset(),
    "coffee_clear": frozenset(),
    "coffee_item": frozenset(),
    "coffee_exit": frozenset(),
    "coffee_heat": frozenset(),
    "coffee_foam": frozenset(),
    "coffee_score": frozenset(),
    "coffee_failed": frozenset(),
    "coffee_beans": frozenset(),
    "coffee_mix": frozenset(),
    "coffee_map": frozenset({"close"}),
    "cards_map": frozenset({"close"}),
    "battle_defeat": frozenset(),
    "battle_assist": frozenset(),
    "battle_pin": frozenset(),
    "battle_map": frozenset(),
    "energy_refill": frozenset(),
    "battle_stage": frozenset({"close"}),
    "battle_goal": frozenset({"battle_exit", "battle_attack"}),
    "warrant_book": frozenset(
        {"close", "warrant_close", "warrant_log", "warrant_book"}
    ),
    "warrant_log": frozenset({"close", "warrant_close", "warrant_log", "warrant_book"}),
    "warrant_preview": frozenset(
        {"close", "warrant_close", "warrant_log", "warrant_book"}
    ),
    "gift_roles": frozenset(),
    "gift_identity": frozenset({"close"}),
    "profile_gift": frozenset({"close"}),
    "gift_grid": frozenset(),
    "gift_visit": frozenset(),
    "gift_talk": frozenset(),
    "gift_locked": frozenset({"close"}),
    "gift_bag": frozenset({"close"}),
    "gift_selected": frozenset({"close"}),
    "estate": frozenset({"close"}),
    "coffee_menu": frozenset({"close"}),
    "coffee_peak": frozenset({"close"}),
    "city_events": frozenset({"close"}),
    "city_tasks": frozenset({"close"}),
    "inventory": frozenset({"close"}),
    "training": frozenset({"close"}),
    "tutorial": frozenset({"close"}),
    "guide": frozenset({"close"}),
    "mailbox": frozenset({"close", "mail_context"}),
    "signin": frozenset({"close", "sign", "sign_take"}),
    "event_list": frozenset({"close", "sign", "sign_take"}),
    "title": frozenset({"start"}),
    "title_loading": frozenset({"start"}),
}


def as_bgr(image: Image.Image):
    import numpy as np

    cached = getattr(image, "info", {}).get("msa_bgr")
    if (
        isinstance(cached, np.ndarray)
        and cached.dtype == np.uint8
        and cached.shape == (image.height, image.width, 3)
        and cached.flags.c_contiguous
    ):
        return cached
    rgb = image if image.mode == "RGB" else image.convert("RGB")
    return np.frombuffer(rgb.tobytes("raw", "BGR"), dtype=np.uint8).reshape(
        rgb.height, rgb.width, 3
    )


def transition_card(screen):
    """Detect the recurring loading card without OCR of the moving background."""
    if screen.size != screens.BASE:
        return False
    import numpy as np

    # Six tall narrow strokes in the center stay lit while the artwork changes.
    gray = np.asarray(screen.crop((300, 265, 980, 455)).convert("L"), dtype=np.int16)
    edges = gray[:, 5:-5] - np.maximum(gray[:, :-10], gray[:, 10:])
    lit = (edges > 23).sum(0)
    return all(
        max(lit[x - 308 : x - 301]) >= 135 for x in (325, 380, 475, 607, 790, 872)
    )


def daylight_match(scores, *, reward=False):
    # Against a pale sky the diamond behind the compass loses its dark edge.
    # Compensate only when both independent right-side outlines are stronger.
    a, b, m = (scores.get(k, 0) for k in ("home_anchor", "bag", "menu"))
    # Sunset puts the sun behind the right pair instead. In that case
    # demand a strong compass and combined agreement across all three.
    return (
        (a >= 0.62 and b >= 0.72 and m >= 0.62)
        or (a >= 0.35 and b >= 0.81 and m >= 0.68 and b + m >= 1.51)
        or (a >= 0.73 and b >= 0.66 and m >= 0.54 and a + b + m >= 1.97)
        # Looking down at the reward beam washes out all three icons.
        # Require the unique non-spending world interaction as a fourth anchor.
        or (reward and a >= 0.62 and b >= 0.65 and m >= 0.72 and a+b+m >= 2.08)
        or (reward and a >= 0.56 and b >= 0.73 and m >= 0.60 and a + b + m >= 1.94)
    )


def bright_sky_home(screen, scores, view):
    """A pale sky can wash out all three icons. Require both world controls."""
    if (
        screen.size != screens.BASE
        or view.size != screens.BASE
        or screens.overlay(view)
        or scores.get("home_anchor", 0) < 0.4
        or scores.get("bag", 0) < 0.54
        or scores.get("menu", 0) < 0.5
        or sum(scores[k] for k in ("home_anchor", "bag", "menu")) < 1.55
    ):
        return False
    import numpy as np

    def shape(box, threshold, pattern):
        rgb = np.asarray(screen.crop(box).convert("RGB"), dtype=np.int16)
        white = (rgb.min(2) > threshold) & (rgb.max(2) - rgb.min(2) < 44)
        cell = len(rgb) // 8
        coverage = white.reshape(8, cell, 8, cell).mean((1, 3)).ravel()
        reference = np.array([int(c) for c in pattern if c.isdigit()]) / 9
        return np.abs(coverage - reference).mean() < 0.06

    # World eye and sprint. A fight uses a different central attack glyph.
    return shape(
        (980, 500, 1060, 580),
        208,
        "10000001 42133115 03500440 55045046 46034065 02511420 42012015 10000000",
    ) and shape(
        (1116, 585, 1180, 649),
        175,
        "00013441 12336982 00148500 00495100 01540000 56632100 00013100 00000000",
    )


def icon_edges(image):
    import numpy as np

    gray = np.asarray(image.convert("L"), dtype="float32")
    edges = np.stack(np.gradient(gray)).clip(-42, 42).ravel()
    return edges / max(1, float(np.linalg.norm(edges)))


def resampled_edges(icon, height):
    """Compare outlines at the device's effective resolution, including scaling blur."""
    size = tuple(max(1, round(n * height / 720)) for n in icon.size)
    scaled = icon.resize(size, Image.Resampling.LANCZOS)
    return icon_edges(scaled.resize(icon.size, Image.Resampling.LANCZOS))


def verify_pc_reward_energy(view, read):
    """On PC the energy icon and circular plus often merge with the digits."""
    if (not view.pc or view.size != screens.BASE or view.dark or view.transition
            or view.guard or screens.energy(view)
            or not (screens.reward_prompt(view) or screens.pc_weekly_layout(view))):
        return
    _verify_pc_energy(view, read, left=1163)


def _verify_pc_energy(view, read, *, left):
    """The entrance and reward panels place the same balance at different offsets."""
    hints = [
        h for h in view.hits if not h.icon and 955 <= h.point[0] <= 1245
        and 25 <= h.point[1] <= 55 and "/" in h.text
    ]
    if len(hints) > 1:
        return
    # Read only the current frame. Never carry a balance over from the gate
    # or a previous frame, and never override a contradictory numeric hint.
    box = (left, 29, 61, 24)
    value = read(box, .96)
    if (not re.fullmatch(r"(?:0|[1-9]\d{0,2})/240", value)
            or int(value.split("/")[0]) > 240
            or read((left + 2, 30, 58, 22), .96) != value):
        return
    if hints:
        hint = hints[0]
        if not left - 3 <= hint.point[0] <= left + 57 or not re.fullmatch(
            re.escape(value) + r"[+＋(（]?", hint.text
        ):
            return
        view.hits[view.hits.index(hint)] = Hit(value, box, .96)
    else:
        view.hits.append(Hit(value, box, .96))


def verify_stage_energy(view, read):
    """Corroborate a weak entrance balance obscured by the adjacent plus icon."""
    if view.size != screens.BASE or screens.energy(view):
        return
    if view.pc:
        if (not view.dark and not view.transition
                and screens.entrance(view, screens.tier(view), screens.stage_name(view))):
            _verify_pc_energy(view, read, left=1090)
        return
    labels = [
        h
        for h in view.hits
        if not h.icon
        and 955 <= h.point[0] <= 1168
        and 28 <= h.point[1] <= 52
        and "/" in h.text
    ]
    if len(labels) != 1:
        return
    hint = labels[0]
    if (
        not 0.8 <= hint.score < 0.90
        or abs(hint.point[0] - 1055) > 16
        or abs(hint.point[1] - 40) > 8
        or not re.fullmatch(r"(?:0|[1-9]\d{0,2})/240[+＋]?", hint.text)
        or int(hint.text.split("/")[0]) > 240
        or not screens.entrance(view, screens.tier(view), screens.stage_name(view))
    ):
        return
    balance = hint.text.rstrip("+＋")
    if all(read(box) == balance for box in ((1006, 23, 94, 32), (1010, 24, 86, 30))):
        view.hits[view.hits.index(hint)] = Hit(balance, hint.box, 0.94)


def split_training_buttons(view, read):
    """At small sizes a price and its adjacent button may form one OCR box."""
    if (
        view.size != screens.BASE
        or view.scene != "training"
        or view.guard
        or screens.overlay(view)
    ):
        return
    for joined in list(view.hits):
        if joined.icon or joined.text != "30前往" or joined.score < 0.94:
            continue
        x, y = joined.point
        _, _, w, h = joined.box
        if not (125 <= w <= 165 and 18 <= h <= 42 and 350 < x < 1205 and 170 < y < 600):
            continue
        if any(
            other is not joined
            and not other.icon
            and abs(other.point[0] - x) < 86
            and abs(other.point[1] - y) < 18
            for other in view.hits
        ):
            continue
        cost = read((x - 49, y - 12, 36, 25))
        button = read((x + 16, y - 14, 55, 28))
        if cost and button and cost.text == "30" and button.text == "前往":
            view.hits.remove(joined)
            view.hits.extend((cost, button))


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


def fortnight_arrows(view, image):
    """The two weeks share the title. Only one arrow is visible at a time."""
    import numpy as np

    def visible(x):
        tile = np.asarray(image.crop((x-30, 375, x+30, 444)).convert("RGB"))
        return (tile.max(axis=2) < 115).sum() > 900 and (
            tile[24:46, 18:44].min(axis=2) > 213
        ).sum() > 12

    left, right = visible(631), visible(1220)
    if left == right or screens.overlay(view):
        return
    if right and (screens.at(view, "07", 1159, 442, 24, 14, .8)
                  or screens.at(view, "04", 743, 442, 24, 14, .8)):
        view.hits.append(Hit("下一页", (1206,394,30,30), 1, "fortnight_next"))
    if left and (screens.at(view, "08", 744, 253, 24, 14, .8)
                 or screens.at(view, "09", 881, 253, 24, 14, .8)):
        view.hits.append(Hit("上一页", (616,394,30,30), 1, "fortnight_prev"))


def opening_arrows(view, image):
    """Detect the horizontal scroll indicator on the 7-day opening sign-in strip."""
    if view.size != screens.BASE or image.size != screens.BASE or screens.overlay(view):
        return
    import numpy as np

    def visible(x, y):
        tile = np.asarray(image.crop((x - 24, y - 28, x + 24, y + 28)).convert("RGB"))
        bright = int((tile.min(axis=2) > 215).sum())
        return 65 <= bright <= 260

    left = visible(341, 500)
    right = visible(1219, 503)
    if left == right:
        return
    if right:
        view.hits.append(Hit("向右查看", (1204, 488, 30, 30), 1, "opening_next"))
    else:
        view.hits.append(Hit("向左查看", (326, 485, 30, 30), 1, "opening_prev"))


def estate_fields(view, read):
    """Re-read the title without the crest and corroborate misread wallet separators."""
    if not (
        screens.at(view, "计划阶段", 639, 115)
        and screens.at(view, "里程碑", 122, 213)
        and not screens.overlay(view, estate=True)
    ):
        return
    if not screens.at(view, "城市地产", 161, 43):
        box = (121, 31, 88, 28)
        if read(box) != "城市地产":
            return
        view.hits.append(Hit("城市地产", box))
    for x, dx, box in ((900, 25, (857, 30, 80, 24)), (1026, 26, (988, 30, 81, 24))):
        if screens.amount(view, x, 40, dx) is not None:
            continue
        old = screens.at(view, r"[1-9]\d{0,2}(?:[.，,]\d{3})+", x, 40, dx, 9, 0.87)
        # With six-digit balances the HUD shifts the wallet to the right.
        # Keep the last digit in the crop and the currency crest out of it.
        if old and x == 900 and old.point[0] >= 902:
            box = (870, 29, 80, 27)
        if old and (value := read(box)) == old.text.replace(".", ",").replace(
            "，", ","
        ):
            view.hits.append(Hit(value, box))


def _provider_candidates(preference: str | None = None) -> list[tuple[str, str]]:
    mode = (preference or os.getenv("MSA_VISION_EP", "auto")).strip().lower()
    if mode == "cpu":
        return [("cpu", "use_cpu")]
    if mode == "directml":
        return [("directml", "use_directml"), ("cpu", "use_cpu")]
    if os.name == "nt":
        return [
            ("auto", "use_auto_ep"),
            ("directml", "use_directml"),
            ("cpu", "use_cpu"),
        ]
    return [("auto", "use_auto_ep"), ("cpu", "use_cpu")]


def _load_resource(resource_factory, bundle: Path, preference: str | None = None):
    for name, method_name in _provider_candidates(preference):
        resource = resource_factory()
        setter = getattr(resource, method_name, None)
        if not callable(setter):
            continue
        try:
            if not setter():
                continue
            if resource.post_bundle(bundle).wait().succeeded:
                return resource, name
        except Exception:
            if name == "cpu":
                raise
    raise RuntimeError("OCR 模型加载失败，请检查 assets/resource。")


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
        from maa.controller import CustomController
        from maa.define import LoggingLevelEnum
        from maa.resource import Resource
        from maa.tasker import Tasker

        class ReadOnly(CustomController):
            def connect(self):
                return True

            def request_uuid(self):
                return "MSA-Image"

            def screencap(self):
                raise RuntimeError("请传入待识别画面")

        Tasker.set_stdout_level(LoggingLevelEnum.Off)
        Tasker.set_log_dir("")
        Tasker.set_save_on_error(False)
        resource, selected = _load_resource(Resource, ASSETS / "resource", provider)
        controller = ReadOnly()
        tasker = Tasker()
        if not controller.post_connection().wait().succeeded or not tasker.bind(
            resource, controller
        ):
            raise RuntimeError("MaaFramework 图像控制器初始化失败。")
        return tasker, resource, selected

    def __init__(self, *, provider: str | None = None, pc=False):
        self.pc = pc
        self._read_depth = 0
        self.tasker, self.resource, self.provider = self._engine(provider)
        self._line_engine = None
        self._batch = None
        self._patterns = {}
        self.fallback = ""
        mode = (provider or os.getenv("MSA_VISION_EP", "auto")).strip().lower()
        if mode == "fast":
            try:
                from .batch_ocr import BatchOCR

                self._batch = BatchOCR(ASSETS / "resource" / "model" / "ocr")
            except Exception as exc:  # noqa: BLE001 - filtered by _disable_batch
                self._disable_batch(exc)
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
        if int(data[:, :, 1].max()) < 21 and screen.convert("L").getextrema()[1] < 12:
            return View(image.size, [], True)
        if transition_card(screen):
            return View(image.size, [], transition=True)
        scale = image.height / screen.height

        def raw(box):
            return tuple(round(n * scale) for n in box)

        texts = self.recognize(JRecognitionType.OCR, JOCR(threshold=0.5), data)
        hits = [Hit(re.sub(r"\s+", "", t.text), raw(t.box), t.score) for t in texts]
        view = View(image.size, hits, pc=getattr(self, "pc", False))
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
            roi = (489, 493, 302, 32)
            prompt = self.recognize(
                JRecognitionType.OCR, JOCR(roi=roi, only_rec=True, threshold=0.89), data
            )
            if (len(prompt) == 1 and not view.find("start") and not screens.overlay(view)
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
            if result.single("menu") and not result.guard:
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
            if result.event_name == "fortnight" and not result.guard:
                fortnight_arrows(result, screen)
            elif result.event_name == "opening" and not result.guard:
                opening_arrows(result, screen)
            if result.scene == "guide":
                from .roam import mark_chests
                mark_chests(result, screen)
            if result.pc:
                pc_ui.estate_fields(result, read_field)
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
                if title and price in ("30", "60") and title.text.endswith(price):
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
            if result.size == screens.BASE:
                verify_stage_energy(result, read_field)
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
