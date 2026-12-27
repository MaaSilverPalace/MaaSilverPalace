"""Android event cards, inbox, estate evidence and daily queue handoff."""


import pytest
from PIL import Image, ImageDraw

from msa import combat, practice, vision
from msa.states import identify
from msa.vision import Hit, View, Vision, save_icon
from tests.msa_replay import (
    DailyCrash,
    Replay,
    activity,
    android_mailbox,
    configured,
    hit,
    mail_menu,
    page,
)


@pytest.mark.parametrize(
    "event,x,y", [("十四日推演", 1065, 385), ("开幕签到", 696, 629)]
)
def test_pending_sign_beats_historical_and_future_cards(event, x, y):
    live = activity(event, "已领取", "明日可领")
    live.hits.append(hit("待领取", x, y))
    assert live.sign_status == "available" and live.single("sign_take").point == (x, y)
    done = activity(event, "已领取", "明日可领")
    done.hits.append(hit("已领取", x, y))
    award = View(
        (1280, 720), [hit("已获得", 640, 194), hit("点击空白区域关闭", 640, 664)]
    )
    show = View(
        (1280, 720),
        [
            hit("馨西亚二世", 187, 278),
            hit("千金", 128, 252),
            hit("证人", 134, 344),
            hit("点击空白处继续", 646, 654),
        ],
    )
    extra = [show, show] if event == "十四日推演" else []
    replay = Replay(live, *extra, award, award, done)
    runner = configured(replay)
    runner.task = "sign"
    assert runner.claim(live, "sign_take", "今日签到", "sign_done")[0] == "done"
    assert replay.inputs == [(x, y)] + ([(646, 654)] if extra else []) + [(640, 664)]
    live.hits.append(hit("待领取", x + 90, y))
    assert live.sign_status == "ambiguous"
    live.hits.pop()
    live.hits.append(hit("付费补签", 710, 570))
    assert live.sign_status == "blocked"


def fortnight_week(second, labels):
    frame = activity("十四日推演")
    x, key = (631, "fortnight_prev") if second else (1220, "fortnight_next")
    frame.hits.append(Hit("翻页", (x - 15, 394, 30, 30), 1, key))
    short, long = (720, 858, 1065), (720, 858, 996, 1134)
    rows = (long, short) if second else (short, long)
    points = [(x, y) for y, cols in zip((385, 574), rows) for x in cols]
    frame.hits.extend(hit(t, *point) for t, point in zip(labels, points))
    return frame


@pytest.mark.parametrize("resume", [False, True])
def test_fortnight_future_week_allows_opening_and_resume(resume):
    first = fortnight_week(False, ["已领取"] * 5 + ["待签到"] * 2)
    first.hits.append(hit("明日可领", 970, 419))
    future = fortnight_week(True, ["待签到"] * 7)
    assert identify(future).mode == "ready"
    assert future.sign_status == "other_week" and not future.single("sign_take")
    a,b = (future,first) if resume else (first,future)
    opening = activity("开幕签到", "今日已领取")
    replay = Replay(a,a,a,a,b,b,b,opening)
    assert replay.run("sign") == "done"
    assert replay.inputs == [((631 if resume else 1220),409), (134,256)]
    assert replay.events[-1][1]["status"] == "empty"


def test_fortnight_future_week_alone_never_counts_as_a_claim():
    future = fortnight_week(True, ["待签到"] * 7)
    replay = Replay(future)
    assert replay.run("sign") == "manual"
    assert replay.inputs == [(631,409)]


def test_two_events_require_active_title_and_feedback():
    first = activity("十四日推演", "已领取", "明日可领")
    second = activity("开幕签到", "明日可领", "已领取")
    replay = Replay(first, first, first, first, first, activity(""), second)
    assert replay.run("sign") == "done"
    assert replay.inputs == [(134, 256)]
    assert replay.events[-1][1]["status"] == "empty"
    assert "十四日推演、开幕签到" in replay.events[-1][1]["message"]


def test_event_selector_never_accepts_previous_detail():
    first = activity("十四日推演", "已领取", "明日可领")
    replay = Replay(first)
    assert replay.run("sign") == "manual"
    assert replay.inputs == [(134, 256)]


@pytest.mark.parametrize("claim", [True, False])
def test_missing_selected_event_never_counts_as_all_checked(claim):
    one = activity("十四日推演", "已领取", "明日可领")
    one.hits = [h for h in one.hits if h.text != "开幕签到"]
    replay = Replay(one)
    mode = {"claim_sign": claim, "check_sign": not claim}
    assert configured(replay, mode).run(["sign"]) == "manual"
    assert not replay.inputs
    detail = replay.events[-1][1]["message"]
    assert "已核对十四日推演" in detail and "未确认开幕签到" in detail
    selected = Replay(one)
    assert (
        configured(selected, {"events": ["fortnight"], **mode}).run(
            ["sign"]
        )
        == "done"
    )
    assert not selected.inputs


@pytest.mark.parametrize("matching_card", [True, False])
def test_two_selected_event_rewards_must_return_to_each_original_card(matching_card):
    def card(name, x, y, claimed):
        frame = activity(name, "已领取", "明日可领")
        frame.hits.append(hit("已领取" if claimed else "待领取", x, y))
        return frame

    first = card("十四日推演", 1065, 385, False)
    first_done = card("十四日推演", 1065, 385, True)
    second = card("开幕签到", 696, 629, False)
    second_done = card("开幕签到", 696 if matching_card else 824, 629, True)
    award = View(
        (1280, 720), [hit("已获得", 640, 194), hit("点击空白区域关闭", 640, 664)]
    )
    replay = Replay(
        first,
        first,
        first,
        first,
        award,
        award,
        first_done,
        first_done,
        first_done,
        second,
        second,
        award,
        award,
        second_done,
    )
    assert replay.run("sign") == ("done" if matching_card else "manual")
    assert replay.inputs == [
        (1065, 385),
        (640, 664),
        (134, 256),
        (696, 629),
        (640, 664),
    ]
    if matching_card:
        assert "领取 2 项" in replay.events[-1][1]["message"]
        retry = Replay(first_done, first_done, first_done, first_done, second_done)
        assert retry.run("sign") == "done"
        assert retry.inputs == [(134, 256)]
        assert retry.events[-1][1]["status"] == "empty"


@pytest.mark.parametrize("confirmed", [True, False])
def test_crash_between_signs_restarts_only_after_confirmed_first_card(confirmed):
    first = activity("十四日推演", "已领取", "明日可领")
    first.hits.append(hit("待领取", 1065, 385))
    done = activity("十四日推演", "已领取", "明日可领")
    done.hits.append(hit("已领取", 1065, 385))
    award = View(
        (1280, 720), [hit("已获得", 640, 194), hit("点击空白区域关闭", 640, 664)]
    )
    other = activity("开幕签到", "今日已领取")
    # A restarted client could show a stale first card. Never send it twice.
    replay = DailyCrash(
        first,
        first,
        first,
        first,
        award,
        award,
        *([done] if confirmed else []),
        None,
        first,
        first,
        first,
        other,
    )
    r = configured(replay)
    result = r.run(["sign"])
    assert replay.launches == int(confirmed)
    assert result == ("done" if confirmed else "manual")
    assert replay.inputs == [(1065, 385), (640, 664)] + (
        [(134, 256)] if confirmed else []
    )
    if confirmed:
        assert "领取 1 项" in replay.events[-1][1]["message"]


def test_sign_waits_for_late_second_entry():
    one = activity("十四日推演", "今日已领取")
    one.hits = [h for h in one.hits if h.text != "开幕签到"]
    both = activity("十四日推演", "今日已领取")
    replay = Replay(one, one, one, one, both, both, activity("开幕签到", "今日已签到"))
    assert replay.run("sign") == "done"
    assert replay.inputs == [(134, 256)]
    assert "十四日推演、开幕签到" in replay.events[-1][1]["message"]


def test_no_unnamed_signin_or_unrelated_reward_as_evidence():
    unknown = Replay(page("每日签到", "今日签到", "累计登录"))
    assert unknown.run("sign") == "manual" and not unknown.inputs
    for last in (
        activity("十四日推演", "今日已领取"),
        activity("开幕签到", "今日可领"),
    ):
        card = activity("开幕签到", "今日可领")
        award = page("获得奖励", "点击空白处关闭")
        replay = Replay(card, card, card, card, award, award, last)
        assert configured(replay, {"events": ["opening"]}).run(["sign"]) == "manual"
        assert replay.inputs == [(700, 388), (610, 531)]


def test_event_claim_then_check_next():
    available = activity("十四日推演", "今日可领")
    done = activity("十四日推演", "已领取", "明日可领")
    opening = activity("开幕签到", "今日已签到")
    replay = Replay(
        available, available, available, available, done, done, done, opening
    )
    assert replay.run("sign") == "done"
    assert replay.inputs == [(700, 388), (134, 256)]
    assert replay.events[-1][1]["status"] == "done"


@pytest.mark.parametrize(
    "labels",
    [("可领取", "可领取"), ("可签到", "付费补签"), ("领取",), ("待签到",), ("已领取",)],
)
def test_never_claim_unclear_event(labels):
    replay = Replay(activity("十四日推演", *labels))
    assert replay.run("sign") == "manual"
    assert not replay.inputs


def test_mail_unread_badge_needs_both_folds_and_menu(tmp_path, monkeypatch):
    monkeypatch.setattr(vision, "USER", tmp_path)
    frame = Image.new("RGB", (1280, 720), "#18283E")
    ink = "#FFF5CC"
    draw = ImageDraw.Draw(frame)
    draw.rectangle((1000, 174, 1038, 199), outline=ink, width=2)
    draw.line([(1001, 175), (1019, 190), (1037, 175)], fill=ink, width=3)
    draw.line([(1001, 198), (1012, 187)], fill=ink, width=2)
    draw.line([(1026, 187), (1037, 198)], fill=ink, width=2)
    save_icon(frame, "mail", [998, 171, 43, 32])
    engine = Vision()
    draw.ellipse((1030, 165, 1046, 181), fill="#FF1515")
    data = vision.as_bgr(frame)
    envelope = engine.menu_mail(mail_menu(), data)
    assert envelope and envelope.point == (1019, 187) and envelope.score >= 0.93
    assert envelope.template_match
    assert not engine.menu_mail(mail_menu(envelope), data)
    assert not engine.menu_mail(mail_menu(hit("确认", 630, 440)), data)
    for i in range(3):
        partial = mail_menu()
        partial.hits.pop(i)
        assert not engine.menu_mail(partial, data)
    shifted = Image.new("RGB", frame.size)
    shifted.paste(frame, (9, 0))
    assert not engine.menu_mail(mail_menu(), vision.as_bgr(shifted))
    draw.rectangle((1029, 184, 1042, 204), fill="#18283E")
    assert not engine.menu_mail(mail_menu(), vision.as_bgr(frame))


def test_wait_for_mail_on_an_open_menu():
    missing = mail_menu()
    ready = mail_menu(Hit("邮箱", (998, 171, 43, 32), 1, "mail"))
    replay = Replay(missing, missing, ready, ready, page("删除已读", "暂无可领取附件"))
    assert replay.run("mail") == "done"
    assert replay.inputs == [(1019, 187)]
    replay = Replay(missing)
    assert replay.run("mail") == "manual"
    assert not replay.inputs
    assert "菜单中的邮箱入口" in replay.events[-1][1]["message"]


def test_estate_crest_and_separator_need_corresponding_local_reads():
    from msa import screens

    def board():
        return View(
            (1280, 720),
            [
                hit("臨城市地产", 139, 40, 0.83),
                hit("计划阶段", 639, 115),
                hit("里程碑", 121, 213),
                hit("115.992", 896, 37),
                hit("117,276", 1029, 40),
                hit("04:39后可领取收益", 293, 84),
                hit("协助完成，可领取奖励", 1041, 130),
            ],
        )

    def read(box):
        return {(121, 31, 88, 28): "城市地产", (857, 30, 80, 24): "115,992"}[box]

    view = board()
    assert not screens.income(view)
    vision.estate_fields(view, read)
    assert screens.income(view) == screens.Income(115992, 117276, None, "04:39")
    vision.estate_fields(view, lambda _: pytest.fail("valid fields already present"))
    view = board()
    vision.estate_fields(view, lambda box: read(box).replace("115", "215"))
    assert not screens.income(view)
    view = board()
    view.hits.append(hit("确认购买", 640, 420))
    vision.estate_fields(view, lambda _: pytest.fail("blocked by modal"))
    assert not screens.income(view)


@pytest.mark.parametrize("local", ["69,246", "69.246", "69,24", "69,245"])
def test_shifted_wallet_uses_full_figure_and_agrees_with_original_digits(local):
    from msa import screens

    view = View(
        (1280, 720),
        [
            hit("城市地产", 160, 42),
            hit("里程碑", 121, 212),
            hit("计划阶段", 640, 114),
            hit("69.246", 910, 39),
            hit("77,326", 1031, 40),
            hit("当前可领取", 329, 83),
        ],
    )
    vision.estate_fields(view, lambda box: {(870, 29, 80, 27): local}[box])
    assert bool(screens.income(view)) == (local == "69,246")


@pytest.mark.parametrize(
    "field,wide,expected",
    [
        ("bonds", (857, 30, 94, 24), 4),
        ("coins", (985, 27, 87, 29), 0),
    ],
)
def test_estate_missing_short_wallet_reads_local_crop(field, wide, expected):
    from msa import screens

    other = hit("217,020", 1028, 38) if field == "bonds" else hit("84,000", 899, 40)
    hits = [
        hit("城市地产", 154, 43),
        hit("里程碑", 123, 212),
        hit("计划阶段", 641, 114),
        hit("当前可领取", 324, 83),
        other,
    ]
    view = View((1280, 720), hits.copy())
    assert identify(view).mode == "wait"
    digits = str(expected)
    vision.estate_fields(view, {wide: digits}.__getitem__)
    assert getattr(screens.income(view), field) == expected
    assert identify(view).mode == "ready"

    for invalid in ("", "217,020", "020"):
        view = View((1280, 720), hits.copy())
        vision.estate_fields(view, {wide: invalid}.__getitem__)
        assert identify(view).mode == "wait"

    # A digit-bearing fragment in the balance slot is not a missed field.
    view = View((1280, 720), [*hits, hit("12?", wide[0] + wide[2] // 2, 40)])
    vision.estate_fields(view, lambda _: pytest.fail("ambiguous balance"))
    assert identify(view).mode == "wait"


def test_mail_all_disabled_compared_to_same_row():
    frame = Image.new("RGB", (1280, 720), "#202535")
    view = View(
        frame.size,
        [hit("邮件", 118, 45), hit("删除已读", 111, 661), hit("领取全部", 338, 661)],
    )
    draw = ImageDraw.Draw(frame)
    draw.rectangle((91, 651, 131, 671), fill="white")
    draw.rectangle((318, 651, 358, 671), fill="#777777")
    Vision.check_empty_mail(view, frame)
    replay = Replay(view)
    assert replay.run("mail") == "done"
    assert not replay.inputs
    assert identify(view).key == "mail_empty"


def test_check_only_and_filtered_activities():
    replay = Replay(android_mailbox("一键领取"))
    assert configured(replay, {"claim_mail": False}).run(["mail"]) == "done"
    assert replay.events[-1][1]["status"] == "available"
    assert not replay.inputs and "未领取" in replay.events[-1][1]["message"]

    first = activity("十四日推演", "今日可领")
    second = activity("开幕签到", "今日可领")
    replay = Replay(first, first, first, second)
    assert (
        configured(replay, {"events": ["opening"], "check_sign": True}).run(["sign"])
        == "done"
    )
    assert replay.inputs == [(134, 256)]
    assert "开幕签到可签" in replay.events[-1][1]["message"]
    assert replay.events[-1][1]["status"] == "available"

    replay = Replay(page("每日签到", "今日签到", "累计登录"))
    assert configured(replay, {"events": ["opening"]}).run(["sign"]) == "manual"
    assert not replay.inputs


@pytest.mark.parametrize("tasks", [["sign"], ["enter", "sign"]])
@pytest.mark.parametrize("options", [{"claim_sign": False}, {"claim_sign": False, "events": []}])
def test_disabled_sign_never_starts_game_or_reads_a_frame(tasks, options):
    from msa.__main__ import handle

    replay = Replay()
    runner = configured(replay, options)
    assert runner.run(tasks) == "done"
    assert runner.sign()[0] == "skip"
    assert not replay.events and not replay.inputs and replay.now == 0
    # No serial or device needed, even for an older sign-only request.
    assert handle({"op": "run", "tasks": tasks, "options": options, "closeAfterRun": True}) == "done"


def test_scheduled_check_returns_home_and_hands_off_to_battle(monkeypatch, tmp_path):
    # The replay has no plan revision. Isolate it from the user's local farm plan.
    monkeypatch.setattr("msa.pipeline.runtime.USER", tmp_path)
    home = page("邮件", "城中大事", "背包", "设置")
    home.hits.append(hit("待办事项", 310, 290))
    mail = android_mailbox("一键领取")
    first = activity("十四日推演", "今日可领")
    second = activity("开幕签到", "今日可领")
    second.hits.append(Hit("", (1170, 44, 40, 40), 0.99, "close"))
    # One frame to navigate, a second to validate and a third for the next step.
    frames = [home, mail, home, first, second, home]
    replay = Replay(*(frame for frame in frames for _ in range(3)))
    runner = configured(
        replay,
        {
            "claim_mail": False,
            "claim_sign": False,
            "check_sign": True,
            "events": ["fortnight", "opening"],
        },
    )
    config = practice.Practice(mode="skills")

    def fight(active, settings, root):
        assert active is runner and active.task == "battle" and settings == config
        assert active.observe().scene in ("menu", "home")
        active.round_cost = 30
        return "已核账", "90/240"

    monkeypatch.setattr(combat, "once", fight)
    assert (
        runner.run(
            ["enter", "mail", "sign", "battle"], battle=config, intent="fight_single"
        )
        == "done"
    )
    assert replay.inputs == [
        (500, 531),  # mail
        "back",
        (610, 531),  # event menu
        (134, 256),  # second event
        (1190, 64),  # close
    ]
    results = {
        row["task"]: row["message"]
        for kind, row in replay.events
        if kind == "task" and row["status"] in ("done", "available")
    }
    assert [
        row["task"]
        for k, row in replay.events
        if k == "task" and row["status"] == "available"
    ] == ["mail", "sign"]
    assert "未领取" in results["mail"]
    assert "十四日推演、开幕签到可签，未领取" in results["sign"]
    assert results["battle"] == "已完成 1 局 · 合计 30 精力 · 已核账"


def test_sign_grid_delayed_after_event_list():
    frame = activity("十四日推演", "已领取", "明日可领")
    replay = Replay(activity(""), activity(""), activity("十四日推演"), frame)
    assert configured(replay, {"events": ["fortnight"]}).run(["sign"]) == "done"
    assert not replay.inputs
