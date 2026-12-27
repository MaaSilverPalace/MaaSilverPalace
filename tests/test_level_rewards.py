"""An earned rail is distinct from the paid preview and from Chronicle XP."""

from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from msa import jobs, warrant, warrant_items
from msa import warrant_rewards as rail
from msa.flow import Manual, TaskOptions
from msa.ledger import Ledger
from msa.screens import BASE
from msa.vision import Hit, View
from tests.msa_replay import Replay, configured, hit, warrant_frame


def icon(key, x, y, text=""):
    return Hit(text, (x - 5, y - 5, 10, 10), 1, key)


def book_view(ready=True):
    page = warrant_frame("", "行录")
    page.hits = page.hits[:7] + [
        icon("warrant_log", 100, 210),
        icon("warrant_close", 1185, 42),
        hit("等级购买", 796, 142),
    ]
    if ready is not None:
        page.hits.append(
            icon("rail_collect", 819, 664, "一键收取")
            if ready
            else icon("rail_empty", 127, 96)
        )
    return page


RGB = bytes(range(240)) * 20


def reward(pair=False):
    return View(
        BASE,
        [
            hit("获得道具", 640, 194),
            hit("解锁「真相的通途」可额外获取", 640, 412),
            hit("解锁「真理的信标」", 495, 654),
            hit("确认", 779, 654),
            hit("680", 293, 551),
            hit("20", 895, 553),
        ],
        rail_drops=((1, RGB), (6, RGB[::-1])) if pair else ((6, RGB),),
    )


def detail(idx):
    return View(
        BASE,
        [
            hit("道具详情", 294, 112),
            hit("当前拥有数量", 379, 406),
            hit("获得途径", 579, 355),
            hit(["稳定剂", "本能的秘藏箱"][idx], 600, 169),
            hit(["18", "22"][idx], 379, 435),
            icon("item_x", 1047, 117),
            icon("item_focus", warrant_items.SLOTS[idx], 639),
        ],
        detail_icons=(RGB, RGB[::-1]),
    )


class RailDevice(Replay):
    def __init__(self, path, pair=False):
        super().__init__(book_view())
        self.pair = pair
        self.book = Ledger("test", lambda *_a, **_k: None, path)

    def tap(self, x, y):
        self.inputs.append((x, y))
        if (x, y) == rail.CLAIM:
            assert self.book.latest("level")["state"] == "pending"
            assert self.inputs.count(rail.CLAIM) == 1
            self.frames = [reward(self.pair)]
        elif (x, y) == (779, 654):
            row = self.book.latest("level")
            assert row["state"] == ("complete" if row.get("submitted") else "verified")
            self.frames = [book_view(False)]
        elif self.pair and (x, y) in [(580, 297), (684, 639), (1047, 117)]:
            self.frames = [
                {
                    (580, 297): detail(0),
                    (684, 639): detail(1),
                    (1047, 117): reward(True),
                }[x, y]
            ]
        else:
            raise AssertionError((x, y))


def runner(d, enabled=True):
    r = configured(d, {"claim_levels": enabled, "warrant_tabs": []})
    r.serial = "test"
    r.task = "warrant"
    return r


@pytest.mark.parametrize("pair", [False, True])
def test_collect_once_without_inventory_or_repeat(tmp_path, pair):
    d = RailDevice(tmp_path, pair)
    assert warrant.run_warrant(runner(d, False), tmp_path)[0] == "done"
    assert not d.inputs and not d.book.latest("level")
    assert warrant.run_warrant(runner(d), tmp_path)[0] == "clicked"
    row = d.book.latest("level")
    assert row["state"] == "complete" and row["submitted"]
    assert not {"drops", "receipt", "icons", "after", "owned"}.intersection(row)
    status, message = warrant.run_warrant(runner(d), tmp_path)
    assert status == "empty" and "暂无等级奖励" in message
    assert d.inputs == [rail.CLAIM, (779, 654)]
    assert d.book.latest("level") == row


@pytest.mark.parametrize("pc", [False, True])
def test_level_only_click_without_header_or_popup_does_not_recheck(tmp_path, pc):
    from msa import pc_warrant

    if pc:
        page = View(BASE, [
            hit("侦探行令", 97, 32), hit("行录", 100, 52),
            icon("warrant_log", 592, 42), hit("等级购买", 919, 181),
            hit("一键收取", 942, 658),
        ], pc=True)
        image = Image.new("RGB", BASE, "white")
        drawer = ImageDraw.Draw(image)
        drawer.ellipse((542, 19, 551, 28), fill="red")
        drawer.rectangle((855, 642, 1020, 677), fill="black")
        rail.enrich(page, image, lambda box: "一键收取")
    else:
        page = book_view()
        del page.hits[2:5]
    assert rail.inspect(page) is None
    assert rail.inspect(page, require_stats=False).ready

    class NoReceipt(Replay):
        after_click = 0

        def screenshot(self):
            if self.inputs:
                self.after_click += 1
                assert self.after_click == 1, "only look for a dismissible popup"
            return page

    device = NoReceipt(page)
    device.is_pc = pc
    run = configured(device, {"claim_levels": True})
    assert run.options.warrant_tabs == ()
    run.serial, run.task = "test", "warrant"
    assert warrant.run_warrant(run, tmp_path)[0] == "clicked"
    assert device.inputs == [pc_warrant.COLLECT if pc else rail.CLAIM]
    assert device.after_click == 1
    assert not any(k in {"warrant", "free_receipt"} for k, _ in device.events)
    row = Ledger("test", None, tmp_path).latest("level")
    assert row["submitted"] and "after" not in row and "receipt" not in row
    with pytest.raises(Manual, match="不重复提交"):
        rail.click_once(run, "等级奖励", device.inputs[0])
    assert len(device.inputs) == 1


@pytest.mark.parametrize("pc", [True, False])
def test_level_claim_waits_for_adjacent_fresh_points_and_uses_the_last(tmp_path, pc):
    def page(dx):
        if pc:
            frame = View(BASE, [
                hit("侦探行令", 97, 32), hit("行录", 100, 52),
                icon("warrant_log", 592, 42), hit("等级购买", 919, 181),
            ], pc=True)
        else:
            frame = book_view(None)
        if dx is not None:
            x, y = (937, 658) if pc else rail.CLAIM
            frame.hits.append(icon("rail_collect", x + dx, y, "一键收取"))
        return frame

    first = rail.inspect(page(0), require_stats=False)
    d = Replay(page(None), page(3), page(6))
    d.is_pc = pc
    run = runner(d)
    rail.submit(run, Ledger("test", run.emit, tmp_path), first, quick=True)
    assert d.inputs == [(943, 658) if pc else (825, 664)]


@pytest.mark.parametrize("risk", ["moving", "changed", "paid", "missing"])
def test_level_claim_does_not_retry_past_a_conflict(tmp_path, risk):
    first = book_view()
    second = book_view()
    if risk == "changed":
        second.hits[2] = hit("8", 192, 125)
    elif risk == "paid":
        second.hits.append(hit("消耗100", 640, 350))
    elif risk == "missing":
        second = book_view(None)
    else:
        first.hits[-1] = icon("rail_collect", 810, 664, "一键收取")
        second.hits[-1] = icon("rail_collect", 828, 664, "一键收取")
    d = Replay(*([second, first] * 4 if risk == "moving" else [second]))
    run = runner(d)
    with pytest.raises(Manual):
        rail.submit(run, Ledger("test", run.emit, tmp_path), rail.inspect(first), quick=True)
    assert not d.inputs and not run.claim_started


def test_level_dismiss_uses_latest_confirmation_after_a_gap():
    first, gap, left, right = [reward() for _ in range(4)]
    gap.hits.pop(3)
    left.hits[3] = hit("确认", 782, 654)
    right.hits[3] = hit("确认", 786, 655)
    d = Replay(first, gap, left, right)
    rail.click_once(runner(d), "等级奖励", rail.CLAIM)
    assert d.inputs == [rail.CLAIM, (786, 655)]


def test_popup_that_changes_to_paid_prompt_is_never_clicked():
    popup = reward()
    changed = replace(popup, hits=[*popup.hits, hit("是否支付", 640, 336)])
    device = Replay(popup, changed)
    run = runner(device)
    try:
        rail.click_once(run, "等级奖励", rail.CLAIM)
    except Manual:
        pass  # A manual intervention status must never turn into a confirmation.
    assert device.inputs == [rail.CLAIM]


def test_strict_claim_opt_in_and_button_proof(tmp_path):
    assert not TaskOptions.parse({}).claim_levels
    for wrong in [1, "true", None, {}]:
        with pytest.raises(TypeError):
            TaskOptions.parse({"claim_levels": wrong})
    d = RailDevice(tmp_path)
    for enabled, task, serial in [
        (False, "warrant", "test"),
        (True, "mail", "test"),
        (True, "warrant", "other"),
    ]:
        r = runner(d, enabled)
        r.task = task
        r.serial = serial
        with pytest.raises(Manual):
            rail.submit(r, d.book, rail.inspect(book_view()))
    assert not d.inputs
    for bad in [
        hit("购买等级", 819, 664),
        hit("确认", 779, 654),
        hit("是否消耗", 642, 348),
        icon("rail_empty", 127, 96),
        hit("其他设备登录", 640, 366),
    ]:
        v = book_view()
        v.hits.append(bad)
        assert not rail.inspect(v)
    v = book_view()
    v.hits[-1] = icon("rail_collect", 1077, 664, "一键收取")
    assert not rail.inspect(v)


@pytest.mark.parametrize(
    "has_dot,black,first,second,expected",
    [
        (True, True, "一键收取", "一键收取", True),
        (False, False, "", "", False),
        (False, True, "一键收取", "一键收取", None),
        (True, False, "一键收取", "一键收取", None),
        (True, True, "一键收取", "一键购买", None),
        (True, True, "", "一键收取", None),
    ],
)
def test_label_dot_and_dark_strips_must_agree(has_dot, black, first, second, expected):
    view = book_view(None)
    img = Image.new("RGB", BASE, "white")
    draw = ImageDraw.Draw(img)
    if has_dot:
        draw.ellipse((121, 90, 132, 101), fill="red")
    if black:
        draw.rectangle((700, 648, 926, 688), fill="black")
    answers = iter([first, second])
    rail.enrich(view, img, lambda _box: next(answers))
    got = rail.inspect(view)
    assert (got.ready if got else None) is expected


def test_unrelated_confirm_nonmatching_amount_or_changed_icon_not_credited():
    for text in (
        "等级购买",
        "购买",
        "确认",
        "取消",
        "支付",
        "补充精力",
        "是否确认解锁",
        "选择奖励",
    ):
        page = reward()
        page.hits.append(hit(text, 430, 352))
        assert not rail.receipt_button(page)
    bad = reward()
    bad.hits[3] = hit("确认", 495, 654)
    assert not rail.receipt_button(bad)
    for idx in range(4):
        v = reward()
        del v.hits[idx]
        assert not rail.receipt_button(v)
    assert rail.receipt(reward(), reward(True)) == {"drops": []}
    assert rail.receipt(reward(), replace(reward(), rail_drops=((6, RGB[::-1]),))) == {
        "drops": []
    }


def test_upper_band_only_and_no_uncertain_quantities():
    view = reward()
    img = Image.new("RGB", BASE)
    draw = ImageDraw.Draw(img)
    for x in (580, 700):
        draw.rectangle((x - 4, 356, x + 4, 368), fill="white")
    draw.rectangle((240, 542, 1020, 559), fill="white")
    rail.read_drops(view, img, lambda b: "1" if b[0] < 640 else "6")
    assert [v for v, _ in view.rail_drops] == [1, 6]
    view.hits.append(hit("7", 700, 361))
    rail.read_drops(view, img, lambda b: "1" if b[0] < 640 else "6")
    assert not view.rail_drops


def test_plain_receipt_accepts_multiple_stable_cards_and_rejects_an_icon_change():
    view = View(BASE, [hit("已获得", 640, 194), hit("点击空白区域关闭", 640, 664)])
    image = Image.new("RGB", BASE)
    draw = ImageDraw.Draw(image)
    for x in (580, 700):
        draw.rectangle((x-40, 364, x, 434), fill="blue")
        draw.rectangle((x-4, 458, x+4, 470), fill="white")
    rail.read_drops(view, image, lambda box: "2" if box[0] < 640 else "5")
    proof = rail.receipt(view, view)
    assert proof["plain"] and proof["drops"] == [2, 5] and rail.matches_receipt(proof, view)
    changed = replace(view, rail_drops=(view.rail_drops[0], (5, RGB)))
    assert not rail.matches_receipt(proof, changed)
    assert rail.receipt(view, changed) == {"drops": []}


def test_level_receipt_reacquires_after_gaps_before_record_and_close(tmp_path):
    d = RailDevice(tmp_path)
    r = runner(d)
    pending = rail.submit(r, d.book, rail.stable(r))
    gap = View(BASE, [])
    shifted = reward()
    shifted.hits[3] = hit("确认", 774, 652)
    d.frames = [reward(), gap, shifted, reward(), reward(), gap, shifted, reward()]
    assert rail.verify_popup(r, d.book, pending)
    assert d.inputs == [rail.CLAIM, (779, 654)]
    assert d.book.latest("level")["state"] == "complete"
    assert r.device.frames[0].scene == "warrant_book"


@pytest.mark.parametrize("risk", ["unstable", "paid", "changed"])
def test_level_receipt_cannot_close_on_one_valid_frame_or_after_conflict(tmp_path, risk):
    d = RailDevice(tmp_path)
    r = runner(d)
    pending = rail.submit(r, d.book, rail.stable(r))
    paid = reward()
    paid.hits.append(hit("是否支付", 640, 336))
    d.frames = [reward(), reward()] + (
        [reward(), View(BASE, [])] * 3 if risk == "unstable"
        else [reward(), paid if risk == "paid" else reward(True), reward(), reward()]
    )
    with pytest.raises(Manual):
        rail.verify_popup(r, d.book, pending)
    assert d.inputs == [rail.CLAIM]
    assert d.book.latest("level")["state"] == "verified"


def test_unitemized_plain_popup_checks_rail_without_crediting_items(tmp_path):
    d = RailDevice(tmp_path)
    r = runner(d)
    pending = rail.submit(r, d.book, rail.stable(r))
    d.frames = [View(BASE, [hit("已获得", 640, 194), hit("点击空白区域关闭", 640, 664)])]

    def close(x, y):
        assert (x, y) == (640, 664)
        d.inputs.append((x, y))
        d.frames = [book_view(False)]

    d.tap = close
    assert rail.verify_popup(r, d.book, pending)
    row = d.book.latest("level")
    assert row["state"] == "complete" and row["drops"] == [] and row["unitemized"]
    assert d.inputs == [rail.CLAIM, (640, 664)]


def test_uncertain_submission_stays_pending_and_review_never_collects(tmp_path):
    d = RailDevice(tmp_path)
    r = runner(d)
    p = rail.submit(r, d.book, rail.stable(r))
    d.frames = [book_view(True)]
    with pytest.raises(Manual):
        warrant.run_warrant(runner(d), tmp_path)
    req = {"mode": "check", "serial": "test", "mission": rail.TASK, "token": "other"}
    with pytest.raises(Manual):
        jobs.run(r, req, tmp_path)
    assert d.inputs == [rail.CLAIM] and d.book.latest("level") == p
    d.frames = [reward()]
    assert jobs.run(r, dict(req, token=p["id"]), tmp_path) == "done"
    assert d.book.latest("level")["state"] == "complete"
    assert d.inputs == [rail.CLAIM, (779, 654)]
    with pytest.raises(Manual):
        jobs.run(r, dict(req, token=p["id"]), tmp_path)


def test_missing_popup_or_changed_header_cannot_invent_credit(tmp_path):
    d = RailDevice(tmp_path)
    r = runner(d)
    row = rail.submit(r, d.book, rail.stable(r))
    d.frames = [book_view(False)]
    d.frames[0].hits[2] = hit("6", 192, 125)
    with pytest.raises(Manual):
        rail.review(r, d.book, row)
    assert d.book.latest("level") == row
    d.frames = [book_view(False)]
    with pytest.raises(Manual):
        rail.review(r, d.book, row)
    assert d.book.latest("level")["state"] == "expired"
    assert d.inputs == [rail.CLAIM]


def test_restart_at_receipt_recovers_previous_submission_without_resending(tmp_path):
    d = RailDevice(tmp_path)
    r = runner(d)
    pending = rail.submit(r, d.book, rail.stable(r))
    resumed = runner(d)
    resumed.task = "enter"
    assert resumed.enter("warrant")[0] == "done"
    assert d.inputs == [rail.CLAIM]
    resumed.task = "warrant"
    assert warrant.run_warrant(resumed, tmp_path)[0] == "reconciled"
    assert d.inputs == [rail.CLAIM, (779, 654)]
    assert d.book.latest("level")["id"] == pending["id"]
    assert d.book.latest("level")["state"] == "complete"


def test_chronicle_level_up_is_claimed_in_the_same_pass(tmp_path):
    from tests.test_chronicle import log_page

    def xp_view(done):
        page = log_page([0, 1] if done else [])
        page.hits.extend([icon("warrant_close", 1185, 42), icon("warrant_book", 100, 126)])
        if not done:
            page.hits.append(hit("一键收取", 818, 664))
        return page

    class Combined(Replay):
        def __init__(self):
            super().__init__(xp_view(False))
            self.pair = False
            self.bulk_clicked = False
            self.book = Ledger("test", lambda *_a, **_k: None, tmp_path)

        def tap(self, x, y):
            if (x, y) == (818, 664):
                self.inputs.append((x, y))
                self.bulk_clicked = True
                self.frames = [xp_view(True)]
                return
            assert self.bulk_clicked
            if (x, y) == (100, 126):
                self.inputs.append((x, y))
                self.frames = [book_view()]
            else:
                RailDevice.tap(self, x, y)
            if (x, y) != rail.CLAIM:
                self.frames[0].hits[2:5] = [
                    hit("6", 192, 125),
                    hit("0/1000", 268, 134),
                    hit("本周经验上限：4000/12000", 650, 134),
                ]

    d = Combined()
    r = configured(
        d, {"warrant_tabs": list(warrant.TABS), "claim_warrant": True, "claim_levels": True}
    )
    r.serial, r.task = "test", "warrant"
    assert warrant.run_warrant(r, tmp_path)[0] == "clicked"
    assert d.bulk_clicked
    assert d.inputs.count(rail.CLAIM) == 1
    assert d.book.latest("level")["state"] == "complete"


@pytest.mark.parametrize(
    "interrupted", ["pending", "receipt", "first_detail", "second_detail"]
)
def test_free_daily_can_resume_its_own_level_receipt_before_mail(
    tmp_path, monkeypatch, interrupted
):
    from tests.msa_replay import mail_menu, page

    class Daily(RailDevice):
        def tap(self, x, y):
            if (x, y) == (1185, 42):
                assert self.book.latest("level")["state"] == "complete"
                self.frames = [
                    mail_menu(icon("mail", 1019, 187), icon("warrant", 1060, 314))
                ]
            elif (x, y) == (1019, 187):
                inbox = page("删除已读", "暂无可领取附件")
                inbox.hits.append(icon("close", 1185, 42))
                self.frames = [inbox]
            elif (x, y) == (1060, 314):
                self.frames = [book_view(False)]
            else:
                return super().tap(x, y)
            self.inputs.append((x, y))

    monkeypatch.setattr(rail, "USER", tmp_path)
    d = Daily(tmp_path, True)
    r = runner(d)
    row = rail.submit(r, d.book, rail.stable(r))
    if interrupted != "pending":
        rail.record_receipt(d.book, row, reward(True), reward(True))
    if interrupted.endswith("detail"):
        d.frames = [detail(int(interrupted == "second_detail"))]
    r = runner(d)
    assert r.run(["mail", "warrant"]) == "done", d.events[-1]
    assert d.events[-1][1]["status"] == "reconciled"
    assert d.inputs == [rail.CLAIM] + (
        [(1047, 117)] if interrupted.endswith("detail") else []
    ) + [(779, 654), (1185, 42), (1019, 187), (1185, 42), (1060, 314)]
    assert d.book.latest("level")["id"] == row["id"]


@pytest.mark.parametrize(
    "condition",
    [
        "unrelated",
        "wrong_icon",
        "changed_detail",
        "unchecked",
        "other_device",
        "unselected",
        "expired",
    ],
)
def test_unrelated_or_unauthorized_popup_never_closed_by_daily(
    tmp_path, monkeypatch, condition
):
    monkeypatch.setattr(rail, "USER", tmp_path)
    d = RailDevice(tmp_path, True)
    r = runner(d)
    if condition != "unrelated":
        row = rail.submit(r, d.book, rail.stable(r))
        row = rail.record_receipt(d.book, row, reward(True), reward(True))
        if condition == "wrong_icon":
            d.frames[0].rail_drops = ((1, RGB[::-1]), (6, RGB))
        elif condition == "changed_detail":
            d.frames = [detail(1), detail(1), detail(0)]
        elif condition == "expired":
            import json

            row["at"] = "2000-01-01T00:00:00"
            with (tmp_path / "actions.jsonl").open("a", encoding="utf8") as f:
                f.write(json.dumps(row) + "\n")
    else:
        d.frames = [reward(True)]
    previous = d.inputs.copy()
    r = runner(d, condition != "unchecked")
    if condition == "other_device":
        r.serial = "different"
    assert (
        r.run(["mail"] if condition == "unselected" else ["mail", "warrant"])
        == "manual"
    )
    assert d.inputs == previous


def test_level_suffix_ignored_only_when_two_crops_match():
    for wider in ("14", "4"):
        page = book_view()
        page.hits[2] = hit("4", 202, 126)
        warrant.enrich(
            page,
            None,
            lambda box, wider=wider: {
                (168, 104, 46, 45): "14",
                (164, 103, 57, 46): wider,
            }.get(box, ""),
        )
        assert warrant.metadata(page)["level"] == ("14" if wider == "14" else "")


def test_bulk_chronicle_then_first_tab_plain_drop_no_scroll(tmp_path):
    from tests.test_chronicle import log_page

    def xp_page(done):
        page = log_page([0, 1] if done else [])
        page.hits.extend(
            [icon("warrant_close", 1185, 42), icon("warrant_book", 100, 126)]
        )
        if not done:
            page.hits.append(hit("一键收取", 818, 664))
        return page

    def level_page(ready):
        page = book_view(ready)
        page.hits[2:5] = xp_page(True).hits[2:5]
        return page

    class FastClaim(Replay):
        def tap(self, x, y):
            self.inputs.append((x, y))
            if (x, y) == (818, 664):
                self.frames = [xp_page(True)]
            elif (x, y) == (100, 126):
                self.frames = [level_page(True)]
            elif (x, y) == rail.CLAIM:
                self.frames = [
                    View(
                        BASE,
                        [
                            hit("已获得", 640, 194),
                            hit("6", 640, 463),
                            hit("点击空白区域关闭", 640, 664),
                        ],
                        reward_rgb=RGB,
                    )
                ]
            elif (x, y) == (640, 664):
                self.frames = [level_page(False)]
            else:
                pytest.fail(f"Unexpected input {x}, {y}")

        def scroll_warrant(self, *a, **kw):
            pytest.fail("Bulk collection must not page through missions")

    d = FastClaim(xp_page(False))
    r = configured(
        d,
        {
            "warrant_tabs": list(warrant.TABS),
            "claim_warrant": True,
            "claim_levels": True,
        },
    )
    r.serial, r.task = "test", "warrant"
    assert warrant.run_warrant(r, tmp_path)[0] == "clicked"
    assert d.inputs == [(818, 664), (100, 126), rail.CLAIM, (640, 664)]
    row = Ledger("test", None, tmp_path).latest("level")
    assert row["state"] == "complete" and row["submitted"] and "drops" not in row
    assert not any(kind == "warrant" for kind, _ in d.events)
