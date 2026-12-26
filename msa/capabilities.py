"""Plan against the selected controller before starting the game or touching its ledger."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageStat

ASSETS = Path(__file__).resolve().parents[1] / "assets"
_DEFAULT_BUILTIN = object()

PC_BATTLE_HINT = "普通历练缺少有效的 PC 奖励标记，请在识别调试中校准「历练 · 奖励标记」"
PC_LESSON_HINT = "请在侦探定制训练中打开普攻短按教学，再单独运行 PC 普攻测试"


def pc_template(path: Path):
    """A partial calibration or a stale crop must not disable unrelated pages."""
    try:
        rect = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
        if (
            not isinstance(rect, list)
            or len(rect) != 6
            or not all(type(v) is int for v in rect)
        ):
            return None
        x, y, right, bottom, width, height = rect
        if (
            (width, height) != (1280, 720)
            or not 0 <= x < right <= width
            or not 0 <= y < bottom <= height
            or min(right - x, bottom - y) < 10
            or (right - x) * (bottom - y) > width * height // 6
        ):
            return None
        with Image.open(path) as icon:
            if (
                icon.format != "PNG"
                or icon.size != (right - x, bottom - y)
                or ImageStat.Stat(icon.convert("L")).stddev[0] < 12
            ):
                return None
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None
    return rect


def resolve_template(
    key: str,
    *,
    pc: bool = False,
    user_root: Path | str | None = None,
    builtin_root: object = _DEFAULT_BUILTIN,
) -> tuple[Path, list[int], str] | None:
    """Prefer a valid user calibration in user/templates*; fall back to assets/templates*."""
    folder = "templates-pc" if pc else "templates"
    resolved_builtin = ASSETS if builtin_root is _DEFAULT_BUILTIN else builtin_root
    candidates: list[tuple[str, Path]] = []
    if user_root is not None:
        candidates.append(("user", Path(user_root) / folder / f"{key}.png"))
    if resolved_builtin is not None:
        candidates.append(("builtin", Path(resolved_builtin) / folder / f"{key}.png"))
    for source, path in candidates:
        if path.is_file() and path.with_suffix(".json").is_file():
            rect = pc_template(path)
            if rect is not None:
                return path, rect, source
    return None


def pc_battle_ready(root, *, builtin: object = _DEFAULT_BUILTIN):
    return (
        resolve_template(
            "battle_prize", pc=True, user_root=root, builtin_root=builtin
        )
        is not None
    )


def pc_status(root, *, builtin: object = _DEFAULT_BUILTIN):
    resolved = resolve_template(
        "battle_prize", pc=True, user_root=root, builtin_root=builtin
    )
    ready = resolved is not None
    if resolved is not None and resolved[2] == "builtin":
        message = "PC 自动战斗奖励标记已就绪（内置模板）"
    elif ready:
        message = "PC 自动战斗奖励标记已校准"
    else:
        message = PC_BATTLE_HINT
    return {
        "battleReady": ready,
        "message": message,
    }


def pc_request(data, options, emit, *, ready):
    """Keep the saved plan intact. A skipped battle cannot trigger launch or shutdown."""
    from .flow import plan
    from .pc_weekly import ORB_STAGES

    if data["op"] == "practice" and data.get("intent", "lesson") == "lesson":
        lesson = data.get("practice")
        if (data.get("intent") == "lesson" and isinstance(lesson, dict)
                and lesson.get("mode") == "lesson" and lesson.get("rounds", 1) == 1
                and lesson.get("refill", False) is False):
            return data
        emit("task", task="practice", status="skip", message=PC_LESSON_HINT)
        return None
    if data["op"] != "run":
        return data
    queue = plan(data.get("tasks"), options)
    if "battle" not in queue or ready:
        return data
    targets = data.get("farmTargets")
    if (data.get("allowWeekly") is True and isinstance(targets, list) and targets
            and all(isinstance(t, str) and t in ORB_STAGES for t in targets)):
        return data
    emit("task", task="battle", status="skip", message=PC_BATTLE_HINT)
    emit("notice", message=PC_BATTLE_HINT)
    if data.get("closeAfterRun") is True:
        emit(
            "task", task="exit", status="skip", message="存在未执行的任务，保留游戏窗口"
        )
    remaining = [key for key in queue if key != "battle"]
    if remaining == ["enter"] and data.get("reportSchedule") is not True:
        emit(
            "task",
            task="enter",
            status="skip",
            message="没有可继续执行的任务，未启动游戏",
        )
        return None
    return dict(
        data,
        tasks=remaining,
        closeAfterRun=False,
        battle=None,
        singleStage=None,
        farmTargets=None,
        allowWeekly=False,
        farmRevision=None,
        intent=None,
    )
