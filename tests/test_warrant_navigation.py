"""Warrant reading, activity links and navigation without claiming."""


import pytest
from PIL import Image, ImageDraw

from msa import mission, warrant
from msa.flow import Manual, TaskOptions, plan
from msa.states import identify
from msa.vision import Hit, View
from tests.msa_replay import Replay, configured, hit, page, warrant_frame


def test_warrant_read_only_with_rewards_and_links_visible():
    replay = Replay(warrant_frame())
    r = configured(replay, {"warrant_tabs": ["day"]})
    assert r.run(["warrant"]) == "done"
    assert not replay.inputs
    (result,) = [data for kind, data in replay.events if kind == "warrant"]
    assert result["tabs"] == [] and result["items"] == [] and result["offer"]
    assert r.last_state.label == "侦探行令 · 当日纪事"
    for key in ("sign_take", "mail_all", "start", "dismiss", "purchase", "close"):
        with pytest.raises(Manual):
            r.press(warrant_frame(), key, key)
    assert not replay.inputs


@pytest.mark.parametrize("task", ["enter", "warrant"])
def test_warrant_closes_when_verified_templates_alternate(task):
    first, second = warrant_frame("season"), warrant_frame("season")
    common = Hit("内页 · 关闭", (1179, 36, 12, 12), 0.99, "close")
    specific = Hit("侦探行令 · 关闭", (1179, 35, 12, 12), 0.93, "warrant_close")
    first.hits.extend([common, specific])
    second.hits.append(common)
    replay = Replay(second, page("邮件", "城中大事"))
    runner = configured(replay)
    runner.task = task
    runner.return_home(first)
    assert replay.inputs == [(1185, 42)]
    first.hits.append(Hit("其他位置", (1168, 36, 12, 12), 0.95, "close"))
    assert not warrant.exit_button(first)
    second.hits.append(hit("确认", 750, 450))
    assert not warrant.exit_button(second)


def test_warrant_level_only_stays_in_book():
    replay = Replay(warrant_frame("", "行录"))
    assert configured(replay, {"warrant_tabs": []}).run(["warrant"]) == "done"
    (result,) = [data for kind, data in replay.events if kind == "warrant"]
    assert (result["level"], result["xp"], result["weekly"]) == (
        "5",
        "600/1000",
        "3600/12000",
    )
    assert result["remaining"] == "63天11小时"
    assert not replay.inputs and not result["tabs"] and not result["items"]
    assert plan(["battle", "warrant", "sign", "mail"]) == [
        "enter", "battle", "warrant", "sign", "mail",
    ]
    assert TaskOptions.parse({}).warrant_tabs == ("day", "week", "season")
    for bad in (["day", "day"], ["claim"], None, "week"):
        with pytest.raises(ValueError):
            TaskOptions.parse({"warrant_tabs": bad})


def test_warrant_guards_and_local_recognition():
    assert not warrant.page(page("侦探行令", "行录"))
    assert not page("侦探行令").single("warrant")
    f = warrant_frame("")
    f.hits = [h for h in f.hits if h.text not in ("0/5", "5", "剩余时间：63天11小时")]
    img = Image.new("RGB", f.size, "black")
    ImageDraw.Draw(img).rectangle((365, 372, 409, 387), fill="white")
    roi = {
        (168, 104, 46, 45): "5",
        (553, 405, 53, 24): "0/5",
        (154, 647, 169, 26): "剩余时间：63天11时",
    }
    warrant.enrich(f, img, lambda rect: roi.get(rect, ""))
    assert (
        warrant.metadata(f)["remaining"] == "63天11小时" and f.active_warrant == "week"
    )
    assert warrant.missions(f)[1].progress == "0/5"
    f.hits.append(hit("完成任务一—重案追踪", 616, 249))
    assert ("完成任务 · 重案追踪", 249) in warrant.anchors(f)
    f.hits.append(hit("行录", 143, 54))
    assert not warrant.page(f) and not warrant.missions(f)
    assert not warrant.ratio("2/1") and not warrant.ratio("0/0")


def test_warrant_stops_if_bulk_button_moves_before_click(tmp_path):
    from msa.pipeline import run_pipeline

    first = warrant_frame()
    first.hits.extend([
        Hit("侦探行令 · 关闭", (1179, 36, 12, 12), 0.99, "warrant_close"),
        hit("一键收取", 818, 664),
    ])
    moved = warrant_frame()
    moved.hits.extend([
        Hit("侦探行令 · 关闭", (1179, 36, 12, 12), 0.99, "warrant_close"),
        hit("一键收取", 845, 664),
    ])
    replay = Replay(first, first, moved)
    r = configured(replay, {"warrant_tabs": list(warrant.TABS), "claim_warrant": True})
    r.serial = "test"
    assert run_pipeline(r, {"op": "run", "tasks": ["warrant"]}, root=tmp_path) == "manual"
    assert not replay.inputs and not any(k == "warrant" for k, _ in replay.events)


LEISURE_REQUEST = {"name": "累计消耗5点空闲行程", "tab": "week", "progress": "0/5"}


@pytest.mark.parametrize(
    "change",
    ["reward", "shift", "other_tab", "meter", "disabled", "duplicate", "wrong_screen"],
)
def test_locate_stops_without_tapping_on_row_changes(change):
    view = warrant_frame("week")
    fresh = warrant_frame("week")
    if change == "reward":
        fresh.hits.append(hit("领取", 1054, 389))
    if change == "shift":
        fresh.hits = [
            hit("前往", 1054, 398) if h.text == "前往" else h for h in fresh.hits
        ]
    if change == "other_tab":
        fresh.active_warrant = "day"
    if change == "meter":
        fresh.hits = [
            hit("1/5", 581, 417) if h.text == "0/5" else h for h in fresh.hits
        ]
    if change == "disabled":
        fresh.hits = [h for h in fresh.hits if h.text != "前往"]
    if change == "duplicate":
        fresh.hits.append(hit("前往", 1055, 389))
    if change == "wrong_screen":
        fresh = page("是否购买")
    replay = Replay(view, view, fresh)
    with pytest.raises(Manual):
        mission.locate(configured(replay), LEISURE_REQUEST)
    assert replay.inputs == []


def test_locate_never_retries_after_navigation_and_rejects_other_requests():
    log = warrant_frame("week")
    weak = warrant_frame("week")
    weak.hits = [h for h in weak.hits if h.text != "前往"]
    replay = Replay(log, log, weak, log, log, page("未识别的结果"))
    with pytest.raises(Manual):
        mission.locate(configured(replay), LEISURE_REQUEST)
    assert replay.inputs == [(1054, 389)]
    for invalid in (
        {"progress": "5/5"},
        {"progress": "1/10"},
        {"tab": "season"},
        {"name": "购买等级"},
        {"x": 1030},
        {"name": "累计登录游戏5天"},
    ):
        untouched = Replay(log)
        with pytest.raises(ValueError):
            mission.locate(configured(untouched), {**LEISURE_REQUEST, **invalid})
        assert not untouched.inputs


def test_gift_title_must_be_confirmed_by_ocr():
    w = warrant_frame("week")
    w.hits.append(hit("赠送任意色5次礼物", 583, 346))
    img = Image.new("RGB", w.size, "black")
    ImageDraw.Draw(img).rectangle((365, 372, 409, 387), fill="white")
    warrant.enrich(w, img, lambda box: "赠送任意角色6次礼物")
    assert not any("角色" in m.text for m in w.hits)
    warrant.enrich(w, img, lambda box: "赠送任意角色5次礼物")
    assert ("赠送任意角色5次礼物", 346) in warrant.anchors(w)


@pytest.mark.parametrize(
    "title,key", [("咖啡工坊", "coffee_map"), ("红藤秘弈", "cards_map")]
)
def test_activity_location_does_not_use_quick_travel(title, key):
    view = View(
        (1280, 720),
        [
            hit("相关活动地点", 123, 128),
            hit(title, 140, 225),
            hit("快速移动", 996, 663),
            hit("奖励预览", 840, 507),
        ],
    )
    assert view.scene == key
    log = warrant_frame("season")
    name = "通关5次" + title
    log.hits = [
        hit(name, 590, 369) if h.text == LEISURE_REQUEST["name"] else h for h in log.hits
    ]
    replay = Replay(log, log, log, view)
    assert (
        mission.locate(
            configured(replay), {"name": name, "tab": "season", "progress": "0/5"}
        )
        == "done"
    )
    assert replay.inputs == [(1054, 389)]
    view.hits.pop()
    assert view.scene != key


def test_other_mission_destinations():
    city = View(
        (1280, 720),
        [
            hit("万能事务", 640, 324),
            hit("内幕交换", 1007, 402),
            hit("知名度", 639, 664),
            hit("300/300", 1026, 40),
        ],
    )
    assert identify(city).amount == "空闲行程 300/300"
    profile = View(
        (1280, 720),
        [hit("侧写", 139, 31), hit("默契等级", 600, 122), hit("赠礼", 732, 96)],
    )
    assert identify(profile).key == "profile_gift"
    assert not mission.scene(
        page("城中动向", "侧写", "赠礼")
    )
    assert len(mission.GUIDES) == 14
    assert {g.get("Route") for g in mission.GUIDES if g.get("Route")} == set(
        mission.DESTINATIONS
    )
