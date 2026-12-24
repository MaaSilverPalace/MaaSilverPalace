"""用 MSA headless bridge 执行一个 AUTO-MAS 账号。"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from auto_mas_core import (
    AutoProxyWorker,
    LogRecord,
    TaskUserItem,
    UserEntry,
    UserExpander,
)
from auto_mas_core.utils import ProcessManager, get_logger

from .bridge import (
    ConfigurationError,
    PreparedRun,
    format_event,
    prepare_run,
)
from .config import MsaConfig

logger = get_logger("MSA 专项")


class MsaWorker(AutoProxyWorker):
    """启动 MSA bridge 子进程，并把它的逐行事件映射到 AUTO-MAS 日志。"""

    def __init__(
        self,
        expander: "MsaExpander",
        user: TaskUserItem,
        config: UserEntry | None,
        *,
        device=None,
    ) -> None:
        if "device" in inspect.signature(AutoProxyWorker.__init__).parameters:
            super().__init__(expander=expander, user=user, config=config, device=device)
        else:
            super().__init__(expander=expander, user=user, config=config)
        self._started = datetime.now().astimezone()
        self._manager = ProcessManager()
        self._prepared: PreparedRun | None = None
        self._request_path: Path | None = None
        self._log_record: LogRecord | None = None
        self._log_lines: list[str] = []
        self._log_dirty = False
        self._last_flush = 0.0
        self._last_state_line = ""
        self._end_status = ""
        self._last_error = ""

    async def check(self) -> str | None:
        script_config = self.expander.script_config
        if not isinstance(script_config, MsaConfig):
            return "MSA 专项配置类型异常"
        try:
            self._prepared = prepare_run(
                script_config,
                str(self.user_info.info.user_id or "default"),
            )
        except ConfigurationError as exc:
            return str(exc)
        return None

    def _build_env(self) -> dict[str, str]:
        return dict(os.environ)

    def _append_line(self, text: str) -> None:
        line = str(text).rstrip("\r\n")
        if not line:
            return
        self._log_lines.append(line + "\n")
        self._log_dirty = True

    async def _flush_log(self, *, force: bool = False) -> None:
        if self._log_record is None:
            return
        if not force and (
            not self._log_dirty or time.monotonic() - self._last_flush < 0.25
        ):
            return
        content = self._log_lines[-4000:]
        await self._log_record.set_state(content=content)
        await self.script_info.set_log("".join(content[-300:]))
        self._last_flush = time.monotonic()
        self._log_dirty = False

    async def _handle_line(self, text: str) -> None:
        try:
            event = json.loads(text)
        except json.JSONDecodeError:
            self._append_line(text)
            await self._flush_log()
            return
        if not isinstance(event, dict):
            self._append_line(text)
            await self._flush_log()
            return

        kind = event.get("event")
        formatted = format_event(event)
        if kind == "state" and formatted.lines:
            if formatted.lines[0] == self._last_state_line:
                formatted = type(formatted)()
            else:
                self._last_state_line = formatted.lines[0]
        for line in formatted.lines:
            self._append_line(line)
        if formatted.error:
            self._last_error = formatted.error
        if formatted.end_status is not None:
            self._end_status = formatted.end_status
        await self._flush_log()

    async def _read_events(self, stream: asyncio.StreamReader) -> None:
        while True:
            raw = await stream.readline()
            if not raw:
                break
            text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            if text:
                await self._handle_line(text)

    async def _set_log_status(self, status: str) -> None:
        if self._log_record is not None:
            await self._flush_log(force=True)
            await self._log_record.set_state(status=status)

    async def _finalize(self, returncode: int) -> None:
        status = self._end_status
        if status == "done" and returncode == 0:
            user_status, reason = "完成", "MSA 任务完成"
        elif status == "partial":
            user_status, reason = "异常", "MSA 部分完成：部分任务按规则跳过"
        elif status == "skip":
            user_status = "跳过"
            reason = self._last_error or "MSA 任务已跳过"
        elif status == "stopped":
            user_status, reason = "异常", "MSA 任务已停止"
        else:
            user_status = "异常"
            reason = (
                self._last_error
                or f"MSA 执行器未正常结束（end={status or 'missing'}，exit={returncode}）"
            )
        self._append_line(reason)
        await self._set_log_status(reason)
        await self.user_info.set_state(status=user_status)
        log = logger.success if user_status == "完成" else logger.warning
        log(f"账号 {self.user_info.name}：{reason}")

    async def _shutdown_process(self) -> None:
        process = self._manager.process
        if process is None:
            return
        try:
            if process.stdin is not None and not process.stdin.is_closing():
                process.stdin.close()
        except (OSError, ValueError):
            pass
        if process.returncode is not None:
            return
        try:
            await asyncio.wait_for(process.wait(), timeout=20)
            return
        except asyncio.TimeoutError:
            pass
        try:
            await self._manager.kill()
        except Exception as exc:  # noqa: BLE001 - 收尾阶段记录并继续等进程退出
            logger.warning(f"MSA 进程终止调用失败：{exc}")
        try:
            await asyncio.wait_for(process.wait(), timeout=5)
        except asyncio.TimeoutError:
            logger.warning("MSA 进程在强制终止后仍未退出")

    async def main_logic(self) -> None:
        if self._prepared is None:
            raise RuntimeError("MSA 配置尚未通过检查")
        prepared = self._prepared

        await asyncio.to_thread(prepared.data_dir.mkdir, parents=True, exist_ok=True)
        self._request_path = (
            prepared.data_dir / "automas" / "requests" / f"{uuid4().hex}.json"
        )
        await asyncio.to_thread(
            self._request_path.parent.mkdir, parents=True, exist_ok=True
        )
        await asyncio.to_thread(
            self._request_path.write_text,
            json.dumps(prepared.request, ensure_ascii=False),
            "utf-8",
        )
        self._log_record = await self.user_info.add_log_record(
            self._started, LogRecord(status="MSA 运行中", content=[])
        )
        self._append_line(f"MSA 请求：{self._request_path}")
        self._append_line(f"数据目录：{prepared.data_dir}")

        program, *base_args = prepared.command
        args = [
            *base_args,
            "--request",
            str(self._request_path),
            "--data",
            str(prepared.data_dir),
            "--watch-stdin",
        ]
        try:
            await self._manager.open_process(
                program,
                *args,
                cwd=prepared.root,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=self._build_env(),
            )
            process = self._manager.process
            if process is None or process.stdout is None:
                raise RuntimeError("MSA 子进程未提供标准输出管道")
            await self._read_events(process.stdout)
            returncode = await process.wait()
            if self.cancelled or self.task_info.info.status == "cancelled":
                await self._set_log_status("任务已取消")
                return
            await self._finalize(returncode)
        except asyncio.CancelledError:
            await self._set_log_status("任务已取消")
            raise
        finally:
            await self._shutdown_process()
            if self._request_path is not None:
                try:
                    await asyncio.to_thread(self._request_path.unlink, missing_ok=True)
                except OSError:
                    pass


class MsaExpander(UserExpander[MsaConfig]):
    def build_worker(
        self,
        user: TaskUserItem,
        config: UserEntry | None,
        *,
        device=None,
    ) -> MsaWorker:
        return MsaWorker(expander=self, user=user, config=config, device=device)
