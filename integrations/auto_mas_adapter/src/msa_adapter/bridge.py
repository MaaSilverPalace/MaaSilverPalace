"""定位 MSA 可执行入口并格式化桥接事件。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TASK_LABELS = {
    "mail": "邮件奖励",
    "sign": "活动签到",
    "estate": "地产收益",
    "battle": "自动战斗",
    "roam": "城中漫游",
    "warrant": "侦探行令",
    "gift": "赠礼",
    "coffee": "咖啡工坊",
}


class ConfigurationError(ValueError):
    """配置在启动 MSA 前就能确定的错误。"""


@dataclass(frozen=True)
class PreparedRun:
    request: dict[str, Any]
    root: Path
    data_dir: Path
    command: tuple[str, ...]


@dataclass(frozen=True)
class EventText:
    lines: tuple[str, ...] = ()
    error: str = ""
    end_status: str | None = None


def resolve_command(root: Path) -> tuple[str, ...]:
    engine = root / "engine" / "MaaSilverPalace.Engine.exe"
    if engine.is_file():
        return (str(engine), "--automas-bridge")
    python = root / ".venv" / "Scripts" / "python.exe"
    module = root / "msa" / "automas.py"
    if python.is_file() and module.is_file():
        return (
            str(python),
            "-X",
            "utf8",
            "-u",
            "-m",
            "msa",
            "--automas-bridge",
        )
    raise ConfigurationError(
        "MSA 根目录下未找到 engine/MaaSilverPalace.Engine.exe，"
        "也未找到源码运行环境（.venv 与 msa/automas.py）。"
    )


def _user_component(user_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", user_id).strip("._")
    return cleaned or "user"


def resolve_data_dir(script_config: Any, user_id: str) -> Path:
    base = Path(script_config.Install.root).expanduser().resolve() / "user"
    if user_id == "default":
        return base
    return base / _user_component(user_id)


def prepare_run(script_config: Any, user_id: str) -> PreparedRun:
    root_text = script_config.Install.root.strip()
    if not root_text:
        raise ConfigurationError("请先在托管配置中填写 MSA 根目录")
    root = Path(root_text).expanduser().resolve()
    if not root.is_dir():
        raise ConfigurationError(f"MSA 根目录不存在：{root}")
    command = resolve_command(root)
    data_dir = resolve_data_dir(script_config, user_id)
    return PreparedRun(
        request={"useMsaConfig": True},
        root=root,
        data_dir=data_dir,
        command=command,
    )


def format_event(event: dict[str, Any]) -> EventText:
    kind = event.get("event")
    message = str(event.get("message") or "").strip()
    if kind == "log":
        return EventText(lines=(message,) if message else ())
    if kind == "task":
        task = str(event.get("task") or "")
        label = TASK_LABELS.get(task, task or "任务")
        status = str(event.get("status") or "").strip()
        suffix = f"：{status}" if status else ""
        detail = f" · {message}" if message else ""
        return EventText(lines=(f"任务 {label}{suffix}{detail}",))
    if kind == "state":
        return EventText(lines=(f"状态 · {message}",) if message else ())
    if kind == "notice":
        return EventText(lines=(f"提示 · {message}",) if message else ())
    if kind == "error":
        return EventText(lines=(f"错误 · {message}",) if message else (), error=message)
    if kind == "end":
        return EventText(end_status=str(event.get("status") or ""))
    return EventText()
