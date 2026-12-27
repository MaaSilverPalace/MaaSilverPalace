"""Synthetic visitor journeys, character screens and gift options for offline tests."""


from msa.screens import BASE
from msa.vision import View
from tests.msa_replay import Replay, configured, hit, warrant_frame
from tests.test_level_rewards import book_view, icon

GUEST = "灰姑娘"
OTHER = "馨西亚二世"
TASK = {"tab": "week", "name": "赠送任意角色5次礼物", "progress": "2/5"}
OPTIONS = {"recipient": GUEST, "reserve": 1}
PREVIEW = {
    "mode": "preview",
    "mission": TASK,
    "serial": "test",
    "activityOptions": OPTIONS,
}


def profile(guest):
    return View(
        BASE,
        [
            hit("侧写", 139, 31),
            hit(guest, 175, 54),
            hit(guest, 353, 162),
            hit("默契等级", 599, 123),
            hit("赠礼", 732, 96),
            icon("profile_grid", 1186, 664),
        ],
    )


def grid(active=False):
    return View(
        BASE,
        [
            hit("选择角色", 116, 30),
            hit("默契度", 160, 662),
            hit(GUEST if active else OTHER, 1005, 550),
            icon("profile_candidate", 118, 136, OTHER),
            icon("profile_candidate", 238, 274, GUEST),
            icon("profile_selected", 238, 274)
            if active
            else icon("profile_selected", 118, 136),
            icon("profile_back", 1186, 41),
        ],
    )


def locked():
    return View(
        BASE,
        [
            hit("侧写", 139, 30),
            hit("尚未解锁该与角色的同谋", 380, 331),
            hit("完成重案追踪-焚尽灰姑娘", 263, 389),
            hit("提前揭示", 226, 451),
            icon("close", 1185, 42),
        ],
    )


def visit(guest):
    return View(
        BASE,
        [
            hit("确认", 782, 442),
            hit("取消", 496, 443),
            hit(f"是否返回事务所，向{guest}赠送礼物？", 635, 350),
        ],
    )


def talk(guest):
    return View(
        BASE,
        [
            hit(guest, 974, 180),
            hit("赠送礼物", 886, 383),
            hit("更换访客", 891, 445),
            hit("离开", 865, 507),
        ],
    )


def bag(guest, *, selected=False, after=False):
    items = [
        hit("赠送礼物", 163, 44),
        hit("默契等级", 1135, 126),
        hit(guest, 974, 180),
        hit(guest + "今日可接受", 1118, 440),
        hit("今日可赠送：" + ("10" if after else "11"), 1138, 510),
        icon("gift_limit", 1107, 474, "1" if after else "2"),
        icon("trust", 1135, 232, "200/500" if after else "0/500"),
        icon("gift_choice", 123, 583),
        icon("close", 1185, 42),
    ]
    if selected:
        items += [
            hit("清空选择", 887, 664),
            hit("赠送", 1107, 663),
            hit("示例礼物", 254, 398),
            hit("可作为礼物赠送", 254, 436),
            icon("gain", 1090, 232, "+200"),
            icon("gift_mark", 123, 583),
            icon("gift_amount", 138, 602, "1/3"),
        ]
    else:
        items.append(hit("请选择要赠送的礼物", 1120, 670))
    return View(BASE, items)


def week():
    week = warrant_frame("week")
    week.hits[11:14] = [
        hit(TASK["name"], 585, 253),
        hit("3/5", 580, 302),
        hit("前往", 1054, 273),
    ]
    return week


def client(dev):
    r = configured(dev)
    r.serial = "test"
    return r


class Journey(Replay):
    def __init__(self, locked_guest):
        super().__init__(profile(OTHER))
        self.routes = [
            ((1186, 664), grid()),
            ((238, 274), grid(True)),
            ((1186, 41), locked() if locked_guest else profile(GUEST)),
        ]
        if locked_guest:
            self.routes.append(((1185, 42), book_view(False)))
        else:
            self.routes += [
                ((732, 96), visit(GUEST)),
                ((782, 442), talk(GUEST)),
                ((886, 383), bag(GUEST)),
                ((123, 583), bag(GUEST, selected=True)),
                ((1107, 663), bag(GUEST, after=True)),
                ((1185, 42), week()),
            ]

    def tap(self, x, y):
        expected, after = self.routes.pop(0)
        assert (x, y) == expected
        self.inputs.append((x, y))
        self.frames = [after]


def identity(who):
    return View(
        BASE,
        [
            hit("角色身份", 153, 31),
            hit(who + "·医生", 165, 54),
            hit(who, 284, 317),
            hit("提升阅历", 384, 663),
            hit("同谋", 1007, 662),
            icon("profile_grid", 1186, 664),
        ],
    )


def roles(active):
    return View(
        BASE,
        [
            hit("角色列表", 116, 30),
            hit("等级", 152, 662),
            icon("profile_candidate", 364, 418, "尔阁"),
            icon("profile_candidate", 364, 556, "法索"),
            icon("profile_selected", 364, 418 if active else 556),
        ],
    )


def doorstep(who, second):
    v = visit(who)
    v.hits[-1] = hit(
        f"{who}暂未被邀请来访，是否前往事务所门口向{second}赠送礼物？", 634, 349
    )
    return v


def detective_identity():
    return View(BASE, [
        hit("角色身份", 153, 31), hit("玩家·侦探", 166, 54), hit("玩家", 285, 318),
        hit("查看手法", 310, 497), icon("profile_grid", 1186, 664), icon("close", 1185, 42),
    ])
