"""Headless bridge for the AUTO-MAS plugin.

The desktop UI builds one engine request per run.  AUTO-MAS needs a stable
process boundary instead: one JSON request file in, the existing engine event
stream out.  The bridge never takes screenshots, sends input or keeps a second
device session.  All game work stays in the normal ``msa`` worker.

Invoke the frozen engine with ``--automas-bridge`` or, in a source checkout::

    python -m msa.automas --request request.json
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from msa.automas_profile import ProfileError, build_profile_request

TASKS = (
    "enter",
    "mail",
    "sign",
    "warrant",
    "estate",
    "battle",
    "gift",
    "coffee",
    "roam",
)
_FIELDS = {
    "platform",
    "serial",
    "tasks",
    "options",
    "timing",
    "battle",
    "activities",
    "singleStage",
    "farmRevision",
    "farmTargets",
    "allowWeekly",
    "reportSchedule",
    "closeAfterRun",
    "autoLaunch",
    "restartAfterUpdate",
    "timeout",
    "intent",
    "fastCapture",
    "acceptSavedPlan",
}

EXIT_DONE = 0
EXIT_FAILED = 2
EXIT_CODES = {
    "done": EXIT_DONE,
    "failed": EXIT_FAILED,
    "partial": 3,
    "skip": 4,
    "stopped": 5,
}


class BridgeError(ValueError):
    """A request that cannot be sent to the engine as written."""


def _root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent.parent
    return Path(__file__).resolve().parent.parent


def _engine_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, "-X", "utf8", "-u", "-m", "msa"]


def _pc_serial() -> str:
    from msa.pc import identity, install

    root, _ = install()
    return identity(root)


def _bool(raw: dict, key: str, default: bool) -> bool:
    value = raw.get(key, default)
    if not isinstance(value, bool):
        raise BridgeError(f"{key} 必须是布尔值")
    return value


def normalize_request(raw: object) -> dict:
    """Turn the public headless request into one private engine run request."""
    if not isinstance(raw, dict):
        raise BridgeError("请求必须是 JSON 对象")
    unknown = set(raw) - _FIELDS
    if unknown:
        raise BridgeError("未知字段：" + "、".join(sorted(unknown)))

    platform = raw.get("platform")
    serial = raw.get("serial")
    if platform is None:
        if not isinstance(serial, str) or not serial.strip():
            raise BridgeError("缺少 platform 或 serial")
        platform = "pc" if serial.startswith("pc-cn-") else "android"
    if platform not in ("android", "pc"):
        raise BridgeError("platform 只能是 android 或 pc")
    if platform == "pc":
        if serial is None or serial == "":
            try:
                serial = _pc_serial()
            except (OSError, RuntimeError) as exc:
                raise BridgeError(f"无法确认本机 PC 国服安装：{exc}") from exc
        elif not isinstance(serial, str) or not serial.startswith("pc-cn-"):
            raise BridgeError("PC 请求的 serial 无效")
    else:
        if not isinstance(serial, str) or not serial.strip():
            raise BridgeError("安卓请求需要模拟器 ADB serial")
        serial = serial.strip()
        if serial.startswith("pc-cn-"):
            raise BridgeError("安卓请求不能使用 PC serial")

    tasks = raw.get("tasks")
    if (
        not isinstance(tasks, list)
        or not tasks
        or any(not isinstance(task, str) or task not in TASKS for task in tasks)
    ):
        raise BridgeError("tasks 必须是非空的 MSA 任务列表")

    options = raw.get("options")
    timing = raw.get("timing")
    battle = raw.get("battle")
    if options is not None and not isinstance(options, dict):
        raise BridgeError("options 必须是 JSON 对象")
    if timing is not None and not isinstance(timing, dict):
        raise BridgeError("timing 必须是 JSON 对象")
    if battle is not None and not isinstance(battle, dict):
        raise BridgeError("battle 必须是 JSON 对象")

    from msa.flow import TaskOptions, Timing
    from msa.practice import Practice

    try:
        TaskOptions.parse(options)
        Timing.parse(timing)
        parsed_battle = Practice.parse(battle) if battle is not None else None
    except (TypeError, ValueError) as exc:
        raise BridgeError(str(exc)) from exc
    if "battle" in tasks and parsed_battle is None:
        raise BridgeError("任务包含 battle 时必须提供 battle 设置")

    activities = raw.get("activities", {})
    if not isinstance(activities, dict):
        raise BridgeError("activities 必须是 JSON 对象")
    single_stage = raw.get("singleStage")
    if single_stage is not None and not isinstance(single_stage, str):
        raise BridgeError("singleStage 必须是字符串或 null")
    farm_revision = raw.get("farmRevision")
    if farm_revision is not None and (
        isinstance(farm_revision, bool) or not isinstance(farm_revision, (int, str))
    ):
        raise BridgeError("farmRevision 必须是字符串、整数或 null")
    farm_targets = raw.get("farmTargets")
    if farm_targets is not None and (
        not isinstance(farm_targets, list)
        or any(not isinstance(target, str) for target in farm_targets)
    ):
        raise BridgeError("farmTargets 必须是字符串列表或 null")
    timeout = raw.get("timeout", 90)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or timeout <= 0:
        raise BridgeError("timeout 必须是正整数")

    intent = raw.get("intent")
    if intent is not None and not isinstance(intent, str):
        raise BridgeError("intent 必须是字符串或 null")
    if intent is None:
        if "battle" in tasks and single_stage is not None:
            intent = "stage_single"
        elif "battle" in tasks and parsed_battle is not None:
            intent = parsed_battle.fight_intent
        else:
            intent = "lesson"

    return {
        "op": "run",
        "serial": serial,
        "pc": platform == "pc",
        "reportSchedule": _bool(raw, "reportSchedule", False),
        "activities": activities,
        "tasks": list(tasks),
        "closeAfterRun": _bool(raw, "closeAfterRun", False),
        "singleStage": single_stage,
        "farmRevision": farm_revision,
        "farmTargets": farm_targets,
        "allowWeekly": _bool(raw, "allowWeekly", False),
        "autoLaunch": _bool(raw, "autoLaunch", True),
        "restartAfterUpdate": _bool(raw, "restartAfterUpdate", True),
        "timeout": timeout,
        "timing": timing,
        "options": options,
        "battle": battle,
        "intent": intent,
        "fastCapture": _bool(raw, "fastCapture", True),
        "acceptSavedPlan": _bool(raw, "acceptSavedPlan", False),
    }


def _error(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _event(line: bytes) -> dict | None:
    text = line.decode("utf-8", errors="replace").strip()
    if not text.startswith("{"):
        return None
    try:
        item = json.loads(text)
    except json.JSONDecodeError:
        return None
    return item if isinstance(item, dict) else None


def _stop(process: subprocess.Popen, grace: float = 20.0) -> None:
    """Closing stdin asks the engine worker to stop; kill only after grace."""
    try:
        if process.stdin is not None and not process.stdin.closed:
            process.stdin.close()
    except OSError:
        pass
    try:
        process.wait(timeout=grace)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        process.terminate()
        process.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        try:
            process.kill()
        except OSError:
            pass
        process.wait()


def _watch_stdin(process: subprocess.Popen) -> None:
    """Ask the worker to stop when the caller closes or writes to bridge stdin."""
    try:
        stream = getattr(sys.stdin, "buffer", None)
        if stream is None:
            return
        while True:
            data = stream.read(1)
            if not data or data in (b"\n", b"\r", b"\x00"):
                break
        try:
            if process.stdin is not None and not process.stdin.closed:
                process.stdin.close()
        except OSError:
            pass
    except (OSError, ValueError):
        pass


def execute(
    request: dict,
    *,
    out=None,
    command: list[str] | None = None,
    root: Path | None = None,
    data_dir: str | Path | None = None,
    env: dict[str, str] | None = None,
    watch_stdin: bool = False,
) -> int:
    """Run one normalized request and forward the engine's JSON lines."""
    out = out if out is not None else sys.stdout.buffer
    root = root or _root()
    command = list(command) if command is not None else _engine_command()
    child_env = dict(os.environ if env is None else env)
    child_env["MSA_PIPE"] = "1"
    if data_dir is not None:
        child_env["MSA_DATA"] = str(Path(data_dir).expanduser().resolve())
    payload = (
        json.dumps(request, ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode("utf-8")

    try:
        process = subprocess.Popen(
            command,
            cwd=str(root),
            env=child_env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None,
        )
    except OSError as exc:
        _error(f"无法启动 MSA 执行器：{exc}")
        return EXIT_FAILED

    if watch_stdin:
        threading.Thread(
            target=_watch_stdin, args=(process,), name="msa-automas-stop", daemon=True
        ).start()
    status: str | None = None
    interrupted = False
    receiver_closed = False
    try:
        if process.stdin is None or process.stdout is None:
            _error("MSA 执行器未提供标准输入输出管道")
            _stop(process)
            return EXIT_FAILED
        try:
            process.stdin.write(payload)
            process.stdin.flush()
        except (BrokenPipeError, OSError):
            # The engine may exit before reading, for example when its runtime
            # is incomplete.  Its exit status and stdout still decide the end.
            pass
        while True:
            line = process.stdout.readline()
            if not line:
                break
            event = _event(line)
            if event is not None and event.get("event") == "end":
                status = event.get("status")
            try:
                out.write(line)
                out.flush()
            except (BrokenPipeError, OSError):
                receiver_closed = True
                _stop(process)
                break
        returncode = process.wait()
    except KeyboardInterrupt:
        interrupted = True
        _stop(process)
        returncode = process.poll()
    finally:
        try:
            if process.stdin is not None and not process.stdin.closed:
                process.stdin.close()
        except OSError:
            pass

    if interrupted or receiver_closed:
        return EXIT_CODES["stopped"]
    if status is None:
        _error(f"MSA 执行器未返回结束状态（exit={returncode}）")
        return EXIT_FAILED
    return EXIT_CODES.get(status, EXIT_FAILED)


def bridge_main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--automas-bridge" in argv:
        argv.remove("--automas-bridge")
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser(
        prog="MaaSilverPalace.Engine --automas-bridge",
        description="以无界面方式执行一次 MSA 任务请求，JSON 事件原样写到标准输出。",
    )
    parser.add_argument(
        "--request",
        required=True,
        help="请求 JSON 文件；- 表示从标准输入读取",
    )
    parser.add_argument("--data", help="MSA 数据目录，等同设置 MSA_DATA")
    parser.add_argument(
        "--print-request",
        action="store_true",
        help="只打印规范化后的执行器请求，不启动游戏执行",
    )
    parser.add_argument(
        "--watch-stdin",
        action="store_true",
        help="请求来自文件时监视标准输入；EOF、换行或 NUL 会让子进程优雅停止",
    )
    args = parser.parse_args(argv)
    try:
        if args.request == "-":
            text = sys.stdin.read()
        else:
            text = Path(args.request).read_text(encoding="utf-8-sig")
        raw = json.loads(text)
        if isinstance(raw, dict) and raw.get("useMsaConfig") is True:
            if args.data:
                data_dir = Path(args.data).expanduser().resolve()
            elif os.environ.get("MSA_DATA"):
                data_dir = Path(os.environ["MSA_DATA"]).expanduser().resolve()
            else:
                data_dir = _root() / "user"
            raw = build_profile_request(data_dir)
        request = normalize_request(raw)
    except (OSError, json.JSONDecodeError, BridgeError, ProfileError) as exc:
        _error(f"MSA AutoMAS 请求无效：{exc}")
        return EXIT_FAILED

    if args.print_request:
        print(json.dumps(request, ensure_ascii=False, indent=2))
        return EXIT_DONE
    return execute(
        request,
        data_dir=args.data,
        watch_stdin=args.watch_stdin and args.request != "-",
    )


if __name__ == "__main__":
    raise SystemExit(bridge_main(sys.argv[1:]))
