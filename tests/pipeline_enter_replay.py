"""Offline screens and device actions shared by entry and navigation pipelines."""

from __future__ import annotations

import shutil
from pathlib import Path

from msa import pc_hud
from msa.adb import FocusLost
from msa.flow import Runner, TaskOptions, Timing
from msa.pipeline import PIPELINE_DIR
from msa.pipeline.handlers_enter import register
from msa.pipeline.runtime import build_base_registry
from msa.vision import Hit, View


def _registry():
    reg = build_base_registry()
    register(reg)
    return reg


def _pipeline_dir(tmp_path: Path) -> Path:
    dest = tmp_path / "pipeline"
    dest.mkdir(exist_ok=True)
    for name in ("core.json", "enter.json", "nav_pc.json", "nav_android.json"):
        shutil.copy2(PIPELINE_DIR / name, dest / name)
    return dest


def _hit(text, x, y, score=0.98, icon=""):
    return Hit(text, (x - 10, y - 10, 20, 20), score, icon)


def _icon(name, x, y, score=0.98):
    return _hit(name, x, y, score, name)


def _android_home(*, in_menu=False, icons=()):
    hits = [_icon("menu", 1190, 46)]
    if in_menu:
        hits.extend(
            [
                _icon("mail", 1040, 213),
                _icon("events", 280, 310),
                _icon("warrant", 960, 310),
            ]
        )
    hits.extend(icons)
    return View((1280, 720), hits)


def _android_title(x=500, y=531):
    return View((1280, 720), [
        _hit("公告", 1195, 65), _hit("登出", 1195, 265), _hit("进入游戏", x, y),
    ])


def _android_mailbox(*, with_close=True, empty=True):
    hits = [_hit("邮件", 120, 42)]
    if empty:
        hits.append(_hit("暂无邮件", 640, 360))
    else:
        hits.append(_hit("一键领取", 1100, 660))
    if with_close:
        hits.append(_icon("close", 1185, 42))
    return View((1280, 720), hits)


def _android_signin():
    return View(
        (1280, 720),
        [
            _hit("城中大事", 120, 42),
            _hit("开幕签到", 640, 120),
            _hit("明日可领", 640, 500),
            _hit("已领取", 500, 500),
            _icon("close", 1185, 42),
        ],
    )


def _android_warrant_log():
    return View(
        (1280, 720),
        [
            _hit("侦探行令", 154, 30),
            _hit("纪事", 144, 54),
            _hit("当日纪事", 285, 289),
            _hit("本周纪事", 285, 369),
            _hit("本期纪事", 285, 449),
            _icon("warrant_log", 100, 200),
            _icon("warrant_book", 100, 126),
            _icon("close", 1185, 42),
        ],
    )


def _pc_warrant_log():
    return View(
        (1280, 720),
        [
            _hit("侦探行令", 97, 32),
            _hit("纪事", 89, 51),
            _hit("当日纪事", 285, 289),
            _hit("本周纪事", 285, 369),
            _hit("本期纪事", 285, 449),
        ],
        pc=True,
    )


def _pc_city():
    view = View(
        (1280, 720),
        [
            _hit("功能轮盘Tab", 1201, 690),
            _hit("缓行Ctrl", 1214, 662),
            _hit("抓取", 1210, 522),
            _hit("观察", 1210, 550),
            _hit("召唤马匹V", 1210, 578),
            _hit("跳跃", 1210, 606),
            _hit("冲刺Shift", 1212, 634),
            _hit("…Enter", 84, 687),
        ],
        pc=True,
    )
    pc_hud.enrich(view)
    return view


def _pc_esc_menu(*, with_mail=True):
    hits = [
        _hit("城中大事", 300, 319),
        _hit("角色", 445, 319),
        _hit("地图", 1050, 319),
        _hit("侦探行令", 976, 319),
        _hit("待办事项", 371, 319),
    ]
    if with_mail:
        hits.append(_hit("邮箱", 944, 217, 0.99, "mail"))
    return View((1280, 720), hits, pc=True)


def _pc_mailbox():
    return View(
        (1280, 720),
        [_hit("邮件", 89, 43), _hit("暂无邮件", 640, 360)],
        pc=True,
    )


def _pc_signin():
    return View(
        (1280, 720),
        [
            _hit("城中大事", 86, 43),
            _hit("开幕签到", 640, 120),
            _hit("明日可领", 640, 500),
            _hit("已领取", 500, 500),
        ],
        pc=True,
    )


def _pc_training():
    return View(
        (1280, 720),
        [
            _hit("待办事项", 97, 32),
            _hit("历练", 89, 51),
            _hit("日常筹备", 233, 281),
            _hit("潜质探索", 233, 347),
            _hit("94/240+", 1079, 38),
        ],
        pc=True,
    )


def _monthly_card_claim(days="28", *, pc=False, dx=0):
    return View(
        (1280, 720),
        [_hit(f"剩余天数:{days}", 663, 202 if pc else 168, 0.95),
         _hit("点击领取", 638 + dx, 566 if pc else 620, 1.0)],
        pc=pc,
    )


def _monthly_card_reward(days="28", qty="90", *, pc=False, dx=0):
    hits = [
        _hit(f"剩余天数:{days}", 663, 202 if pc else 168, 0.98),
        _hit("点击空白区域关闭", 639 + dx, 566 if pc else 619, 0.998),
    ]
    if qty:
        hits.append(_hit(qty, 640, 402, 0.96))
    return View((1280, 720), hits, pc=pc)


def _update_notice():
    return View(
        (1280, 720),
        [
            _hit("更新已完成，请重新启动游戏。", 640, 356),
            _hit("提示", 643, 238),
            _hit("确认", 643, 504),
        ],
    )


def _download_notice():
    return View(
        (1280, 720),
        [
            _hit("需要下载 120MB 资源更新", 640, 300),
            _hit("确认下载", 760, 500),
        ],
    )


def _text_view(*texts, dark=False, pc=False):
    hits = [_hit(t, 640, 300 + i * 40) for i, t in enumerate(texts)]
    return View((1280, 720), hits, dark=dark, pc=pc)


class FakeDevice:
    def __init__(
        self,
        frames,
        *,
        is_pc=False,
        foreground=True,
        launcher=True,
        self_start=None,
        exit_code=None,
    ):
        self.frames = list(frames)
        self.is_pc = is_pc
        self.focus = foreground
        self.launcher = launcher
        self.self_start = self_start
        self.exit_code = exit_code
        self.exit_time = None
        self.now = 0.0
        self.taps = []
        self.shortcuts = []
        self.backs = 0
        self.launches = 0
        self.captures = 0

    def foreground(self):
        return self.focus

    def at_launcher(self):
        return self.launcher

    def exit_reason(self):
        return self.exit_code

    def launch(self):
        self.launches += 1
        self.focus = True

    def screenshot(self):
        self.captures += 1
        if not self.focus:
            if self.self_start is None or (
                self.exit_time is not None and self.now - self.exit_time < self.self_start
            ):
                raise FocusLost("Game not in foreground")
            self.focus = True
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]

    def tap(self, x, y):
        self.taps.append((x, y))
        if (x, y) == (643, 504) and (self.self_start is not None or self.launcher is not None):
            # Simulate update restart exit when configured via RestartFakeDevice
            pass

    def back(self):
        self.backs += 1
        self.taps.append("back")

    def shortcut(self, name):
        self.shortcuts.append(name)
        self.taps.append(("key", name))


class RestartDevice(FakeDevice):
    def tap(self, x, y):
        self.taps.append((x, y))
        if (x, y) == (643, 504):
            self.exit_time = self.now
            self.focus = False


class PassthroughVision:
    def __init__(self):
        self.reads = 0

    def read(self, image):
        self.reads += 1
        return image


def _make_runner(
    frames,
    *,
    device_cls=FakeDevice,
    is_pc=False,
    serial="",
    auto_launch=True,
    restart_after_update=True,
    timeout=30,
    timing=None,
    options=None,
    **device_kw,
):
    dev = device_cls(frames, is_pc=is_pc, **device_kw)
    events = []

    def emit(kind, **fields):
        events.append((kind, fields))

    def wait(seconds=0):
        dev.now += seconds

    runner = Runner(
        dev,
        PassthroughVision(),
        emit,
        wait=wait,
        clock=lambda: dev.now,
        serial=serial or ("pc-cn-1" if is_pc else "127.0.0.1:16416"),
        auto_launch=auto_launch,
        restart_after_update=restart_after_update,
        timeout=timeout,
        timing=timing or Timing(page_seconds=10, poll_ms=500, post_tap_ms=500),
        options=options or TaskOptions(),
    )
    return runner, dev, events
