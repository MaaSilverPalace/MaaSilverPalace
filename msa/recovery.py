"""Read-only recovery clocks shared by idle schedule and dungeon energy."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from .ui_stability import near
from .warrant import inside


@dataclass(frozen=True)
class RecoveryClock:
    name: str
    cap: int
    tick: int

    def maximum_gain(self, since):
        """The first tick can be imminent. Each subsequent one needs a full interval."""
        if not since:
            return 1
        try:
            elapsed = (datetime.now() - datetime.fromisoformat(since)).total_seconds()
        except (TypeError, ValueError):
            return 0
        return 1 + int(elapsed // self.tick) if elapsed >= 0 else 0

    def countdown(self, view, have):
        row = 463 if view.pc else 489
        text = "".join(h.text for h in sorted(view.hits, key=lambda hit: hit.point[0])
                       if not h.icon and h.score >= .8 and inside(h, (625, row), 192, 13))
        # OCR may include the tiny clock icon as a Q next to the numbers.
        clocks = re.findall(r"(?<!\d)(\d{1,3})[:：]([0-5]\d)[:：]([0-5]\d)(?!\d)", text)
        if len(clocks) != 2 or "下次恢复" not in text or "完全恢复" not in text:
            return None
        first, full = (int(h) * 3600 + int(m) * 60 + int(s) for h, m, s in clocks)
        if 0 <= first <= self.tick and full == first + (self.cap - have - 1) * self.tick:
            return full

    def summary(self, have, now, seconds=None):
        label = f"{self.name} {have}/{self.cap}"
        if have == self.cap:
            return label + " · 已回满"
        if seconds is None:
            end = now + timedelta(seconds=(self.cap - have) * self.tick)
            start = end - timedelta(seconds=self.tick)
            return f"{label} · 预计 {start:%m-%d %H:%M} 至 {end:%m-%d %H:%M} 回满（按余额估算）"
        end = now + timedelta(seconds=seconds)
        hours, rest = divmod(seconds, 3600)
        return (f"{label} · 预计 {end:%m-%d %H:%M:%S} 回满"
                f" · 剩余 {hours:02}:{rest // 60:02}:{rest % 60:02}")

    def read(self, runner, have, icon, cancel_point, balance):
        """The only allowed inputs are the verified resource icon and Cancel."""
        now = datetime.now()
        if have == self.cap or icon is None:
            return have, now, None
        runner.wait(0)
        runner.device.tap(*icon)
        previous = None
        for attempt in range(9):
            runner.wait(.75 if not attempt else .25)
            image = runner.device.screenshot()
            captured = datetime.now()
            view = runner.vision.read(image)
            point = cancel_point(view)
            ready = point and previous and near(point, previous, 4)
            previous = point
            if not ready:
                continue
            current = balance(view)
            seconds = None
            if current in (have, have + 1):
                have, now = current, captured
                seconds = self.countdown(view, have)
            if seconds is None and attempt < 7 and have < self.cap:
                continue
            runner.wait(0)
            runner.device.tap(*point)
            runner.wait(.55)
            return have, now, seconds
        runner.log(f"未确认{self.name}补充窗口的取消按钮，未继续点击")
        return have, now, None


ENERGY = RecoveryClock("精力", 240, 6 * 60)
SCHEDULE = RecoveryClock("空闲行程", 300, 24 * 60)
