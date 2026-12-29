"""Opt-in PC queue display changes. The game must be stopped for any write."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from tools import pc_resolution as config


def _preset(width, height, mode):
    return {
        "ResolutionSizeX": width,
        "ResolutionSizeY": height,
        "LastUserConfirmedResolutionSizeX": width,
        "LastUserConfirmedResolutionSizeY": height,
        "FullscreenMode": mode,
        "LastConfirmedFullscreenMode": mode,
    }


START = {
    "1080-window": config.WINDOWED_1080P,
    "1080-full": _preset(1920, 1080, 0),
    "wide-full": _preset(3440, 1440, 0),
}
EXIT = {
    **START,
    "720-window": _preset(1280, 720, 2),
    "900-window": _preset(1600, 900, 2),
    "1440-window": _preset(2560, 1440, 2),
    "1440-full": _preset(2560, 1440, 0),
    "2160-full": _preset(3840, 2160, 0),
}


def _valid(values):
    return (isinstance(values, dict) and values.keys() == config.WINDOWED_1080P.keys()
            and all(type(value) is int and (0 <= value <= 2 if "Mode" in key else 0 <= value <= 65535)
                    for key, value in values.items()))


def _load(path):
    if not path.exists():
        return None
    saved = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(saved, dict) or not _valid(saved.get("original"))
            or saved.get("applied") not in START.values()):
        raise ValueError("分辨率恢复记录异常，未修改游戏配置")
    return saved


def _save(path, original, applied):
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = None
    try:
        with NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as temp:
            pending = Path(temp.name)
            json.dump({"original": original, "applied": applied}, temp)
        pending.replace(path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def _label(values):
    mode = {0: "全屏", 1: "无边框", 2: "窗口"}[values["FullscreenMode"]]
    return f'{values["ResolutionSizeX"]} × {values["ResolutionSizeY"]} {mode}'


def _display_unchanged(path, before):
    try:
        return config.display_settings(path.read_bytes())[0] == before
    except (OSError, ValueError):
        return False


def _matches_preset(current, applied):
    # The client can reopen exclusive fullscreen as borderless on exit.
    # Both dimensions and the last confirmed mode must still match our preset.
    return current == applied or (
        applied["FullscreenMode"] == 0 and current == dict(applied, FullscreenMode=1)
    )


@dataclass(frozen=True)
class DisplayPlan:
    start: str = "keep"
    exit: str = "keep"

    @classmethod
    def parse(cls, value):
        if (not isinstance(value, dict) or set(value) != {"start", "exit"}
                or value["start"] not in ("keep", *START)
                or value["exit"] not in ("keep", "restore", *EXIT)):
            raise ValueError("请重新选择 PC 启动和关闭时的分辨率")
        return cls(**value)

    def apply(self, path, folder, *, closing):
        choice = self.exit if closing else self.start
        if choice == "keep":
            return ""
        config.check_stopped()
        raw = path.read_bytes()
        current, _ = config.display_settings(raw)
        if not _valid(current):
            raise ValueError("游戏显示配置异常，未修改")
        record = folder / "restore.json"
        saved = _load(record)
        if choice == "restore":
            if saved is None:
                return "无待恢复的启动设置，保持当前分辨率"
            target = saved["original"]
            if current != target and not _matches_preset(current, saved["applied"]):
                raise ValueError("游戏显示设置已另行修改，已保留当前值和恢复记录")
        else:
            target = (EXIT if closing else START)[choice]
        changing = not closing and target != current
        if changing:
            # Write the recovery record first. A relaunch or another queue must
            # not replace the original resolution with our temporary preset.
            original = saved["original"] if saved and _matches_preset(current, saved["applied"]) else current
            _save(record, original, target)
        try:
            result, _ = config.update(path, target, backups=folder / "backups", expected=raw)
        except (OSError, ValueError, subprocess.SubprocessError):
            # A background save may touch unrelated INI fields. Roll back only
            # the recovery marker when all six display values are unchanged.
            if changing and _display_unchanged(path, current):
                if saved:
                    _save(record, saved["original"], saved["applied"])
                else:
                    record.unlink(missing_ok=True)
            raise
        if result != target:
            raise ValueError("无法核实写入后的游戏分辨率，已保留备份")
        if not closing:
            return f"已写入 PC 启动预设 · {_label(result)}，实际显示以游戏窗口为准"
        record.unlink(missing_ok=True)
        action = "已恢复" if choice == "restore" else "已设置"
        return f"{action} PC 游戏分辨率 · {_label(result)}"
