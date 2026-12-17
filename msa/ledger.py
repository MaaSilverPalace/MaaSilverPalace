"""Durable single-use actions. Flush the intent before any irreversible input."""

import hashlib
import json
import os
from contextlib import contextmanager
from datetime import datetime
from uuid import uuid4

from .flow import Manual
from .vision import USER


@contextmanager
def exclusive(path, *, busy="另一个窗口正在核对资源，请等它结束"):
    path.mkdir(parents=True, exist_ok=True)
    with (path / "actions.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise Manual(busy) from exc
        yield


def control(root, serial):
    """One input stream for a device, independent of the resource ledger lock."""
    address = serial.casefold()
    if address.startswith("localhost:"):
        address = "127.0.0.1:" + address.split(":", 1)[1]
    key = hashlib.sha256(address.encode()).hexdigest()[:24]
    return exclusive(
        root / "devices" / key,
        busy="另一窗口正在操作此设备，已停止本次任务。请等待原任务结束。",
    )


class Ledger:
    def __init__(self, serial, emit, root=USER):
        self.serial = serial
        self.emit = emit
        self.root = root
        self.path = root / "actions.jsonl"

    def latest(self, kind):
        row = None
        if self.path.exists():
            for line in self.path.read_text("utf-8").splitlines():
                try:
                    data = json.loads(line)
                    if data["serial"] == self.serial and data["kind"] == kind:
                        row = data
                except (ValueError, KeyError, TypeError) as exc:
                    raise Manual("操作记录不完整，请先核对，已禁止再次执行") from exc
        return row

    def save(self, row, state, message, **fields):
        event = {
            **row,
            **fields,
            "serial": self.serial,
            "at": datetime.now().isoformat(timespec="seconds"),
            "state": state,
            "message": message,
        }
        with self.path.open("ab") as stream:
            stream.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        self.emit("action", item=event)
        return event

    def preview(self, kind, task, before, summary, options, *, replay=False):
        previous = self.latest(kind)
        if (
            previous
            and previous["state"] not in ("preview", "complete", "cancelled")
            and not (
                kind in ("warrant", "estate", "level")
                and previous["state"] == "expired"
            )
        ):
            raise Manual("上次操作已进入执行阶段，请先核对结果，不会重发")
        return self.save(
            {
                "kind": kind,
                "id": uuid4().hex,
                "task": task,
                "before": before,
                "options": options,
                "replay": replay,
            },
            "preview",
            summary,
        )

    def authorize(self, kind, task, token):
        row = self.latest(kind)
        if (
            not row
            or row["state"] != "preview"
            or row["id"] != token
            or row["task"] != task
        ):
            raise Manual("没有匹配的有效预览，不能再次提交")
        age = (datetime.now() - datetime.fromisoformat(row["at"])).total_seconds()
        if not 0 <= age <= 180:
            raise Manual("预览已过期，请重新核对资源")
        return row

    def boundary(self, row, runner, point, message):
        if self.authorize(row["kind"], row["task"], row["id"]) != row:
            raise Manual("操作记录已变化，不重复提交")
        pending = self.save(row, "pending", message)
        runner.device.tap(*point)
        return pending

    def reconcile(self, items):
        """A fresh, independently scanned counter can finish an interrupted job."""
        for kind in ("craft", "gift", "coffee"):
            old = self.latest(kind)
            if (
                not old
                or old.get("replay")
                or old["state"] in ("preview", "complete", "cancelled")
            ):
                continue
            task = old["task"]
            hits = [
                i
                for i in items
                if i["tab"] == task["tab"] and i["name"] == task["name"]
            ]
            if len(hits) != 1:
                continue
            from .warrant import ratio

            now = ratio(hits[0]["progress"])
            if not now:
                continue
            a, b = map(int, task["progress"].split("/"))
            c, d = map(int, now.split("/"))
            if b == d and c > a:
                self.save(
                    old,
                    "complete",
                    f"纪事已核对 · {task['progress']} → {now}",
                    progress=now,
                    status=hits[0]["status"],
                )
