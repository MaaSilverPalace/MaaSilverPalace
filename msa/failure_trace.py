"""Per-task, local-only recognition evidence. Never capture a new screen on error."""

from __future__ import annotations

import json
import re
from collections import deque
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING
from uuid import uuid4

from PIL import Image, ImageDraw

from . import diagnostics

if TYPE_CHECKING:
    from .combat_read import Hud
    from .viewport import PCFrame
    from .vision_view import View

KEEP_FAILURES = 20
_FOLDER = re.compile(r"\d{8}-\d{6}-\d{6}-[0-9a-f]{12}")
_IDENTITY = re.compile(
    r"(?i)UID|用户ID|账户|账号|昵称|验证码|密码|登录|手机号|@|\d{8,}|token|cookie|bearer"
)
_active = ContextVar("failure_trace", default=None)


@contextmanager
def recording(trace, node=""):
    """Maa invokes callbacks on native threads, including nested subgraphs."""
    token = _active.set(trace)
    try:
        if trace is not None and node:
            trace.node = node
        yield
    finally:
        _active.reset(token)


def event(kind, **fields):
    trace = _active.get()
    if trace is not None:
        trace.events.append(
            dict(ms=trace.elapsed(), frame=trace.seq, kind=kind, **fields)
        )


def observed(image, view):
    trace = _active.get()
    if trace is not None:
        trace.observe(image, view)


def observed_hud(image, hud):
    """The live combat loop often recognizes only a few regions of the frame."""
    trace = _active.get()
    if trace is not None:
        trace.observe(image, None, hud=hud)


def before_input(action):
    trace = _active.get()
    if trace is not None and trace.frames:
        trace.before = trace.frames[-1]
        event("input", action=action)


def fail(status, message, *, task=None):
    trace = _active.get()
    if trace is not None:
        trace.save(status, message, task=task)


def begin(task, node):
    trace = _active.get()
    if trace is not None:
        trace.node = node
        trace.begin(task)


@dataclass
class _Frame:
    number: int
    ms: int
    node: str
    image: Image.Image | PCFrame | None
    view: View | None
    hud: Hud | None


def _prune(parent):
    folders = sorted(
        p
        for p in parent.iterdir()
        if _FOLDER.fullmatch(p.name)
        and p.is_dir()
        and not p.is_symlink()
        and not p.is_junction()
        and (p / "recognition.json").is_file()
    )
    for folder in folders[:-KEEP_FAILURES]:
        # Leave foreign files and unfinished writes alone.
        with suppress(OSError):
            for name in (
                "frame-1.png",
                "frame-2.png",
                "frame-3.png",
                "frame-4.png",
                "recognition.json",
            ):
                (folder / name).unlink(missing_ok=True)
            folder.rmdir()


def _safe_text(text, root):
    clean = diagnostics.redact(str(text), root)
    return re.sub(
        r"(?i)(?:UID|账号|账户|手机号|验证码)\s*[:：=]?\s*\S+|[\w.+-]+@[\w.-]+|\d{8,}",
        "<已遮盖>",
        clean,
    )


def _save_image(result, source, folder, index, masks):
    if source is None or result["size"] != source.size or source.size != (1280, 720):
        return
    # Defer normalizing PC combat crops until a failure actually needs saving.
    if not isinstance(source, Image.Image):
        source = source.full()
    image = Image.new("RGB", source.size)
    image.paste(source)
    draw = ImageDraw.Draw(image)
    for rect in masks:
        draw.rectangle(rect, fill="black")
    name = f"frame-{index}.png"
    image.save(folder / name, compress_level=2)
    result["image"] = name


def _describe(frame, folder, index, before):
    view = frame.view
    result = {
        "frame": frame.number,
        "ms": frame.ms,
        "node": frame.node,
        "before_input": before,
    }
    masks = [(0, 686, 1280, 720)]
    if frame.hud is not None:
        hud = frame.hud
        result["hud"] = {
            "kills": int(hud.kills), "total": int(hud.total), "seconds": int(hud.seconds)
        }
        if view is None:
            result.update(scene="battle_hud", size=(1280, 720), hits=[])
            _save_image(result, frame.image, folder, index, masks)
            return result
    result.update(
        scene=view.scene,
        size=view.size,
        transition=bool(view.transition),
        dark=bool(view.dark),
    )
    pending = view.pending_content
    scene = pending.scene if pending else view.scene
    observed_hits = pending.hits if pending else view.hits
    if (
        view.guard
        or scene in {"title", "login", "login_pending", "agreement"}
        or any(
            re.search("验证码|密码|扫码登录|短信登录|身份验证", hit.text)
            for hit in observed_hits
        )
    ):
        result["omitted"] = "受保护页面"
        return result

    # Normalized game viewport only. Never keep PIL metadata, a desktop, or a
    # mutable reference in the saved artifact. Mask the ID strip and menu profile.
    result.update(
        highest_tier=int(view.unlocked_tier),
        mail_issue=view.mail_issue,
        stabilizer_selected=bool(view.stabilizer_selected),
        reward_counts=[int(count) for count, _ in view.rail_drops],
    )
    if pending:
        result.update(pending_scene=pending.scene, waiting_for=pending.reason)
    if scene == "mailbox":
        # Header and action bar suffice to diagnose attachment controls.
        masks.append((0, 90, 1280, 590))
    elif scene == "menu" or view.in_menu:
        masks.append((0, 0, 675, 154))
    hits = []
    for hit in observed_hits:
        x, y, w, h = hit.box
        if _IDENTITY.search(hit.text) or (
            any(c in hit.text for c in (":", "=", "/", "\\", "_"))
            and diagnostics.redact(hit.text) != hit.text
        ):
            masks.append((x - 8, y - 6, x + w + 8, y + h + 6))
            continue
        if len(hits) < 100 and not any(
            a <= hit.point[0] <= c and b <= hit.point[1] <= d for a, b, c, d in masks
        ):
            hits.append(
                {
                    "text": hit.text[:48],
                    "icon": hit.icon,
                    "box": list(map(int, hit.box)),
                    "score": round(float(hit.score), 4),
                }
            )
    result["hits"] = hits
    _save_image(result, frame.image, folder, index, masks)
    return result


class FailureTrace:
    def __init__(self, runner, root, op):
        self.runner = runner
        self.root = Path(root)
        self.op = op
        self.node = ""
        self.frames = deque(maxlen=3)
        self.events = deque(maxlen=64)
        self.begin(op)

    def begin(self, task):
        self.task = task
        self.start = monotonic()
        self.frames.clear()
        self.events.clear()
        self.before = None
        self.seq = 0
        self.saved = False

    def elapsed(self):
        return round((monotonic() - self.start) * 1000)

    def observe(self, image, view, *, hud=None):
        from .viewport import PCFrame

        # Keep references to the last immutable game captures only. Encoding
        # or serializing on successful frames would slow down combat and OCR.
        if self.frames and self.frames[-1].image is image:
            previous = self.frames[-1]
            if hud is not None:
                previous.hud = hud
                return
            if previous.view is view or previous.view is None:
                previous.view = view
                return
        self.seq += 1
        self.frames.append(
            _Frame(
                self.seq,
                self.elapsed(),
                self.node,
                image if isinstance(image, (Image.Image, PCFrame)) else None,
                view,
                hud,
            )
        )

    def save(self, status, message, *, task=None):
        if self.saved or status not in ("manual", "failed"):
            return
        self.saved = True
        try:
            now = datetime.now().astimezone()
            parent = self.root / "failures"
            folder = parent / f"{now:%Y%m%d-%H%M%S-%f}-{uuid4().hex[:12]}"
            folder.mkdir(parents=True)
            frames = list(self.frames)
            if self.before and all(f is not self.before for f in frames):
                frames.insert(0, self.before)
            events = list(self.events)
            for item in events:
                if "detail" in item:
                    item["detail"] = _safe_text(item["detail"], self.root)[:240]
            data = {
                "time": now.isoformat(timespec="milliseconds"),
                "task": task or self.task,
                "op": self.op,
                "node": self.node,
                "status": status,
                "elapsed_ms": self.elapsed(),
                "platform": "PC"
                if getattr(self.runner.device, "is_pc", False) is True
                else "Android",
                "reason": _safe_text(message, self.root)[:600],
                "events": events,
                "frames": [],
            }
            for i, frame in enumerate(frames, 1):
                try:
                    info = _describe(frame, folder, i, frame is self.before)
                except Exception as exc:  # noqa: BLE001 - retain other frames and the failure reason
                    info = {"frame": frame.number, "omitted": type(exc).__name__}
                data["frames"].append(info)
            report = folder / "recognition.json"
            report.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            with suppress(OSError):
                _prune(parent)
            self.runner.log(f"已保存失败诊断 · failures/{folder.name}")
        except Exception as exc:  # noqa: BLE001 - diagnostics must not affect task control
            diagnostics.write_log(
                f"保存失败诊断遇到错误 · {type(exc).__name__}",
                level="WARN",
                root=self.root,
            )
