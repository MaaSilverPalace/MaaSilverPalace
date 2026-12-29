"""Recover a missed entry without repeating a click or hiding an incomplete run."""

from dataclasses import replace

import pytest

from msa import coffee, gifting
from msa.adb import DeviceError, FocusLost
from msa.flow import Manual, TaskOptions
from msa.ledger import Ledger
from msa.pipeline import run_pipeline
from msa.pipeline.context import Stopped
from tests.pipeline_daily_replay import (
    _make_runner,
    hit,
    mail_view,
    pc_city_view,
    pc_esc_menu_view,
    pc_estate_board,
)
from tests.pipeline_enter_replay import _android_home
from tests.pipeline_tools_replay import _coffee_menu_view


def outcomes(events):
    return [(e["task"], e["status"]) for k, e in events if k == "task" and e["status"] != "running"]


@pytest.mark.parametrize("fault", ["", "disabled", "days", "unstable", "no_receipt", "purchase"])
def test_monthly_card_after_closing_pc_mailbox(tmp_path, fault):
    """The reset popup can be hidden by the mailbox until the next task."""
    from msa.vision import Hit, View
    from tests.pipeline_enter_replay import _monthly_card_claim, _monthly_card_reward
    from tests.test_pc_event_availability import listing

    menu, mail = pc_esc_menu_view(), mail_view(empty=True, pc=True)
    mail.hits.append(Hit("关闭", (1220, 30, 20, 20), 1, "close"))
    claim = _monthly_card_claim("17", pc=True)
    reward = _monthly_card_reward("17", pc=True)
    gap = View((1280, 720), [], pc=True)
    next_claim = _monthly_card_claim("16" if fault == "days" else "17", pc=True, dx=3)
    if fault == "purchase":
        next_claim.hits.append(hit("购买", 500, 420))

    def on_input(action, dev):
        key = dev.inputs[-1]
        assert dev.inputs.count(key) == 1
        if key == menu.single("mail").point:
            dev.frames = [mail]
        elif key == (1230, 40):
            dev.frames = [gap, claim, gap, claim, next_claim]
            if fault == "unstable":
                dev.frames = [gap, claim] * 6
        elif key == (641, 566):
            dev.frames = ([menu] if fault == "no_receipt" else
                          [claim, gap, reward, gap, reward, _monthly_card_reward("17", pc=True, dx=-3)])
        elif key == (636, 566):
            dev.frames = [reward, gap, menu]
        else:
            assert key == menu.single("events").point
            dev.frames = [listing()]

    runner, dev, events, _ = _make_runner(
        [menu], is_pc=True, serial="pc-cn-1", on_input=on_input,
        options=TaskOptions(claim_monthly=fault != "disabled"),
    )
    result = run_pipeline(runner, {"op": "run", "tasks": ["mail", "sign"]}, root=tmp_path)
    assert outcomes(events)[:2] == [("enter", "done"), ("mail", "empty")]
    assert dev.inputs[:2] == [menu.single("mail").point, (1230, 40)]
    if fault == "no_receipt":
        assert runner.monthly_unconfirmed and result != "done"
        assert dev.inputs[2:] == [(641, 566), menu.single("events").point]
    elif fault:
        assert result == "manual" and len(dev.inputs) == 2
    else:
        assert result == "done" and outcomes(events)[-1] == ("sign", "empty")
        assert dev.inputs[2:] == [(641, 566), (636, 566), menu.single("events").point]
        assert not runner.claim_started and not runner.monthly_unconfirmed


@pytest.mark.parametrize("pc", [False, True])
def test_entry_timeout_preserves_manual_but_continues_from_same_menu(tmp_path, pc):
    menu = pc_esc_menu_view() if pc else _android_home(in_menu=True)
    sign, mail = menu.single("events").point, menu.single("mail").point

    def on_input(action, dev):
        # The first click never changes pages. A repeated click is a bug.
        if action == ("tap", *mail):
            dev.frames = [mail_view(empty=True, pc=pc)]

    runner, dev, events, _ = _make_runner(
        [menu], is_pc=pc, serial="pc-cn-1" if pc else "emu",
        options=TaskOptions(claim_mail=False), on_input=on_input,
    )
    status = run_pipeline(runner, {"op": "run", "tasks": ["sign", "mail"]}, root=tmp_path)
    assert status == "manual"
    assert outcomes(events) == [("enter", "done"), ("sign", "manual"), ("mail", "empty")]
    assert dev.inputs == [sign, mail]


def test_missing_estate_tile_does_not_block_mail_on_a_verified_menu(tmp_path):
    menu = pc_esc_menu_view()
    menu.hits.remove(menu.single("estate"))
    mail = menu.single("mail").point

    def on_input(action, dev):
        if action == ("tap", *mail):
            dev.frames = [mail_view(empty=True, pc=True)]

    runner, dev, events, _ = _make_runner(
        [menu], is_pc=True, serial="pc-cn-1", options=TaskOptions(claim_mail=False), on_input=on_input,
    )
    assert run_pipeline(runner, {"op": "run", "tasks": ["estate", "mail"]}, root=tmp_path) == "manual"
    assert outcomes(events) == [("enter", "done"), ("estate", "manual"), ("mail", "empty")]
    assert dev.inputs == [mail]


@pytest.mark.parametrize("risk", ["claim", "battle", "month", "pending", "verified", "old_battle"])
def test_entry_timeout_never_continues_with_pending_operations(tmp_path, risk):
    menu = pc_esc_menu_view()

    def on_input(action, dev):
        if risk in {"pending", "verified"}:
            Ledger.for_run(runner, tmp_path).save({"kind": "gift"}, risk, "待核实")
        elif risk == "old_battle":
            # A later battle receipt must not hide an earlier unconfirmed debit.
            book = Ledger.for_run(runner, tmp_path)
            book.save({"kind": "battle", "id": "a"}, "complete", "待核实", claim="single", matched=False)
            book.save({"kind": "battle", "id": "b"}, "complete", "已核实", claim="single", matched=True)
        else:
            setattr(runner, {"claim": "claim_started", "battle": "battle_pending",
                             "month": "monthly_unconfirmed"}[risk], True)

    runner, dev, events, _ = _make_runner([menu], is_pc=True, serial="pc-cn-1", on_input=on_input)
    assert run_pipeline(runner, {"op": "run", "tasks": ["sign", "mail"]}, root=tmp_path) == "manual"
    assert outcomes(events) == [("enter", "done"), ("sign", "manual")]
    assert dev.inputs == [menu.single("events").point]


@pytest.mark.parametrize("blocked", [True, False])
def test_unreadable_mail_footer_requires_safe_exit_before_estate(tmp_path, monkeypatch, blocked):
    menu = pc_esc_menu_view()
    mail, estate = menu.single("mail").point, menu.single("estate").point

    def on_input(action, dev):
        if action == ("tap", *mail):
            dev.frames = [mail_view(pc=True)]
        elif action == ("back",):
            conflict = replace(menu, hits=menu.hits + [hit("消耗：60", 635, 410)])
            dev.frames = [menu, conflict] if blocked else [menu]
        elif action == ("tap", *estate):
            dev.frames = [pc_estate_board(ready=False)]

    runner, dev, events, _ = _make_runner([menu], is_pc=True, serial="pc-cn-1", on_input=on_input)
    monkeypatch.setattr(runner, "_mailbox_ready", lambda _: False)
    assert run_pipeline(runner, {"op": "run", "tasks": ["mail", "estate"]}, root=tmp_path) == "manual"
    assert dev.inputs == [mail, "back"] + ([] if blocked else [estate])
    assert outcomes(events) == [("enter", "done"), ("mail", "manual")] + ([] if blocked else [("estate", "empty")])


@pytest.mark.parametrize("kind", ["coffee", "gift"])
@pytest.mark.parametrize("case", ["recovered", "unstable", "purchase", "focus", "device", "cancel"])
def test_completed_activity_exit_never_replays_submission_or_escape(tmp_path, monkeypatch, kind, case):
    home = _android_home(in_menu=True)
    mail = home.single("mail")
    shifted = replace(home, hits=[replace(h, box=(h.box[0] + 3, *h.box[1:])) for h in home.hits])
    gap = replace(home, hits=[], dark=True)

    def submit(runner, book, task, mode, options, row):
        preview = book.preview(kind, task, {}, "preview", options, replay=True)
        runner.device.tap(400, 430)
        book.save(preview, "verified", "已核实结算")
        if kind == "coffee":
            dev.frames = [_coffee_menu_view()]

    def leave():
        if runner.task != kind:
            return return_home()
        runner.device.back()
        if case in {"focus", "device", "cancel"}:
            raise {"focus": FocusLost("失焦"), "device": DeviceError("连接中断"),
                   "cancel": DeviceError("F10")}[case]
        if case == "purchase":
            dev.frames = [replace(home, hits=home.hits + [hit("确认购买", 640, 370)])]
        elif case == "unstable":
            dev.frames = [_coffee_menu_view(), gap] * 3
        else:
            dev.frames = [home, gap, replace(home, transition=True), home, shifted]
        raise Manual("退出尚未确认")

    def on_input(action, dev):
        if action == ("tap", mail.point[0] + 3, mail.point[1]):
            dev.frames = [mail_view(empty=True)]

    runner, dev, events, _ = _make_runner([home], serial="emu", on_input=on_input)
    return_home = runner.return_home
    monkeypatch.setattr(coffee if kind == "coffee" else gifting, "run", submit)
    if kind == "coffee":
        # Exercise a failure inside the actual nested ReturnHome graph.
        monkeypatch.setattr(coffee, "exit_menu", lambda _: leave())
    else:
        monkeypatch.setattr(runner, "return_home", leave)
    options = {"reserve": 0, **({"stage": "intro"} if kind == "coffee" else {"recipient": ""})}
    data = {"op": "run", "tasks": [kind, "mail"], "activities": {kind: options}}
    if case == "cancel":
        with pytest.raises(Stopped):
            run_pipeline(runner, data, root=tmp_path)
    else:
        result = run_pipeline(runner, data, root=tmp_path)
        assert result == {"recovered": "done", "device": "failed"}.get(case, "manual")
    succeeded = case == "recovered"
    assert outcomes(events) == [("enter", "done"), (kind, "done")] + ([("mail", "empty")] if succeeded else [])
    assert dev.inputs == [(400, 430), "back"] + ([shifted.single("mail").point] if succeeded else [])
    assert Ledger("emu", runner.emit, tmp_path).latest(kind)["state"] == "complete"
    if case not in {"recovered", "cancel"}:
        assert any(k == "notice" and "退出页面失败" in e["message"] for k, e in events)


def test_partial_activity_keeps_its_count_when_next_round_fails(tmp_path, monkeypatch):
    runner, dev, events, _ = _make_runner([_android_home(in_menu=True)], serial="emu")
    options = {"stage": "peak", "autoPeak": True, "claimReward": True, "reserve": 20}

    def one_round(runner, book, task, mode, options, row):
        if book.latest("coffee"):
            raise Manual("行程读数冲突")
        preview = book.preview("coffee", task, {}, "preview", options, replay=True)
        runner.device.tap(500, 550)
        book.save(preview, "verified", "ok", rewardClaimed=True, after={"have": 42, "rewardCost": 6})

    monkeypatch.setattr(coffee, "run", one_round)
    data = {"op": "run", "tasks": ["coffee", "mail"], "activities": {"coffee": options}}
    assert run_pipeline(runner, data, root=tmp_path) == "manual"
    assert outcomes(events) == [("enter", "done"), ("coffee", "manual")]
    assert "峰值营业 1 局" in events[-1][1]["message"] and "行程读数冲突" in events[-1][1]["message"]
    assert dev.inputs == [(500, 550)]


@pytest.mark.parametrize("fault", [
    "", "sent", "options", "score", "day", "device", "price", "balance", "missing", "coins",
    "receipt", "sent_receipt", "unpaid_receipt", "moved",
])
def test_pc_first_peak_resumes_only_matching_unpaid_result(tmp_path, fault):
    from tests.test_pc_cafe import menu, pc_result
    from tests.test_pc_layout import page

    cost = 98 if fault == "price" else 100
    coins = "98000" if fault == "coins" else "100000"
    view = pc_result(cost, "50/50", have=98 if fault == "balance" else 100,
                     extra=() if fault == "missing" else ((coins, 640, 490),))
    receipt = page(("营业完成", 639, 132), ("获得道具", 640, 275),
                   ("98000" if fault == "receipt" else "100000", 640, 403),
                   ("重新挑战", 809, 658), ("退出", 469, 658))
    after = menu(True)
    after.hits = [replace(h, text="0/300") if "/300" in h.text else h for h in after.hits]
    paths = {(865, 657): receipt, (469, 658): after}

    def on_input(action, dev):
        dev.frames = [paths.pop(dev.inputs[-1])]

    frames = [receipt] if fault in {"sent_receipt", "unpaid_receipt"} else [view]
    if fault == "moved":
        frames.append(menu(True))
    runner, dev, events, _ = _make_runner(frames, is_pc=True, serial="pc-cn-1", on_input=on_input)
    options = {"stage": "peak", "autoPeak": True, "reserve": 0, "claimReward": True, "allowFirst": False}
    book = Ledger("pc-cn-2" if fault == "device" else runner.serial, runner.emit, tmp_path)
    row = book.preview("coffee", coffee.REPLAY, {"item": "峰值营业", "cost": 2, "have": 100},
                       "preview", options, replay=True)
    extra = {"entered_at": "2020-01-01T05:00:00"} if fault == "day" else {}
    if fault in {"sent", "sent_receipt"}:
        extra.update(claimSent=True, claimCost=100, claimBalance=100)
    original = book.save(row, "pending", "score", score=24500 if fault == "score" else 25350,
                         completedOrders=88, orders=88, **extra)
    if fault == "options":
        options = dict(options, reserve=2)
    data = {"op": "run", "tasks": ["coffee"], "activities": {"coffee": options}}
    result = run_pipeline(runner, data, root=tmp_path)
    final = book.latest("coffee")
    assert final["id"] == original["id"]
    if fault in {"", "sent_receipt"}:
        assert result == "done" and outcomes(events) == [("enter", "done"), ("coffee", "done")]
        assert final["state"] == "complete" and final["after"] == {"have": 0, "rewardCost": 100}
        assert dev.inputs == ([(469, 658)] if fault else [(865, 657), (469, 658)])
        assert not any(k == "log" and e["message"] == final["message"] for k, e in events)
        assert sum(k == "action" and e["item"]["state"] == "complete" for k, e in events) == 1
    elif fault == "receipt":
        assert result == "manual" and final["claimSent"] and dev.inputs == [(865, 657)]
    else:
        assert result == "manual" and not dev.inputs and final == original


@pytest.mark.parametrize("fault", ["", "gift", "coffee", "balance"])
def test_pc_queue_from_selected_gift_requires_each_receipt(tmp_path, monkeypatch, fault):
    """Start at a selected card. Only the timed order itself is simulated."""
    from msa import orders
    from tests.pipeline_warrant_replay import _pc_roam_guide_view, _pc_warrant_log
    from tests.test_pc_adaptation import cafe_pages, menu
    from tests.test_pc_cafe import menu as cafe_menu
    from tests.test_pc_cafe import pc_result
    from tests.test_pc_layout import hit as label
    from tests.test_pc_layout import page, training
    from tests.test_pc_visitors import WHO, _highlighted_gift, inventory

    selected = _highlighted_gift(9)
    confirmed = inventory(today=11, quota=1 if fault == "gift" else 2, trust="1990/2500")
    city, panel = pc_city_view(), menu()
    summary, places, cafe = cafe_pages()
    energy = training()
    energy.hits[-1] = label("240/240+", 1079, 38)

    def peak(have):
        view = cafe_menu(True)
        view.hits = [replace(h, text=f"{have}/300") if "/300" in h.text else h for h in view.hits]
        return view

    def serve(runner, submitted, goal, **_):
        submitted(1, "果香型、小杯", 615)
        dev.frames = [page(("营业完成", 639, 132), ("经营评分", 638, 326), ("615", 639, 355),
                           ("完成订单数量", 482, 433), ("1", 481, 463), ("完成时间", 789, 433),
                           ("1:58", 791, 464), ("点击空白处继续", 639, 668))]
        return 1

    monkeypatch.setattr(orders, "serve", serve)
    after = replace(summary, hits=[*summary.hits[:-1], label("1/300", 1090, 40)])
    paths = {
        (1168, 658): confirmed,
        (640, 267): places,
        (121, 522): cafe,
        (1079, 657): peak(3),
        (1107, 636): page(("咖啡豆", 984, 109), ("杯型", 976, 259), ("果香型", 1004, 228),
                          ("木香型", 1197, 229), ("大杯", 1198, 379), ("1:02", 640, 33)),
        (639, 668): pc_result(2, "1/1", have=3),
        (865, 657): page(("营业完成", 639, 132), ("获得道具", 640, 275),
                         ("6000" if fault == "coffee" else "2000", 640, 403),
                         ("重新挑战", 809, 658), ("退出", 469, 658)),
        (469, 658): peak(3 if fault == "balance" else 1),
        (1028, 243): _pc_roam_guide_view(has_row=False, score="80"),
        ("key", "L"): _pc_warrant_log(claimed=(0,)),
        (1056, 40): page(("空闲行程补充", 386, 193), ("选择空闲行程补充方式", 440, 232),
                         ("下次恢复00:00:10完全恢复119:12:10", 626, 462), ("1/300", 1121, 40),
                         ("取消", 525, 508), ("确认", 754, 507)),
        (525, 508): after,
    }

    def on_input(action, dev):
        if action[0] == "back":
            dev.frames = [panel if dev.frames[-1] is city else city]
        elif action == ("key", "F2"):
            dev.frames = [_pc_roam_guide_view(has_row=True, score="60") if runner.task == "roam" else energy]
        elif action == ("tap", 300, 398):
            start = replace(summary, hits=[*summary.hits[:-1], label("3/300", 1090, 40)])
            dev.frames = [start if dev.inputs.count((300, 398)) == 1 else after]
        else:
            dev.frames = [paths.pop(dev.inputs[-1])]  # Any replay or extra tap fails.

    runner, dev, events, _ = _make_runner(
        [selected], is_pc=True, serial="pc-cn-1",
        options=TaskOptions(warrant_tabs=("day",), claim_warrant=True), on_input=on_input,
    )
    data = {"op": "run", "tasks": ["gift", "coffee", "roam", "warrant"], "reportSchedule": True,
            "activities": {
                "gift": {"reserve": 0, "recipient": WHO, "rarity": "purple", "count": 1, "fillDaily": True},
                "coffee": {"stage": "peak", "autoPeak": True, "claimReward": True, "reserve": 0},
            }}
    result = run_pipeline(runner, data, root=tmp_path)
    book = Ledger(runner.serial, runner.emit, tmp_path)
    sent, brewed = book.latest("gift"), book.latest("coffee")
    assert dev.inputs[0] == (1168, 658) and dev.inputs.count((1168, 658)) == 1
    assert sent["before"]["slot"] == 642 and sent["before"]["cost"] == 1
    if fault == "gift":
        assert result == "manual" and outcomes(events) == [("enter", "done"), ("gift", "manual")]
        assert sent["state"] == "pending" and not brewed and len(dev.inputs) == 1
        return

    assert sent["state"] == "complete" and sent["after"]["limit"] == 2
    assert dev.inputs.count((1107, 636)) == dev.inputs.count((865, 657)) == 1
    expected = [("enter", "done"), ("gift", "done")]
    if fault:
        assert result == "manual" and outcomes(events) == expected + [("coffee", "manual")]
        assert brewed["state"] == "pending" and ("key", "F2") not in dev.inputs
        return

    assert result == "done" and outcomes(events) == expected + [
        ("coffee", "done"), ("roam", "done"), ("warrant", "empty"), ("resources", "done"),
    ]
    assert brewed["state"] == "complete" and brewed["after"] == {"have": 1, "rewardCost": 2}
    assert not paths and dev.inputs.count(("key", "F2")) == 2
    assert [key for key, _ in events if key in {"energy_clock", "schedule"}] == ["energy_clock", "schedule"]
