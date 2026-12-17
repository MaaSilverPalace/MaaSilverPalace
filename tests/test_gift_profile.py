"""Visitor selection, preview consent and no re-send on incomplete evidence."""

import pytest
from PIL import Image, ImageDraw

from msa import gifting, jobs, warrant
from msa.flow import Manual
from msa.ledger import Ledger
from msa.screens import BASE
from msa.vision import View
from tests.test_level_rewards import book_view, icon
from tests.test_msa import Replay, configured, hit, warrant_frame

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


@pytest.mark.parametrize(
    "target,second,accepted",
    [
        ("5", "5", True),
        ("5", "3", False),
        ("3", "3", False),
        ("5", "", False),
    ],
)
def test_cropped_gift_title_requires_matching_count_and_both_crops(
    target, second, accepted
):
    screen = week()
    screen.hits[11] = hit("赠送任意5次礼物", 599, 229)
    image = Image.new("RGB", BASE)
    ImageDraw.Draw(image).rectangle((365, 372, 409, 387), fill="white")
    crops = {
        (510, 214, 181, 30): f"赠送任意角色{target}次礼物",
        (511, 213, 183, 32): f"赠送任意角色{second}次礼物" if second else "",
    }
    warrant.enrich(screen, image, lambda box: crops.get(box, ""))
    assert screen.hits[11].text == (TASK["name"] if accepted else "赠送任意5次礼物")


def client(dev):
    r = configured(dev)
    r.serial = "test"
    return r


@pytest.mark.parametrize("second", ["+200", "+100", ""])
def test_shifted_gain_needs_both_crops_and_keeps_the_exact_item(second):
    view = bag(OTHER, selected=True)
    view.hits = [
        h for h in view.hits if h.icon in ("", "close") and h.text != "示例礼物"
    ]
    view.hits.append(hit("自律机械貓咪玩偶", 266, 398))
    image = Image.new("RGB", BASE)
    draw = ImageDraw.Draw(image)
    draw.point([(149, 554), (149, 569), (138, 562), (160, 562)], "white")
    draw.point([(104, 565), (112, 568), (111, 575)], (240, 100, 100))
    draw.point([(115, 613), (129, 614)], (140, 110, 240))
    crops = {
        (1094, 454, 26, 40): "3",
        (1110, 218, 51, 28): "300/500",
        (1068, 219, 43, 28): "2003",
        (1060, 219, 44, 28): "+200",
        (1059, 220, 45, 26): second,
        (118, 590, 41, 25): "1/1",
    }
    gifting.add_fields(view, image, crops.__getitem__)
    if second != "+200":
        with pytest.raises(Manual, match="紫色礼物"):
            gifting.selected(view)
        return
    before, _ = gifting.selected(view)
    assert before["item"] == "自律机械猫咪玩偶"
    assert before["trust"] == "300/500" and before["have"] == 1
    assert before["person"] == OTHER and before["cost"] == 1


def test_office_waits_for_visitor_actions_after_home_appears(tmp_path):
    home = [icon("home_anchor", 1137, 49), icon("menu", 1188, 47)]
    interaction = [*home, hit("互动", 721, 347)]
    ready = View(BASE, [*interaction, hit("对话", 721, 410)])
    routes = [
        ((782, 442), [View(BASE, home), View(BASE, interaction), ready]),
        ((721, 410), [talk(OTHER)]),
        ((886, 383), [bag(OTHER)]),
        ((123, 583), [bag(OTHER, selected=True)]),
    ]

    class Office(Replay):
        def tap(self, x, y):
            expected, self.frames = routes.pop(0)
            assert (x, y) == expected
            super().tap(x, y)

    dev = Office(visit(OTHER))
    request = dict(PREVIEW, activityOptions=dict(OPTIONS, recipient=OTHER))
    runner = client(dev)
    jobs.run(runner, request, tmp_path)
    assert not routes and (1107, 663) not in dev.inputs
    assert Ledger("test", runner.emit, tmp_path).latest("gift")["state"] == "preview"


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


def test_story_locked_returns_only_from_a_profile_opened_by_msa(tmp_path):
    for d in (Journey(True), Replay(locked())):
        with pytest.raises(Manual, match="焚尽灰姑娘"):
            jobs.run(client(d), PREVIEW, tmp_path)
        if isinstance(d, Journey):
            assert d.inputs == [(1186, 664), (238, 274), (1186, 41), (1185, 42)]
            assert d.frames[0].scene == "warrant_book"
        else:
            assert not d.inputs
        assert not (tmp_path / "actions.jsonl").exists()


def test_simulated_unlocked_visitor_preview_consumes_nothing_then_one_send(tmp_path):
    d = Journey(False)
    r = client(d)
    jobs.run(r, PREVIEW, tmp_path)
    book = Ledger("test", r.emit, tmp_path)
    entry = book.latest("gift")
    assert entry["state"] == "preview" and entry["before"]["person"] == GUEST
    assert entry["before"]["cost"] == 1 and (1107, 663) not in d.inputs
    command = dict(PREVIEW, mode="execute", token=entry["id"])
    with pytest.raises(Manual):
        jobs.run(
            r, dict(command, activityOptions=dict(OPTIONS, recipient=OTHER)), tmp_path
        )
    d.frames = [bag(OTHER, selected=True)]
    with pytest.raises(Manual):
        jobs.run(r, command, tmp_path)
    d.frames = [bag(GUEST, selected=True)]
    assert jobs.run(r, command, tmp_path) == "done"
    result = book.latest("gift")
    assert result["state"] == "complete" and result["progress"] == "3/5"
    assert result["after"] == {"today": 10, "limit": 1, "trust": "200/500"}
    with pytest.raises(Manual):
        jobs.run(r, command, tmp_path)
    assert d.inputs.count((1107, 663)) == 1 and not d.routes


@pytest.mark.parametrize(
    "v", [visit(OTHER), talk(OTHER), bag(OTHER), bag(OTHER, selected=True)]
)
def test_person_mismatch_never_acts(tmp_path, v):
    dev = Replay(v)
    with pytest.raises(Manual):
        jobs.run(client(dev), PREVIEW, tmp_path)
    assert not dev.inputs and not (tmp_path / "actions.jsonl").exists()


@pytest.mark.parametrize(
    "options",
    [
        {"recipient": "任意"},
        {"recipient": None},
        {"recipient": ["灰姑娘"]},
        {"reserve": True},
        {"reserve": -1},
        {"count": 2},
        {"reveal": True},
        {"buy": True},
    ],
)
def test_invalid_request_rejected_before_navigation(tmp_path, options):
    d = Replay(book_view(False))
    with pytest.raises(ValueError):
        jobs.run(client(d), dict(PREVIEW, activityOptions=options), tmp_path)
    assert not d.inputs


def test_ambiguous_selection_or_unsafe_visit_no_input(tmp_path):
    duplicate = grid()
    duplicate.hits.append(icon("profile_candidate", 358, 274, GUEST))
    purchase = visit(GUEST)
    purchase.hits.append(hit("是否消耗", 640, 299))
    multi = bag(GUEST, selected=True)
    multi.hits[-1] = icon("gift_amount", 138, 602, "2/3")
    mismatch = bag(GUEST, selected=True)
    mismatch.hits[3] = hit(OTHER + "今日可接受", 1118, 440)
    wrong = profile(GUEST)
    wrong.hits[2] = hit(OTHER, 355, 162)
    for frame in (duplicate, purchase, multi, mismatch, wrong):
        d = Replay(frame)
        with pytest.raises(Manual):
            jobs.run(client(d), PREVIEW, tmp_path)
        assert not d.inputs
    with pytest.raises(Manual, match="预留"):
        jobs.run(
            client(Replay(bag(GUEST, selected=True))),
            dict(PREVIEW, activityOptions=dict(OPTIONS, reserve=3)),
            tmp_path,
        )
    assert not (tmp_path / "actions.jsonl").exists()
