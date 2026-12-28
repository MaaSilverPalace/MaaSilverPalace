"""Visitor identity, profile entry, locked stories and single-send consent."""

import pytest
from PIL import Image, ImageDraw

from msa import gifting, jobs
from msa.flow import Manual
from msa.ledger import Ledger
from msa.screens import BASE
from msa.vision import Hit, View
from tests.gift_replay import (
    GUEST,
    OPTIONS,
    OTHER,
    PREVIEW,
    Journey,
    bag,
    client,
    detective_identity,
    doorstep,
    grid,
    identity,
    locked,
    profile,
    roles,
    talk,
    visit,
)
from tests.msa_replay import Replay, hit
from tests.test_level_rewards import book_view, icon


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
        observed += [ready(734), ready(742)]
    shifted = talk(OTHER)
    shifted.hits[1] = hit("赠送礼物", 894, 383)
    dev = Replay(*([visit(OTHER)] * 3 + observed + [talk(OTHER), talk(OTHER), shifted, bag(OTHER)]))
    if case == "gap":
        screen, name = gifting._open_bag(client(dev), OTHER)
        assert screen.scene == "gift_bag" and name == OTHER
        assert dev.inputs == [(782, 442), (742, 410), (894, 383)]
    else:
        with pytest.raises(Manual):
            gifting._open_bag(client(dev), OTHER)
        assert dev.inputs == [(782, 442)]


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


@pytest.mark.parametrize("initial", [identity("法索"), detective_identity()])
@pytest.mark.parametrize("flicker", [False, True])
def test_character_menu_to_doorstep_and_bag(initial, flicker):
    d = Journey(False)
    menu = View(BASE, [icon("mail", 1019, 188), hit("角色", 396, 315)])
    if flicker:
        gap = View(BASE, [icon("mail", 1019, 188)])
        settling = View(BASE, [icon("mail", 1019, 188), hit("角色", 395, 315)])
        settled = View(BASE, [icon("mail", 1019, 188), hit("角色", 403, 315)])
        d.frames = [menu, menu, menu, gap, settling, settled, gap]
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
