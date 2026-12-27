"""Shared Android screen fixtures and a device-free, clocked replay runner."""

from msa.adb import FocusLost
from msa.dungeons import GROUPS
from msa.flow import Runner, TaskOptions
from msa.vision import Hit, View


def page(*labels):
    return View(
        (1280, 720),
        [Hit(label, (460 + 110 * i, 515, 80, 32)) for i, label in enumerate(labels)],
    )


def hit(text, x, y, score=1):
    return Hit(text, (x - 20, y - 10, 40, 20), score)


def android_title():
    title = page("进入游戏")
    title.hits += [Hit("公告", (1173, 50, 45, 30)), Hit("登出", (1173, 250, 45, 30))]
    return title


def android_mailbox(label="领取全部"):
    return View((1280, 720), [
        hit("邮件", 118, 45), hit(label, 338, 661), hit("删除已读", 111, 661),
    ])


class Replay:
    def __init__(self, *frames):
        self.frames = list(frames)
        self.events = []
        self.inputs = []
        self.now = 0
        self.focus = True

    def foreground(self):
        return self.focus

    def exit_reason(self):
        return None

    def screenshot(self):
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]

    @staticmethod
    def read(frame):
        return frame

    def wait(self, seconds):
        self.now += seconds

    def tap(self, x, y):
        self.inputs.append((x, y))

    def back(self):
        self.inputs.append("back")

    def scroll_warrant(self, up, *, compact=False):
        self.inputs.append(("swipe", up))

    def run(self, *tasks, auto=True, restart=True):
        return Runner(
            self,
            self,
            lambda event, **data: self.events.append((event, data)),
            wait=self.wait,
            clock=lambda: self.now,
            timeout=10,
            auto_launch=auto,
            restart_after_update=restart,
        ).run(tasks)


class RestartReplay(Replay):
    def __init__(self, *frames, launcher=True, self_start=None):
        super().__init__(*frames)
        self.launcher = launcher
        self.self_start = self_start
        self.exit_time = None
        self.launches = 0

    def tap(self, x, y):
        super().tap(x, y)
        if (x, y) == (643, 503):
            self.exit_time = self.now
            self.focus = False

    def screenshot(self):
        if not self.focus:
            if self.self_start is None or self.now - self.exit_time < self.self_start:
                raise FocusLost("Game restarting")
            self.focus = True
        return super().screenshot()

    def at_launcher(self):
        return self.launcher

    def launch(self):
        self.launches += 1
        self.focus = True


class DailyCrash(RestartReplay):
    reason = 5

    def screenshot(self):
        frame = super().screenshot()
        if frame is None:
            self.focus = False
            raise FocusLost()
        return frame

    def exit_reason(self):
        return self.reason if not self.focus else None


def configured(replay, options=None):
    return Runner(
        replay,
        replay,
        lambda kind, **data: replay.events.append((kind, data)),
        wait=replay.wait,
        clock=lambda: replay.now,
        options=TaskOptions.parse(options),
    )


def activity(title, *labels):
    return View(
        (1280, 720),
        [
            hit("城中大事", 167, 46),
            hit("十四日推演", 149, 167),
            hit("开幕签到", 134, 256),
            hit(title, 1150, 151),
            *[hit(t, 700 + 100 * i, 388) for i, t in enumerate(labels)],
        ],
    )


def mail_menu(*extra):
    return View(
        (1280, 720),
        [
            Hit("城中大事", (93, 265, 65, 60), 1, "events"),
            Hit("关闭", (1163, 19, 45, 46), 1, "close"),
            hit("待办事项", 304, 314),
            *extra,
        ],
    )


def training(*extra, title="历练"):
    return View(
        (1280, 720),
        [
            hit("待办事项", 150, 30),
            hit(title, 149, 55),
            hit("城中漫游", 172, 114),
            hit("历练", 412, 114),
            hit("作战范式", 651, 114),
            hit("195/240+", 985, 40),
            *(
                hit(g["label"], 135, 267 + 81 * i)
                for i, g in enumerate(GROUPS.values())
            ),
            *extra,
        ],
    )


def warrant_frame(tab="day", subtitle="纪事"):
    return View(
        (1280, 720),
        [
            hit("侦探行令", 154, 30),
            hit(subtitle, 144, 54),
            hit("5", 192, 125),
            hit("600/1000", 268, 134),
            hit("本周经验上限：3600/12000", 930, 134),
            hit("剩余时间：63天11小时", 234, 662),
            hit("解锁「真理的信标」", 1082, 667),
            hit("等级购买", 350, 126),
            hit("当日纪事", 285, 289),
            hit("本周纪事", 285, 369),
            hit("本期纪事", 285, 449),
            hit("登录游戏1次", 585, 253),
            hit("1/1", 580, 302),
            hit("领取", 1054, 273),
            hit("累计消耗5点空闲行程", 586, 369),
            hit("0/5", 581, 417),
            hit("前往", 1054, 389),
            hit("消耗任意精力", 585, 485),
            hit("1/1", 580, 533),
            hit("已领取", 1054, 505),
        ],
        active_warrant=tab,
    )


def goal(*labels, name="雾宁"):
    return training(
        hit("培养目标", 130, 185),
        hit(name, 109, 208),
        hit("培养还需获取资源", 381, 178),
        hit("更换培养目标", 1067, 608),
        *labels,
    )
