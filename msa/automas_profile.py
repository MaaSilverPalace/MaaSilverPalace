"""Read the desktop app's saved MSA configuration for the AUTO-MAS plugin."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .farm_plan import PlanError, load_plan

DEFAULT_TASK_ORDER = (
    "enter",
    "mail",
    "sign",
    "estate",
    "battle",
    "roam",
    "warrant",
    "gift",
    "coffee",
)
SUPPORTED_TASKS = {
    "mail",
    "sign",
    "estate",
    "battle",
    "roam",
    "warrant",
    "gift",
    "coffee",
}
WEEKLY_CATEGORY = "重案回顾"


class ProfileError(ValueError):
    """Saved MSA config does not describe a runnable queue."""


def _load(data_dir: Path, name: str) -> dict[str, Any]:
    path = data_dir / name
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ProfileError(f"MSA 配置文件无法解析：{name}") from exc
    if not isinstance(data, dict):
        raise ProfileError(f"MSA 配置文件格式异常：{name}")
    return data


def _pc_serial() -> str:
    from msa.pc import identity, install

    root, _ = install()
    return identity(root)


def _tasks_from_settings(settings: dict[str, Any]) -> tuple[list[str], bool]:
    selected = settings.get("Selected")
    if not isinstance(selected, list):
        raise ProfileError("MSA 配置没有保存任务队列，请先在 MSA 助手勾选任务")
    chosen = {item for item in selected if isinstance(item, str)}
    order = settings.get("TaskOrder")
    if not isinstance(order, list):
        order = list(DEFAULT_TASK_ORDER)
    tasks: list[str] = []
    for item in order:
        if (
            isinstance(item, str)
            and item in chosen
            and item in SUPPORTED_TASKS
            and item not in tasks
        ):
            tasks.append(item)
    for item in DEFAULT_TASK_ORDER:
        if item in chosen and item in SUPPORTED_TASKS and item not in tasks:
            tasks.append(item)
    report_schedule = "resources" in chosen
    if not tasks and not report_schedule:
        raise ProfileError("MSA 任务队列尚未勾选可执行的日常任务")
    return tasks or ["enter"], report_schedule


def _practice(settings: dict[str, Any], tasks: list[str]) -> dict[str, Any] | None:
    value = settings.get("Practice")
    if "battle" not in tasks:
        return None
    if not isinstance(value, dict):
        raise ProfileError("MSA 配置缺少自动战斗设置，请先在 MSA 体力计划中保存")
    practice = dict(value)
    if settings.get("Version", 0) == 0 and practice.get("reward") == "double":
        practice["reward"] = "auto"
    return practice


def _activities(
    data_dir: Path, serial: str, tasks: list[str]
) -> dict[str, dict[str, Any]]:
    activities: dict[str, dict[str, Any]] = {}
    if "gift" in tasks:
        recipients = _load(data_dir, "gift-recipient.json")
        recipient = recipients.get(serial, "灰姑娘")
        # The desktop saves an explicit empty string for “当前角色”.
        if not isinstance(recipient, str) or (recipient and not recipient.strip()):
            recipient = "灰姑娘"
        reserves = _load(data_dir, "activity-settings.json")
        count = reserves.get(serial + "|gift_count", 3)
        if type(count) is not int or not 1 <= count <= 3:
            count = 3
        rarities = _load(data_dir, "gift-rarity.json")
        rarity = rarities.get(serial, "purple")
        if rarity not in ("purple", "gold", "favorite"):
            rarity = "purple"
        activities["gift"] = {
            "reserve": 0,
            "recipient": recipient,
            "count": count,
            "rarity": rarity,
            "fillDaily": True,
        }
    if "coffee" in tasks:
        reserves = _load(data_dir, "activity-settings.json")
        reserve = reserves.get(serial + "|coffee", 0)
        if not isinstance(reserve, int) or isinstance(reserve, bool):
            reserve = 0
        activities["coffee"] = {
            "reserve": reserve,
            "stage": "peak",
            "allowFirst": False,
            "claimReward": True,
            "autoPeak": True,
        }
    return activities


def build_profile_request(
    data_dir: str | Path,
    *,
    pc_serial: Callable[[], str] | None = None,
) -> dict[str, Any]:
    """Translate MSA's saved desktop settings into one bridge run request."""
    root = Path(data_dir).expanduser().resolve()
    settings = _load(root, "settings.json")
    if not settings:
        raise ProfileError(
            f"未找到 MSA 配置 {root / 'settings.json'}，请先打开 MSA 助手保存任务队列"
        )
    startup = _load(root, "startup.json")
    platform_index = startup.get("Platform", 0)
    if not isinstance(platform_index, int) or platform_index not in (0, 1, 2):
        platform_index = 0
    platform = "pc" if platform_index == 1 else "android"
    serial = str(startup.get("LastSerial") or "").strip()
    tasks, report_schedule = _tasks_from_settings(settings)
    if platform == "pc":
        # LastSerial belongs to Android. Activity settings still use the PC key.
        serial = (pc_serial or _pc_serial)()
    elif not serial:
        raise ProfileError(
            "MSA 配置尚未记录安卓设备 serial，请先在 MSA 助手连接一次模拟器"
        )

    options = settings.get("Options")
    if not isinstance(options, dict):
        options = {}
    else:
        options = {key: value for key, value in options.items() if value is not None}
    timing = settings.get("Timing")
    if not isinstance(timing, dict):
        timing = None
    battle = _practice(settings, tasks)
    auto_launch = bool(settings.get("AutoLaunch", True))
    timeout_index = settings.get("TimeoutIndex", 2)
    if (
        not isinstance(timeout_index, int)
        or isinstance(timeout_index, bool)
        or not 0 <= timeout_index <= 3
    ):
        timeout_index = 2

    request: dict[str, Any] = {
        "platform": platform,
        "tasks": tasks,
        "options": options or None,
        "activities": _activities(root, serial, tasks),
        "timing": timing,
        "battle": battle,
        "autoLaunch": auto_launch,
        "reportSchedule": report_schedule,
        "closeAfterRun": bool(settings.get("CloseAfterRun", False)),
        "restartAfterUpdate": auto_launch
        and bool(settings.get("RestartAfterUpdate", True)),
        "fastCapture": bool(settings.get("FastCapture", True)),
        "allowWeekly": False,
        "timeout": (timeout_index + 1) * 30,
        "farmTargets": None,
    }
    if platform == "android":
        request["serial"] = serial

    if battle is not None:
        request["acceptSavedPlan"] = True
        try:
            plan = load_plan(root)
        except PlanError as exc:
            raise ProfileError(str(exc)) from exc
        if plan is not None:
            request["farmRevision"] = plan["Revision"]
            goals = plan.get("Goals")
            has_weekly = isinstance(goals, list) and any(
                isinstance(goal, dict) and goal.get("Category") == WEEKLY_CATEGORY
                for goal in goals
            )
            request["allowWeekly"] = (
                plan.get("Enabled") is True and plan.get("AllowWeekly") is True and has_weekly
            )
    return request
