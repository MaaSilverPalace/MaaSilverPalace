"""Durable single-use actions. Flush the intent before any irreversible input."""

import hashlib
import json
import os
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
from uuid import uuid4

from . import diagnostics, game_day
from .flow import Manual
from .recovery import ENERGY, SCHEDULE
from .vision import USER

ACTIVITIES = ("gift", "coffee")


def _current_activity(row, now):
    # A receipt can update 'at' after reset. Keep the original preview window
    # as well. The seasonal shop has no reliable season id, so limit automatic
    # progress matching there to one game day.
    tab = row["task"]["tab"]
    at = datetime.fromisoformat(row["at"])
    window = game_day.window(tab, now)
    return at <= now and row.get("window") == window == game_day.window(tab, at)


def needs_review(row):
    """Include old battle receipts closed before the debit was confirmed."""
    return row["state"] in ("pending", "verified") or (
        row["kind"] == "battle"
        and row["state"] == "complete"
        and bool(row.get("claim"))
        and row.get("matched") is False
        and row.get("settlement") != "result"
    )


@contextmanager
def exclusive(path, *, busy="另一个窗口正在核对资源，请等它结束", label="resource_ledger"):
    path.mkdir(parents=True, exist_ok=True)
    try:
        lock = (path / "actions.lock").open("a+b")
    except OSError as exc:
        diagnostics.warning("资源锁文件不可用", lock=label, stage="open", error_type=type(exc).__name__)
        raise Manual(busy) from exc
    with lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            diagnostics.warning("资源锁获取失败", lock=label, stage="lock", error_type=type(exc).__name__)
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
        label="device_control",
    )


class Ledger:
    def __init__(self, serial, emit, root=USER):
        self.serial = serial
        self.emit = emit
        self.root = root
        self.path = root / "actions.jsonl"
        self._run_rows = None
        self.run_battles = None

    @classmethod
    def for_run(cls, runner, root=USER):
        """Keep one request's action state across pipeline callbacks and device locks."""
        book = getattr(runner, "_run_ledger", None)
        if not isinstance(book, cls) or book.serial != runner.serial or book.root != root:
            book = cls(runner.serial, runner.emit, root)
            book._run_rows = {}
            book.run_battles = {}
            runner._run_ledger = book
        return book

    def latest(self, kind):
        return self.latest_many((kind,))[kind]

    def has_unresolved(self):
        """An interrupted request must never authorize a handoff from disk history."""
        return (self._run_rows is None or any(map(needs_review, self._run_rows.values()))
                or any(map(needs_review, self.run_battles.values())))

    def _confirmed_result(self, row):
        """Android can settle on the victory receipt. PC also requires the debit."""
        return (row["kind"] == "battle" and not self.serial.startswith("pc-cn-")
                and row["state"] == "verified" and row.get("receipt") is True
                and row.get("claim") in ("single", "double", "weekly")
                and row.get("matched") is not False)

    def _finish_result(self, row):
        return self.save(row, "complete", "已记录历练成功画面", settlement="result")

    def review_row(self, runner, kind, task, token=None, *, archive=False):
        """Match the original receipt before any reconciliation or navigation."""
        row = self.latest(kind)
        if (not row or not needs_review(row) or not row.get("id") or row.get("task") != task
                or ((archive or token or row["state"] == "complete") and token != row["id"])):
            raise Manual("没有需要复核的记录")
        serial = getattr(runner, "serial", "")
        if (serial or archive or kind == "battle") and (not serial or serial != self.serial):
            raise Manual("未匹配原设备，未更新记录")
        if archive or kind not in ("refill", "coffee", "gift", "battle"):
            return row
        if row["state"] == "verified" and kind in ACTIVITIES and row.get("after"):
            return row
        # A later edit (e.g. a lost-focus note) cannot renew a debit.
        try:
            at = datetime.fromisoformat(row.get("claim_at") or row.get("submitted_at") or row["at"])
            now = datetime.now()
            age = (now - at).total_seconds()
        except (ValueError, TypeError, KeyError) as exc:
            raise Manual("上次提交时间无效，未更新记录") from exc
        if age < 0:
            raise Manual("上次提交时间异常，未更新记录")
        # During the second interval the first tick may still be the only
        # one seen. Beyond two intervals a one-tick balance check is stale.
        stale = (game_day.start(at) != game_day.start(now)
                 or (kind == "refill" and age >= 2 * ENERGY.tick)
                 or (kind == "coffee" and row.get("claimSent") and age >= 2 * SCHEDULE.tick))
        if stale:
            if token != row["id"] or not serial:
                raise Manual("上次结果已超出核对时限，请从原设备选择这条记录复核")
            if self._confirmed_result(row):
                return self._finish_result(row)
            self.save(row, "expired", "超出核对时限，原操作未核实，不计入收益")
            raise Manual("上次结果已过期，不计入收益，本次未重新提交")
        return row

    def latest_many(self, kinds):
        """Read one snapshot for this device, keeping only the requested kinds."""
        if self._run_rows is not None:
            return {kind: deepcopy(self._run_rows.get(kind)) for kind in kinds}
        latest = dict.fromkeys(kinds)
        if not latest or not self.path.exists():
            return latest
        try:
            with self.path.open(encoding="utf-8") as stream:
                for line in stream:
                    data = json.loads(line)
                    if data["serial"] != self.serial or data["kind"] not in latest:
                        continue
                    kind = data["kind"]
                    if kind in ACTIVITIES and not data.get("replay") and "window" not in data:
                        # Older logs record a preview followed by updates.
                        # Never infer the original period from a late update.
                        row = latest[kind]
                        if data["state"] == "preview":
                            data["window"] = game_day.window(
                                data["task"]["tab"], datetime.fromisoformat(data["at"])
                            )
                        elif row and row["id"] == data["id"] and "window" in row:
                            data["window"] = row["window"]
                    latest[kind] = data
        except (ValueError, KeyError, TypeError) as exc:
            raise Manual("操作记录读取失败，已停止") from exc
        return latest

    def save(self, row, state, message, **fields):
        now = datetime.now()
        event = {
            **row,
            **fields,
            "serial": self.serial,
            "at": now.isoformat(timespec="seconds"),
            "state": state,
            "message": message,
        }
        if state == "preview" and row["kind"] in ACTIVITIES and not row.get("replay"):
            event["window"] = game_day.window(row["task"]["tab"], now)
        if event["kind"] == "battle" and event.get("claim"):
            event.setdefault("claim_at", row["at"] if row.get("claim") else event["at"])
        if state == "pending" and event["kind"] == "coffee" and row.get("state") == "preview":
            event.setdefault("entered_at", event["at"])
        if state == "pending" and (event["kind"] == "gift" or event["kind"] == "refill"
                                   or (event["kind"] == "coffee" and event.get("claimSent"))):
            event.setdefault("submitted_at", event["at"])
        with self.path.open("ab") as stream:
            stream.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        if self._run_rows is not None:
            recorded = deepcopy(event)
            self._run_rows[event["kind"]] = recorded
            if event["kind"] == "battle":
                self.run_battles[event["id"]] = recorded
        self.emit("action", item=event)
        return event

    def end_interrupted(self, kinds):
        """A new task uses live state. Never reuse an interrupted submission."""
        for kind, row in self.latest_many(sorted(kinds)).items():
            if not row or not needs_review(row):
                continue
            if kind == "battle" and not row.get("claim") and not row.get("receipt"):
                self.save(row, "cancelled", "历练已中断，未提交领奖")
            elif self._confirmed_result(row):
                self._finish_result(row)

    def preview(self, kind, task, before, summary, options, *, replay=False):
        previous = self.latest(kind)
        if previous and (
            needs_review(previous)
            or (
                previous["state"] not in ("preview", "complete", "cancelled", "failed")
                and not (
                    previous["state"] == "expired"
                    and kind in ("warrant", "estate", "level", "battle", "refill", *ACTIVITIES)
                )
            )
        ):
            raise Manual("本次操作已经提交，不会重发")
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
        now = datetime.now()
        age = (now - datetime.fromisoformat(row["at"])).total_seconds()
        if not 0 <= age <= 180:
            raise Manual("预览已过期，请重新核对资源")
        if (
            kind in ACTIVITIES
            and not row.get("replay")
            and not _current_activity(row, now)
        ):
            raise Manual("纪事核对期限已过，请重新检查行令和预览")
        return row

    def boundary(self, row, runner, point, message):
        if self.authorize(row["kind"], row["task"], row["id"]) != row:
            raise Manual("操作记录已变化，不重复提交")
        pending = self.save(row, "pending", message)
        # Coffee starts a round here. Only the later reward claim spends points.
        if row["kind"] == "gift":
            runner.claim_started = True
        if row["kind"] in ("battle", "refill"):
            runner.battle_pending = True
        runner.device.tap(*point)
        return pending

    def reconcile(self, items):
        """A fresh, independently scanned counter can finish an interrupted job."""
        for old in self.latest_many(ACTIVITIES).values():
            if not old or old.get("replay") or not needs_review(old):
                continue
            task = old["task"]
            hits = [
                i
                for i in items
                if i["tab"] == task["tab"] and i["name"] == task["name"]
            ]
            if len(hits) != 1:
                continue
            if not _current_activity(old, datetime.now()):
                self.save(old, "expired", "原纪事核对期限已过或无法确认，旧操作未核实")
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
