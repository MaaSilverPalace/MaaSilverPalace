"""An explicit, bounded trial of short presses inside the detective's basic attack lesson."""

from __future__ import annotations

from dataclasses import dataclass

from . import screens
from .capabilities import PC_LESSON_HINT
from .combat_modes import SAVED_MODES, saved_mode
from .states import State, identify
from .ui_stability import near, stable_pair
from .vision import Hit, View, as_bgr

# This is the verified landscape layout. A different character, exercise or
# resolution requires a new calibration and test. No city coordinate fallback.
LANDMARKS = {
    "battle_exit": (91, 50),
    "practice_title": (188, 260),
    "battle_attack": (1020, 540),
}


@dataclass(frozen=True)
class Practice:
    presses: int = 8
    hold_ms: int = 65
    interval_ms: int = 500
    mode: str = "lesson"
    # A 180-second arena can pause its own clock during skill cut-ins.
    # Explicit per-run limits still win, including older 120-second saves.
    seconds: int = 300
    reward: str = "single"
    reserve: int = 0
    burst_ms: int = 650
    rounds: int = 1
    tier: int = 0
    cap: int = 0
    refill: bool = False
    refill_limit: int = 1

    def __post_init__(self):
        object.__setattr__(self, "mode", saved_mode(self.mode))

    @property
    def refill_allowance(self):
        # -1 means the stock read on the first offer. OCR accepts at most four digits.
        if not self.refill:
            return 0
        return 9999 if self.refill_limit == -1 else self.refill_limit

    @property
    def fight_intent(self):
        suffix = ""
        if self.refill:
            label = {-1: "all", 1: "once"}.get(
                self.refill_limit, str(self.refill_limit)
            )
            suffix = "_refill_" + label
        return "fight_" + self.reward + suffix

    @classmethod
    def parse(cls, data):
        choices = {
            "presses": (1, 3, 5, 8),
            "hold_ms": (50, 65, 80, 100),
            "interval_ms": (300, 400, 500, 600),
        }
        if (
            not isinstance(data, dict)
            or not choices.keys()
            <= data.keys()
            <= (
                choices.keys()
                | {
                    "mode",
                    "seconds",
                    "reward",
                    "reserve",
                    "burst_ms",
                    "rounds",
                    "tier",
                    "cap",
                    "refill",
                    "refill_limit",
                }
            )
            or any(
                type(data[k]) is not int or data[k] not in choices[k] for k in choices
            )
            or saved_mode(data.get("mode", "lesson")) not in ("lesson", *SAVED_MODES)
            or data.get("reward", "single") not in ("single", "double", "auto")
            or type(data.get("tier", 0)) is not int
            or data.get("tier", 0) not in range(7)
            or type(data.get("cap", 0)) is not int
            or data.get("cap", 0) not in range(0, 241, 10)
            or type(data.get("refill", False)) is not bool
            or type(data.get("refill_limit", 1)) is not int
            or not (
                data.get("refill_limit", 1) == -1
                or 1 <= data.get("refill_limit", 1) <= 99
            )
            or (not data.get("refill") and data.get("refill_limit", 1) != 1)
            or type(data.get("reserve", 0)) is not int
            or data.get("reserve", 0) not in range(0, 241, 10)
            or type(data.get("rounds", 1)) is not int
            or type(data.get("burst_ms", 650)) is not int
            or data.get("burst_ms", 650) not in (400, 650, 900, 1200)
            or type(data.get("seconds", cls.seconds)) is not int
            or data.get("seconds", cls.seconds) not in (60, 90, 120, 150, 300, 600)
        ):
            raise ValueError("请核对战斗模式、次数、时长和间隔")
        settings = cls(**data)
        if not 1 <= settings.rounds <= 8 + 2 * settings.refill_allowance:
            raise ValueError("战斗次数超出可用精力和稳定剂上限")
        return settings


def local_view(vision, image, keys=None):
    from maa.pipeline import JRecognitionType, JTemplateMatch

    hits = []
    if image.size == (1280, 720):
        for key in keys or LANDMARKS:
            box = vision.templates.get(key)
            if not box or len(box) != 6 or tuple(box[4:]) != image.size:
                break
            x, y, right, bottom = box[:4]
            left, top = x - 7, y - 7
            crop = image.crop((left, top, right + 7, bottom + 7))
            # Correlation alone still accepts a darkened background behind a dialog.
            if crop.convert("L").getextrema()[1] < 185:
                break
            matches = vision.recognize(
                JRecognitionType.TemplateMatch,
                JTemplateMatch(template=[key + ".png"], threshold=[0.90]),
                as_bgr(crop),
            )
            if len(matches) != 1:
                break
            match = matches[0]
            dx, dy, w, h = match.box
            hits.append(Hit.template(key, (left + dx, top + dy, w, h), match.score))
    return View(image.size, hits)


def target(view):
    if (view.size != screens.BASE or view.dark or view.transition or view.scene != "practice"
            or screens.overlay(view) or screens.unexpected_charge(view)):
        return None
    if view.pc:
        # PCDevice.short_press uses the locked mouse attack, never a UI click.
        return (640, 360)
    for key, (x, y) in LANDMARKS.items():
        hit = view.single(key)
        if not hit or hit.score < .90 or not near(hit.point, (x, y), 5):
            return None
    return view.single("battle_attack").point


def lesson_hint(pc):
    return PC_LESSON_HINT if pc else "请先进入侦探定制训练的普攻短按教学，核对三个图标模板"


def ready(view, state, pc):
    if (view.pc != pc or state.key != "practice" or not target(view)
            or _different_instruction(view)):
        return False
    # PC classification already requires both titles, controls and aligned captions.
    return pc or (
        any(
            "角色教学" in h.text
            and "侦探" in h.text
            and h.score >= 0.80
            and h.point[0] < 300
            and 190 < h.point[1] < 247
            for h in view.hits
        )
        and any(
            h.text == "短按"
            and h.score >= 0.8
            and 310 <= h.point[0] <= 1120
            and 18 <= h.point[1] <= 83
            for h in view.hits
        )
    )


def _different_instruction(view):
    return any(
        "长按" in h.text or "蓄力" in h.text
        or ("角色教学" in h.text and "侦探" not in h.text)
        for h in view.hits if not h.icon
    )


def lesson_gap(view, pc):
    """An incomplete first instruction can be observed, never acted on."""
    if (view.pc != pc or view.size != screens.BASE or screens.overlay(view)
            or screens.unexpected_charge(view) or _different_instruction(view)):
        return False
    if not view.hits or view.dark or view.transition:
        return True
    return view.scene in ("practice", "unknown", "battle_hud") and any(
        "角色教学" in h.text and "侦探" in h.text and h.score >= .80
        for h in view.hits if not h.icon
    )


def send_presses(runner, settings, invalidate=None, *, first=None):
    from .flow import Manual

    pc = getattr(runner.device, "is_pc", False) is True
    runner.report(State("practice_active", "侦探教学 · 普攻短按"))
    last_start = None
    sent = 0
    budget = runner.clock() + 12

    def opening(index):
        if index > 1:
            runner.wait(.15)
        before = runner.clock()
        frame = first
        if index or frame is None:
            if invalidate:
                invalidate()
            frame = runner.vision.read(runner.device.screenshot())
        if not ready(frame, identify(frame), pc):
            if lesson_gap(frame, pc):
                return None
            raise Manual(lesson_hint(pc))
        return target(frame), before

    # The initial full-page check and the first press share a pair. Once the
    # combo starts, retain the short-press cadence and stop on any HUD change.
    pair = stable_pair(runner.wait, opening, lambda a, b: near(a[0], b[0], 5), interval=0)
    if not pair:
        raise Manual(lesson_hint(pc))
    point, before = pair[1]
    for _ in range(settings.presses):
        if last_start is not None:
            # No catch-up presses when the renderer or transport was slow.
            runner.wait(
                max(0, last_start + settings.interval_ms / 1000 - runner.clock())
            )
            before = runner.clock()
            if invalidate:
                invalidate()
            image = runner.device.screenshot()
            frame = runner.vision.read(image) if pc else local_view(runner.vision, image)
            point = target(frame)
            if not point or frame.pc != pc or (pc and identify(frame).key != "practice"):
                break
        if runner.clock() - before > 0.8 or runner.clock() > budget:
            raise Manual(f"练习画面变化或截图超时，已停止 · 短按 {sent} 次")
        runner.wait(0)
        last_start = before
        runner.device.short_press(*point, settings.hold_ms)
        sent += 1
        runner.log(f"普攻短按 {sent}/{settings.presses} · {settings.hold_ms} 毫秒")
    # On PC, damage numbers and the next title still overlap at 1.4 seconds.
    # Wait without further input, then read the new instruction once.
    runner.wait(2.8 if pc else 1.4)
    if invalidate:
        invalidate()
    return sent


def run_practice(runner, settings):
    from .flow import Manual

    pc = getattr(runner.device, "is_pc", False) is True
    initial = runner.vision.read(runner.device.screenshot())
    state = identify(initial)
    runner.report(state)
    if not ready(initial, state, pc) and not lesson_gap(initial, pc):
        return "manual", lesson_hint(pc)
    try:
        sent = send_presses(runner, settings, first=initial)
    except Manual as error:
        return "manual", str(error)
    final = identify(runner.vision.read(runner.device.screenshot()))
    runner.report(final)
    if sent and final.key == "practice_hold":
        return "done", f"普攻教学已通过 · 短按 {sent} 次，已停在蓄力教学"
    if sent < settings.presses or final.key != "practice":
        return "manual", f"练习画面已变化，已停止 · 短按 {sent} 次"
    return "done", f"已发送 {sent} 次短按 · 仍在普攻教学"
