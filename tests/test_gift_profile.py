"""Visitor selection, preview consent and no re-send on incomplete evidence."""

from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from msa import gifting, jobs, warrant
from msa.flow import Manual
from msa.ledger import Ledger
from msa.screens import BASE
from msa.vision import Hit, View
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


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("missing", ["gain", "trust", "gift_limit", "gift_amount", "gift_mark"])
def test_single_gift_retains_preview_through_a_gap_and_card_drift(legacy, missing):
    first = bag(GUEST, selected=True)
    preview = gifting.selected(first, 1)[0]
    if legacy:
        preview.pop("gain")
    gap = replace(first, hits=[h for h in first.hits if h.icon != missing])
    moved = replace(first, gift_origin=126, hits=[
        replace(h, box=(h.box[0] + 3, *h.box[1:])) if h.icon == "gift_mark" or h.text == "赠送" else h
        for h in first.hits
    ])
    dev = Replay(first, gap, first, moved)
    before, point = gifting._single_selection(client(dev), 1, "", GUEST, preview)
    assert before == preview and point == (1110, 663)
    assert not dev.inputs


@pytest.mark.parametrize("change", ["gain", "gift_amount", "gift_limit", "trust", "gift_mark"])
def test_single_gift_partial_read_with_changed_terms_stops_before_a_clean_pair(change):
    first = bag(GUEST, selected=True)
    values = {"gain": "+100", "gift_amount": "1/2", "gift_limit": "1", "trust": "50/500"}
    conflict = replace(first, hits=[
        replace(h, text=values[change]) if h.icon == change and change in values else
        replace(h, box=(h.box[0] + 79, *h.box[1:])) if h.icon == change else h
        for h in first.hits if h.text != "示例礼物"
    ])
    dev = Replay(first, conflict, first, first)
    with pytest.raises(Manual):
        gifting._single_selection(client(dev), 1, "", GUEST, None)
    assert not dev.inputs


def test_sliding_gift_title_and_overlapping_numbers_use_their_own_regions():
    view = bag(OTHER, selected=True)
    view.hits = [h for h in view.hits if not h.icon and h.text != "示例礼物"]
    view.hits.extend([hit("兔奶糖", 270, 398), hit("+100340/2500", 1114, 232)])
    image = Image.new("RGB", BASE)
    draw = ImageDraw.Draw(image)
    draw.point([(149, 554), (149, 569), (138, 562), (160, 562)], "white")
    crops = {
        (190, 382, 240, 31): "大耳兔奶糖",
        (1094, 454, 26, 40): "3",
        (1099, 217, 80, 30): "340/2500",
        (1068, 219, 43, 28): "+1003",
        (1060, 219, 44, 28): "+100",
        (123, 594, 33, 22): "1/2",
    }
    gifting.add_fields(view, image, lambda rect: crops.get(rect, ""))
    info = gifting._selection_state(view)
    assert (info["item"], info["gain"], info["trust"]) == ("大耳兔奶糖", 100, "340/2500")
    assert info["picks"] == [{"card": 1, "slot": 123, "count": 1, "have": 2}]


def test_shifted_gain_reads_left_crop_and_keeps_the_exact_item():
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
        (118, 590, 41, 25): "1/1",
    }
    gifting.add_fields(view, image, lambda rect: crops.get(rect, ""))
    before, _ = gifting.selected(view)
    assert before["item"] == "自律机械猫咪玩偶"
    assert before["trust"] == "300/500" and before["have"] == 1
    assert before["person"] == OTHER and before["cost"] == 1


@pytest.mark.parametrize(("title", "expected"), [
    ("《科学前沿（合订本）", "科学前沿（合订本）"),
    ("《科学前沿(合订本)》", "科学前沿（合订本）"),
    ("科学前沿（合订本）》", "科学前沿（合订本）"),
    ("「No.７-A · 星图」", "No.7-A · 星图"),
    ('“Luna & Co. 24/7”', "Luna & Co. 24/7"),
    ("貓之手", "猫之手"),
    ("1984", "1984"),
])
def test_android_gift_title_is_stable_across_ocr_frames(title, expected):
    view = bag("厄什栗", selected=True)
    view.hits = [h for h in view.hits if h.text != "示例礼物"]
    view.hits += [hit(title, 283, 398), icon("gift_pick", 138, 602, "1/3")]
    assert gifting._selection_state(view)["item"] == expected
    assert gifting.selected(view)[0]["item"] == expected


@pytest.mark.parametrize("titles", [("礼物甲", "礼物乙"), ("赠送",), ("+200",), ("2/3",), ("…",)])
def test_android_gift_title_rejects_ambiguous_or_unrelated_ui(titles):
    view = bag(GUEST, selected=True)
    view.hits = [h for h in view.hits if h.text != "示例礼物"]
    view.hits.extend(hit(title, 283, 398) for title in titles)
    view.hits += [icon("gift_pick", 138, 602, "1/3"), hit("其他区域的标题", 630, 398)]
    assert gifting._selection_state(view) is None
    with pytest.raises(Manual):
        gifting.selected(view)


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


@pytest.mark.parametrize("case", ["gap", "motion", "dialog", "changed"])
def test_android_dialogue_reacquires_the_latest_option_after_a_gap(case):
    home = [icon("home_anchor", 1137, 49), icon("menu", 1188, 47)]

    def ready(x):
        return View(BASE, [*home, hit("互动", 721, 347), hit("对话", x, 410)])

    observed = [ready(721), ready(721), View(BASE, home)]
    if case == "motion":
        observed += [ready(x) for x in (742, 730, 742, 730)]
    else:
        if case == "dialog":
            blocked = ready(739)
            blocked.hits.append(hit("确定", 640, 395))
            observed.append(blocked)
        if case == "changed":
            observed.append(profile(GUEST))
        observed += [ready(739), ready(742)]
    dev = Replay(*([visit(OTHER)] * 3 + observed + [talk(OTHER)] * 3 + [bag(OTHER)]))
    if case == "gap":
        screen, name = gifting._open_bag(client(dev), OTHER)
        assert screen.scene == "gift_bag" and name == OTHER
        assert dev.inputs == [(782, 442), (742, 410), (886, 383)]
    else:
        with pytest.raises(Manual):
            gifting._open_bag(client(dev), OTHER)
        assert dev.inputs == [(782, 442)]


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
        {"count": 0},
        {"count": 4},
        {"rarity": "blue"},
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


def test_doorstep_requires_both_names_and_no_purchase():
    assert gifting.visitor_prompt(visit("法索")) == "法索"
    assert doorstep("尔阁", "尔阁").scene == "gift_visit"
    assert not gifting.visitor_prompt(doorstep("尔阁", "法索"))
    bad = doorstep("尔阁", "尔阁")
    bad.hits.append(hit("消耗", 640, 295))
    assert not gifting.visitor_prompt(bad)


def test_skin_variants_are_grouped_and_ambiguous_matches_are_rejected(monkeypatch):
    import numpy as np

    from msa import gift_profile

    samples = np.array(gift_profile.PORTRAITS["法索"][0])
    assert gift_profile.portrait_name(samples) == "法索"
    second = np.full_like(samples, 15)
    monkeypatch.setitem(gift_profile.PORTRAITS, "法索", [samples, second, second])
    assert gift_profile.portrait_name(second) == "法索"
    monkeypatch.setitem(gift_profile.PORTRAITS, "尔阁", [second])
    assert not gift_profile.portrait_name(second)


def detective_identity():
    return View(BASE, [
        hit("角色身份", 153, 31), hit("玩家·侦探", 166, 54), hit("玩家", 285, 318),
        hit("查看手法", 310, 497), icon("profile_grid", 1186, 664), icon("close", 1185, 42),
    ])


@pytest.mark.parametrize("initial", [identity("法索"), detective_identity()])
@pytest.mark.parametrize("flicker", [False, True])
def test_character_menu_to_doorstep_and_bag(initial, flicker):
    d = Journey(False)
    menu = View(BASE, [icon("mail", 1019, 188), hit("角色", 396, 315)])
    if flicker:
        gap = View(BASE, [icon("mail", 1019, 188)])
        settling = View(BASE, [icon("mail", 1019, 188), hit("角色", 402, 315)])
        settled = View(BASE, [icon("mail", 1019, 188), hit("角色", 403, 315)])
        d.frames = [menu, menu, menu, gap, settling, settled]
    else:
        d.frames = [menu]
    d.routes = [
        ((403 if flicker else 396, 315), initial),
        ((1186, 664), roles(False)),
        ((364, 418), roles(True)),
        ((666, 160), identity("尔阁")),
        ((1007, 662), profile("尔阁")),
        ((732, 96), doorstep("尔阁", "尔阁")),
        ((782, 442), bag("尔阁")),
        ((123, 583), bag("尔阁", selected=True)),
    ]
    assert gifting.prepare(client(d), "尔阁") == "尔阁"
    assert not d.routes and (1107, 663) not in d.inputs


@pytest.mark.parametrize("change", ["missing", "duplicate", "overlay", "other_page"])
def test_character_menu_does_not_tap_an_unconfirmed_entry(change):
    menu = View(BASE, [icon("mail", 1019, 188), hit("角色", 396, 315)])
    changed = View(BASE, list(menu.hits))
    if change == "missing":
        changed.hits.pop()
    elif change == "duplicate":
        changed.hits.append(hit("角色", 397, 315))
    elif change == "overlay":
        changed.hits.append(hit("确认", 750, 450))
    else:
        changed = identity("法索")
    frames = [changed] * (5 if change == "missing" else 1)
    d = Replay(menu, menu, menu, *frames, menu, menu)
    with pytest.raises(Manual):
        gifting.prepare(client(d), "尔阁")
    assert not d.inputs


@pytest.mark.parametrize("requested", ["", GUEST])
def test_role_list_can_verify_selected_skin_without_a_matching_portrait(requested):
    d = Journey(False)
    d.frames = [roles(True)]
    d.routes = [
        ((666, 160), identity(GUEST)),
        ((1007, 662), profile(GUEST)),
        ((732, 96), visit(GUEST)),
        ((782, 442), bag(GUEST)),
        ((123, 583), bag(GUEST, selected=True)),
    ]
    assert gifting.prepare(client(d), requested) == GUEST
    assert not d.routes and (1107, 663) not in d.inputs


def test_current_role_from_profile_grid_keeps_the_confirmed_name():
    d = Journey(False)
    d.frames = [grid(True)]
    d.routes = [((1186, 41), profile(GUEST)), ((732, 96), visit(OTHER))]
    with pytest.raises(Manual, match="角色与预览不符"):
        gifting.prepare(client(d), "")
    assert d.inputs == [(1186, 41), (732, 96)]


@pytest.mark.parametrize("subtitle,second,expected", [
    ("厄什慄", "厄什栗", "厄什栗"),
    ("法索", "厄什栗", ""),
    ("厄什慄", "法索", ""),
])
def test_profile_name_repair_requires_corresponding_text_and_crops(subtitle, second, expected):
    from msa import gift_profile

    view = profile("厄什栗")
    view.hits[1:3] = [
        Hit("厄什栗", (123, 44, 60, 20), .91),
        Hit(subtitle, (279, 143, 100, 40), .88),
        hit("LV.6解锁厄什栗的肖像-", 306, 236),
    ]
    crops = {(120, 42, 68, 25): "厄什栗", (118, 42, 75, 26): second}
    gift_profile.enrich(view, Image.new("RGB", BASE), lambda box: crops.get(box, ""))
    assert gift_profile.name(view) == expected


@pytest.mark.parametrize("body,second,accepted", [
    ("厄什栗", "厄什栗", True),
    ("厄什慄", "厄什栗", True),
    ("厄什栗", "", False),
    ("厄什栗", "法索", False),
    ("法索", "厄什栗", False),
])
def test_android_profile_after_portrait_unlock(body, second, accepted):
    from msa import gift_profile

    view = profile("厄什栗")
    view.hits[1:3] = [
        hit("厄什栗", 153, 54, .91), hit(body, 329, 163, .84),
        hit("LV.8解锁银城漫步的游览地点", 322, 236),
    ]
    crops = {
        (120, 42, 68, 25): "厄什栗", (118, 42, 75, 26): "厄什栗",
        (281, 141, 104, 45): "厄什栗", (281, 145, 104, 38): second,
    }
    gift_profile.enrich(view, Image.new("RGB", BASE), lambda box: crops.get(box, ""))
    assert gift_profile.name(view) == ("厄什栗" if accepted else "")
    assert bool(gift_profile.matching_body(view, "厄什栗")) is accepted


def test_android_profile_rechecks_both_labels_after_blurred_frame():
    weak = profile(GUEST)
    weak.hits[2] = hit(GUEST, 329, 163, .83)
    d = Journey(False)
    d.frames = [profile(GUEST), profile(GUEST), weak, profile(GUEST), profile(GUEST)]
    d.routes = [((732, 96), visit(OTHER))]
    with pytest.raises(Manual, match="角色与预览不符"):
        gifting.prepare(client(d), "")
    assert d.inputs == [(732, 96)]


@pytest.mark.parametrize("recovers", [True, False])
def test_android_profile_waits_for_unique_gift_control(recovers):
    good = profile(GUEST)
    weak = profile(GUEST)
    weak.hits[4] = hit("赠礼", 732, 96, .90)
    ambiguous = profile(GUEST)
    ambiguous.hits.append(hit("赠礼", 748, 97))
    assert weak.scene == ambiguous.scene == "profile_gift"
    d = Journey(False)
    d.frames = [good, weak, good, ambiguous, good, good] if recovers else [good, ambiguous]
    d.routes = [((732, 96), bag(GUEST))] if recovers else []
    if recovers:
        assert gifting.prepare(client(d), GUEST, select=False) == GUEST
        assert d.inputs == [(732, 96)] and d.now >= 1.2
    else:
        with pytest.raises(Manual, match="未连续确认"):
            gifting.prepare(client(d), GUEST, select=False)
        assert not d.inputs


def test_detective_identity_raises_no_companion():
    from msa import gift_profile

    d = Journey(False)
    d.frames = [detective_identity()]
    with pytest.raises(gift_profile.NoCompanion, match="侦探"):
        gifting.prepare(client(d), "", select=False)
    assert not d.inputs


def test_current_role_needs_a_unique_selection():
    view = roles(True)
    view.hits.append(icon("profile_selected", 124, 142))
    d = Replay(view)
    with pytest.raises(Manual, match="选框"):
        gifting.prepare(client(d), "")
    assert not d.inputs


def test_mismatched_identity_after_selection_stops_before_companion():
    d = Journey(False)
    d.frames = [roles(True)]
    d.routes = [((666, 160), identity("法索"))]
    with pytest.raises(Manual):
        gifting.prepare(client(d), "尔阁")
    assert d.inputs == [(666, 160)]


@pytest.mark.parametrize("who", ["摩戈", "库拉蒂", "雷可司", "汀思黎", "馨西亚二世"])
def test_preview_portraits_can_move_to_another_row_in_the_owned_roster(who):
    from msa import gift_profile

    view = View(BASE, [hit("角色列表", 116, 30), hit("等级", 152, 662)])
    image = Image.new("RGB", BASE)
    draw = ImageDraw.Draw(image)
    for (dx, dy), color in zip(
        gift_profile.SAMPLES, gift_profile.PORTRAITS[who][0], strict=True
    ):
        x, y = 484 + dx, 418 + dy
        draw.rectangle((x - 5, y - 5, x + 4, y + 4), fill=tuple(color))
    gift_profile.enrich(view, image, lambda _: "")
    candidates = [(h.text, h.point) for h in view.hits if h.icon == "profile_candidate"]
    assert candidates == [(who, (484, 418))]


def test_preview_panel_cannot_open_companion():
    from msa import gift_profile

    view = View(
        BASE,
        [
            hit("角色预览", 153, 31),
            hit("角色身份", 161, 54),
            hit("摩戈", 284, 317),
            hit("查看手法", 310, 497),
        ],
    )
    assert not gift_profile.identity(view)
    assert view.scene != "gift_identity"


def test_android_bag_normalizes_zero_quota_and_widens_trust():
    view = bag(GUEST, after=True)
    view.hits = [
        h
        for h in view.hits
        if h.icon not in ("gift_limit", "trust", "gain") and h.text != GUEST
    ]
    reads = {
        (1094, 454, 26, 40): "O",
        (1110, 218, 51, 28): "30/2000",
        (1099, 217, 80, 30): "730/2000",
        (1100, 218, 78, 28): "730/2000",
    }
    gifting.add_fields(view, Image.new("RGB", BASE), lambda rect: reads.get(rect, ""))
    assert gifting.icon(view, "gift_limit") == "0"
    assert gifting.icon(view, "trust") == "730/2000"
    assert gifting.person(view) == GUEST

    # A readable but truncated value is replaced by the full-width crop.
    full = bag(GUEST, after=True)
    full.hits = [
        h for h in full.hits if h.icon not in ("gift_limit", "trust", "gain")
    ]
    full_reads = {
        (1094, 454, 26, 40): "0",
        (1110, 218, 51, 28): "185/120",
        (1099, 217, 80, 30): "985/1200",
        (1100, 218, 78, 28): "985/1200",
    }
    gifting.add_fields(full, Image.new("RGB", BASE), lambda rect: full_reads.get(rect, ""))
    assert gifting.icon(full, "trust") == "985/1200"

    dropped = bag(GUEST, after=True)
    dropped.hits = [h for h in dropped.hits if h.icon != "gift_limit"]
    alt = {
        (1093, 453, 28, 42): "O",
        (1092, 452, 30, 44): "O",
    }
    gifting.add_fields(
        dropped, Image.new("RGB", BASE), lambda rect: alt.get(rect, "")
    )
    assert gifting.icon(dropped, "gift_limit") == "0"


@pytest.mark.parametrize("source", ["limit_page", "limit_crop", "pick_page", "pick_crop", "same"])
def test_android_selected_card_reconciles_quota_and_quantity(source):
    view = bag(GUEST, selected=True)
    view.hits = [h for h in view.hits if h.icon not in {
        "gift_mark", "gift_amount", "gift_pick", "gift_limit"
    }]
    view.hits += [
        hit("３" if source == "limit_page" else "２", 1109, 472),
        hit("２／３" if source == "pick_page" else "１／３", 140, 601),
        hit("2/10", 217, 602),  # The neighboring card is not selected.
    ]
    image = Image.new("RGB", BASE)
    ImageDraw.Draw(image).point([(149, 554), (149, 569), (138, 562), (160, 562)], "white")
    crops = {
        (1094, 454, 26, 40): "2",
        (1093, 453, 28, 42): "3" if source == "limit_crop" else "２",
        (118, 590, 41, 25): "1/3",
        (123, 594, 33, 22): "1/13" if source == "pick_crop" else "１／３",
    }
    gifting.add_fields(view, image, lambda rect: crops.get(rect, ""))
    if source == "same":
        assert gifting._selection_state(view)["total"] == 1
        assert gifting.selected(view, 1)[0]["have"] == 3
    else:
        with pytest.raises(Manual, match="冲突"):
            gifting._selection_state(view)
        with pytest.raises(Manual, match="冲突"):
            gifting.selected(view, 1)


@pytest.mark.parametrize("gain_crop", [(1068, 219, 43, 28), (1060, 219, 44, 28)])
def test_android_bag_reads_multiple_selected_quantities(gain_crop):
    view = bag(GUEST, selected=True)
    view.hits = [
        h
        for h in view.hits
        if h.icon not in (
            "gift_mark", "gift_amount", "gain", "gift_pick", "gift_limit", "trust"
        )
    ]
    image = Image.new("RGB", BASE)
    draw = ImageDraw.Draw(image)
    for x in (90, 169):
        draw.point(
            [(x + 59, 554), (x + 59, 569), (x + 48, 562), (x + 70, 562)],
            fill="white",
        )
        draw.point((x + 59, 562), fill="black")
    reads = {
        (1094, 454, 26, 40): "3",
        (1110, 218, 51, 28): "385/800",
        gain_crop: "+1400",
        (118, 590, 41, 25): "1/1",
        (197, 590, 41, 25): "2/9",
    }
    gifting.add_fields(view, image, lambda rect: reads.get(rect, ""))
    picks = [(h.text, h.point) for h in view.hits if h.icon == "gift_pick"]
    assert picks == [("1/1", (138, 602)), ("2/9", (217, 602))]
    assert gifting.icon(view, "gift_amount") == ""
    state = gifting._selection_state(view)
    assert state["total"] == 3
    assert state["picks"] == [
        {"card": 1, "slot": 123, "count": 1, "have": 1},
        {"card": 2, "slot": 202, "count": 2, "have": 9},
    ]


def test_android_bag_recovers_recipient_from_label_crops():
    view = bag(GUEST)
    view.hits = [
        h for h in view.hits if h.text != GUEST and "今日可接受" not in h.text
    ]
    reads = {
        (1045, 424, 150, 36): GUEST + "今日可接受",
        (1046, 425, 148, 34): GUEST + "今日可接受",
    }
    gifting.add_fields(view, Image.new("RGB", BASE), lambda rect: reads.get(rect, ""))
    assert gifting.person(view) == GUEST
    assert gifting.candidate(view)[0] == GUEST


@pytest.mark.parametrize("conflict", [hit(OTHER, 974, 180), hit(OTHER + "今日可接受", 1118, 440)])
def test_android_conflicting_names_are_not_treated_as_blurred(conflict):
    for selected, read in ((False, gifting.candidate), (True, gifting.selected)):
        view = bag(GUEST, selected=selected)
        view.hits.append(conflict)
        assert not gifting.visitor(view)
        with pytest.raises(Manual):
            read(view)


@pytest.mark.parametrize("label", ["厄什栗今日可接受", "古科今日可接受", ""])
def test_android_fading_acceptance_label_must_match_clear_name(label):
    view = bag("厄什栗", selected=True)
    view.hits = [h for h in view.hits if "今日可接受" not in h.text]
    view.hits.append(Hit(label, (1045, 424, 150, 36), .8968))
    if label == "厄什栗今日可接受":
        assert gifting.selected(view)[0]["person"] == "厄什栗"
    else:
        with pytest.raises(Manual):
            gifting.selected(view)


def test_android_selected_uses_accept_label_when_name_is_blurred():
    for view, read in (
        (bag(GUEST), gifting.candidate),
        (bag(GUEST, selected=True), gifting.selected),
    ):
        hits = [
            h
            for h in view.hits
            if not (
                h.text == GUEST
                and abs(h.point[0] - 974) <= 85
                and abs(h.point[1] - 180) <= 16
            )
        ]
        blurred = View(BASE, hits)
        assert blurred.scene == view.scene
        result = read(blurred)
        assert (result[0] if isinstance(result[0], str) else result[0]["person"]) == GUEST


def test_android_doorstep_talk_menu_is_recognized():
    from msa import entry

    view = View(
        BASE,
        [
            hit("汀思黎", 945, 181),
            hit("赠送礼物", 891, 414),
            hit("离开", 874, 476),
            hit("默契等级", 1136, 127),
        ],
    )
    assert view.scene == "gift_talk"
    assert gifting.person(view) == "汀思黎"
    controls = gifting.talk_controls(view)
    assert controls[0].point == (891, 414)
    assert entry.exit_point(view) == (874, 476)


def test_android_office_accepts_icon_joined_dialogue_caption(tmp_path):
    home = [icon("home_anchor", 1137, 49), icon("menu", 1188, 47)]
    ready = View(
        BASE,
        [
            *home,
            hit("百动", 742, 347, 0.64),
            hit("回对话", 722, 410, 0.81),
        ],
    )
    routes = [
        ((782, 442), [ready]),
        ((722, 410), [talk(OTHER)]),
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


def test_role_selection_waits_for_moving_highlight_animation():
    from msa import gift_profile

    blank = View(
        BASE,
        [
            hit("角色列表", 116, 30),
            hit("等级", 152, 662),
            icon("profile_candidate", 364, 418, "尔阁"),
            icon("profile_candidate", 364, 556, "法索"),
            icon("close", 1185, 42),
        ],
    )

    class Animated(Replay):
        def tap(self, x, y):
            self.inputs.append((x, y))
            if (x, y) == (364, 418):
                self.frames = [roles(False), blank, roles(True)]
            elif (x, y) == (666, 160):
                self.frames = [identity("尔阁")]
            elif (x, y) == (1007, 662):
                self.frames = [profile("尔阁")]

    d = Animated(roles(False))
    result = gift_profile.open_profile(client(d), roles(False), "尔阁")
    assert result.scene == "profile_gift"
    assert d.inputs == [
        (364, 418), (666, 160), (1007, 662)
    ]


def test_android_profile_tolerates_a_transiently_unlabelled_frame():
    flicker = View(BASE, [hit(GUEST, 353, 162), hit("默契等级", 599, 123)])
    d = Journey(False)
    d.frames = [profile(GUEST), profile(GUEST), flicker, profile(GUEST), profile(GUEST)]
    d.routes = [((732, 96), visit(OTHER))]
    with pytest.raises(Manual, match="角色与预览不符"):
        gifting.prepare(client(d), "")
    assert d.inputs == [(732, 96)]


def test_unwind_retries_a_transiently_lost_exit_control():
    from msa import entry

    view = profile(GUEST)
    view.hits.append(icon("close", 1185, 42))
    flicker = View(BASE, [icon("close", 1185, 42)])
    home = View(BASE, [icon("mail", 1019, 188), hit("角色", 396, 315)])
    shifted = profile(GUEST)
    shifted.hits.append(icon("close", 1188, 44))
    d = Replay(flicker, view, shifted, home)
    r = client(d)
    assert entry.unwind(r, view).scene == "home"
    assert d.inputs == [(1188, 44)]


def test_daily_handoff_failure_does_not_mask_the_original_error():
    from msa.states import State

    runner = client(Replay(bag(GUEST)))
    runner.task = "gift"
    runner.last_state = State("gift_bag", "赠礼", "ready")

    class Session:
        error = None
        cleared = 0

        def clear_error(self):
            self.error = None
            self.cleared += 1

    session = Session()
    runner.pipeline_navigation = (session, None)

    def failed_return(screen=None):
        session.error = Manual("页面或返回按钮已变化，未点击")
        raise session.error

    runner.return_home = failed_return
    assert runner._daily_handoff() is False
    assert session.error is None and session.cleared == 1


def test_android_scrolled_gift_strip_uses_visible_card_centres_for_selection_and_counts():
    image = Image.new("RGB", BASE)
    draw = ImageDraw.Draw(image)
    purple = (140, 110, 240)
    draw.line((61, 613, 89, 613), purple)  # Leftmost card is clipped.
    for x in (107, 186, 265):
        draw.rectangle((x, 613, x + 62, 614), fill=purple)
    initial = bag(GUEST)
    gifting.add_fields(initial, image, lambda _: "")
    plan, point = gifting._batch_plan(initial, 0, "purple", count=1)
    assert plan["origin"] == 137 and point == (137, 583)
    assert plan["order"] == [1, 2, 3]
    view = bag(GUEST, selected=True)
    view.hits = [h for h in view.hits if h.icon not in ("gift_mark", "gift_amount")]
    draw.point([(163, 554), (163, 569), (152, 562), (174, 562)], fill="white")
    gifting.add_fields(view, image, lambda rect: "1/3" if rect == (132, 590, 41, 25) else "")
    assert gifting._selection_state(view)["picks"] == [{"card": 1, "slot": 137, "count": 1, "have": 3}]


def test_rarity_preference_and_count_control_selection():
    view = bag(GUEST)
    view.hits = [h for h in view.hits if h.icon != "gift_choice"]
    image = Image.new("RGB", BASE)
    draw = ImageDraw.Draw(image)
    # Slot 1 (x=90): gold with heart; Slot 2 (x=169): purple without heart; Slot 3 (x=248): purple with heart.
    draw.point([(115, 613), (129, 614)], (251, 208, 93))
    draw.point([(104, 565), (112, 568), (111, 575)], (255, 112, 112))
    draw.point([(194, 613), (208, 614)], (140, 110, 240))
    draw.point([(273, 613), (287, 614)], (140, 110, 240))
    draw.point([(262, 565), (270, 568), (269, 575)], (255, 112, 112))
    gifting.add_fields(view, image, lambda _: "")

    # Prefer purple: loved purple (slot 3) -> normal purple (slot 2) -> loved gold (slot 1).
    assert gifting.candidate(view, 0, "purple")[1] == (281, 583)
    plan_purple, _ = gifting._batch_plan(view, 0, "purple", count=2)
    assert plan_purple["order"] == [3, 2, 1] and plan_purple["want"] == 2

    # Prefer gold: loved gold (slot 1) -> loved purple (slot 3) -> normal purple (slot 2).
    assert gifting.candidate(view, 0, "gold")[1] == (123, 583)
    plan_gold, _ = gifting._batch_plan(view, 0, "gold", count=1)
    assert plan_gold["order"] == [1, 3, 2] and plan_gold["want"] == 1
