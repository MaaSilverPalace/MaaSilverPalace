"""离线契约测试：专项声明、配置入口与结果映射。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from msa_adapter import PLUGIN
from msa_adapter.bridge import (
    ConfigurationError,
    format_event,
    prepare_run,
)
from msa_adapter.config import MsaConfig, MsaUserConfig
from msa_adapter.worker import MsaWorker


class AdapterDeclarationTests(unittest.TestCase):
    def test_plugin_declares_msa_script_type(self):
        plugin = PLUGIN()
        self.assertEqual(plugin.script_type_key, "MSA")
        self.assertIs(plugin.decl.script_type, MsaConfig)
        self.assertIs(plugin.decl.user_type, MsaUserConfig)
        self.assertEqual([mode.value for mode in plugin.supported_modes], ["AutoProxy"])
        self.assertIsNone(plugin.plan_type)

    def test_form_only_exposes_msa_root(self):
        script = MsaConfig()
        self.assertIn("Install", MsaConfig.model_fields)
        self.assertFalse(
            {"Connection", "Device", "Tasks", "Rewards", "Runtime", "Advanced"}
            & set(MsaConfig.model_fields)
        )
        self.assertEqual(
            list(type(script.Install).model_fields),
            ["root"],
        )
        self.assertIn("info", MsaUserConfig.model_fields)
        self.assertFalse(
            {"Connection", "Device", "Tasks", "Rewards", "Runtime", "Advanced"}
            & set(MsaUserConfig.model_fields)
        )


class LaunchResolutionTests(unittest.TestCase):
    def script(self, root: Path) -> MsaConfig:
        script = MsaConfig()
        script.Install.root = str(root)
        return script

    def test_release_layout_and_default_user_data_dir(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            engine = root / "engine" / "MaaSilverPalace.Engine.exe"
            engine.parent.mkdir()
            engine.write_bytes(b"fixture")
            prepared = prepare_run(self.script(root), "default")
            self.assertEqual(prepared.command, (str(engine), "--automas-bridge"))
            self.assertEqual(prepared.data_dir, (root / "user").resolve())
            self.assertEqual(prepared.root, root.resolve())
            self.assertEqual(prepared.request, {"useMsaConfig": True})

    def test_source_layout_and_user_data_isolation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            python = root / ".venv" / "Scripts" / "python.exe"
            module = root / "msa" / "automas.py"
            python.parent.mkdir(parents=True)
            module.parent.mkdir(parents=True)
            python.write_bytes(b"fixture")
            module.write_text("# fixture", encoding="utf-8")
            prepared = prepare_run(self.script(root), "User-A")
            self.assertEqual(prepared.command[0], str(python))
            self.assertIn("--automas-bridge", prepared.command)
            self.assertEqual(prepared.data_dir, (root / "user" / "User-A").resolve())

    def test_missing_install_layout_reports_actionable_error(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(
                ConfigurationError, "MaaSilverPalace.Engine.exe"
            ):
                prepare_run(self.script(Path(directory)), "default")

    def test_empty_root_is_rejected(self):
        with self.assertRaisesRegex(ConfigurationError, "MSA 根目录"):
            prepare_run(MsaConfig(), "default")


class EventFormattingTests(unittest.TestCase):
    def test_log_task_state_notice_error_and_end_events(self):
        self.assertEqual(
            format_event({"event": "log", "message": "hello"}).lines, ("hello",)
        )
        task = format_event(
            {"event": "task", "task": "mail", "status": "done", "message": "已领取"}
        )
        self.assertEqual(task.lines, ("任务 邮件奖励：done · 已领取",))
        state = format_event({"event": "state", "message": "主城"})
        self.assertEqual(state.lines, ("状态 · 主城",))
        notice = format_event({"event": "notice", "message": "提示内容"})
        self.assertEqual(notice.lines, ("提示 · 提示内容",))
        failure = format_event({"event": "error", "message": "boom"})
        self.assertEqual(failure.lines, ("错误 · boom",))
        self.assertEqual(failure.error, "boom")
        end = format_event({"event": "end", "status": "done"})
        self.assertEqual(end.end_status, "done")
        self.assertEqual(format_event({"event": "observation", "item": {}}).lines, ())


class FakeLogRecord:
    def __init__(self) -> None:
        self.content: list[str] = []

    async def set_state(self, **fields) -> None:
        for name, value in fields.items():
            setattr(self, name, value)


class FakeScript:
    def __init__(self) -> None:
        self.log = ""

    async def set_log(self, text: str) -> None:
        self.log = text


class FakeUser:
    name = "tester"

    def __init__(self) -> None:
        self.status = ""

    async def set_state(self, **fields) -> None:
        for name, value in fields.items():
            setattr(self, name, value)


class WorkerFinalizeTests(unittest.IsolatedAsyncioTestCase):
    def make_worker(self) -> MsaWorker:
        worker = object.__new__(MsaWorker)
        worker._log_record = FakeLogRecord()
        worker._log_lines = []
        worker._log_dirty = False
        worker._last_flush = 0.0
        worker._last_state_line = ""
        worker._end_status = ""
        worker._last_error = ""
        worker.script_info = FakeScript()
        worker.user_info = FakeUser()
        return worker

    async def test_done_event_builds_log_and_marks_user_complete(self):
        worker = self.make_worker()
        await worker._handle_line(json.dumps({"event": "state", "message": "主城"}))
        await worker._handle_line(
            json.dumps(
                {
                    "event": "task",
                    "task": "mail",
                    "status": "done",
                    "message": "已领取",
                }
            )
        )
        await worker._handle_line(json.dumps({"event": "end", "status": "done"}))
        await worker._finalize(0)

        self.assertEqual(worker._end_status, "done")
        self.assertEqual(worker.user_info.status, "完成")
        self.assertEqual(worker._log_record.status, "MSA 任务完成")
        self.assertIn("任务 邮件奖励：done · 已领取\n", worker._log_record.content)
        self.assertIn("MSA 任务完成\n", worker._log_record.content)
        self.assertEqual(worker._log_record.content, worker._log_lines)
        self.assertIn("MSA 任务完成", worker.script_info.log)

    async def test_partial_is_not_reported_as_full_success(self):
        worker = self.make_worker()
        await worker._handle_line(json.dumps({"event": "end", "status": "partial"}))
        await worker._finalize(0)
        self.assertEqual(worker.user_info.status, "异常")
        self.assertIn("部分完成", worker._log_record.status)

    async def test_skip_and_error_messages(self):
        worker = self.make_worker()
        await worker._handle_line(
            json.dumps({"event": "error", "message": "设备未连接"})
        )
        await worker._handle_line(json.dumps({"event": "end", "status": "failed"}))
        await worker._finalize(1)
        self.assertEqual(worker.user_info.status, "异常")
        self.assertEqual(worker._log_record.status, "设备未连接")
        self.assertIn("错误 · 设备未连接\n", worker._log_record.content)

        skipped = self.make_worker()
        await skipped._handle_line(json.dumps({"event": "end", "status": "skip"}))
        await skipped._finalize(0)
        self.assertEqual(skipped.user_info.status, "跳过")

    async def test_missing_end_status_is_a_failure(self):
        worker = self.make_worker()
        await worker._handle_line("this is stderr text")
        await worker._finalize(1)
        self.assertEqual(worker.user_info.status, "异常")
        self.assertIn("this is stderr text\n", worker._log_record.content)
        self.assertIn("missing", worker._log_record.status)


if __name__ == "__main__":
    unittest.main()
