import base64

import pytest
from PIL import Image, ImageDraw

from msa import free_rewards
from msa.ledger import Ledger
from tests.msa_replay import Replay, android_mailbox, hit, page


def popup(number="10", *extra):
    data = page()
    data.hits = [
        hit("已获得", 639, 193),
        hit(number, 640, 463),
        hit("点击空白区域关闭", 640, 664),
        *extra,
    ]
    return data


def mail():
    return android_mailbox()


def empty():
    return page("邮件", "暂无可领取附件", "删除已读")


def test_wait_for_popup_after_receive_all_button_dimmed(tmp_path):
    r = Replay(mail(), mail(), mail(), empty(), empty(), popup(), popup(), empty())
    assert r.run("mail") == "done" and r.inputs == [(338, 661), (640, 664)]
    report = [event for label, event in r.events if label == "free_receipt"]
    assert report == [{"scope": "mail", "name": "邮件附件", "counts": [10]}]
    book = Ledger("test", lambda *args, **kw: None, tmp_path)
    free_rewards.record(book, **report[0])
    receipt = book.latest("free")
    assert (
        receipt["state"] == "complete"
        and receipt["drops"] == [10]
        and receipt["task"]["tab"] == "mail"
    )
    assert r.events[-1][1]["status"] == "done"


def test_resuming_at_unambiguous_receipt_never_reissues_mail():
    r = Replay(popup(), popup(), empty())
    assert r.run("mail") == "done"
    assert r.inputs == [(640, 664)]
    assert [data["scope"] for k, data in r.events if k == "free_receipt"] == [
        "previous"
    ]
    assert r.events[-1][1]["status"] == "empty"


@pytest.mark.parametrize(
    "blocker",
    ["确认", "购买", "重新挑战", "点击空白区域关闭", "选择道具", "账号在其他设备登录"],
)
def test_never_dismiss_claim_or_selection_dialog(blocker):
    bad = popup("10", hit(blocker, 643, 373))
    r = Replay(bad)
    assert r.run("mail") == "manual" and not r.inputs
    r = Replay(popup(), bad)
    assert r.run("mail") == "manual" and not r.inputs


def test_unstable_or_ambiguous_amount_is_not_counted():
    alternate = popup("1")
    assert free_rewards.confirmed_counts(popup(), alternate) == []
    two = popup("10", hit("20", 760, 463))
    assert free_rewards.confirmed_counts(two, two) == []
    r = Replay(popup(), alternate, empty())
    assert r.run("mail") == "done"
    assert [data["counts"] for k, data in r.events if k == "free_receipt"] == [[]]


@pytest.mark.parametrize("interrupt", [popup("10", hit("选择道具", 640, 400)), empty()])
def test_receipt_never_resumes_across_an_unrelated_dialog_or_page(interrupt):
    replay = Replay(mail(), mail(), mail(), popup(), interrupt, popup(), popup(), empty())
    assert replay.run("mail") == "manual"
    assert replay.inputs == [(338, 661)]
    assert not any(kind == "free_receipt" for kind, _ in replay.events)


def test_no_duplicate_for_stalled_receipt():
    r = Replay(mail(), mail(), mail(), popup())
    assert r.run("mail") == "manual"
    assert r.inputs == [(338, 661), (640, 664)]


def test_item_evidence_keeps_only_stable_card_with_independent_count(tmp_path):
    def sample(body="blue", outside="black", extra=False, number="1"):
        screen = Image.new("RGB", (1280, 720), "black")
        draw = ImageDraw.Draw(screen)
        draw.rectangle((590, 352, 639, 451), fill=body)
        draw.rectangle((637, 457, 644, 470), fill="white")
        draw.rectangle((45, 675, 220, 719), fill=outside)
        if extra:
            draw.rectangle((752, 457, 767, 470), fill="white")
        view = popup(number)
        free_rewards.read_center_count(
            view, screen, lambda b: pytest.fail("duplicate OCR")
        )
        return view

    first = sample()
    second = sample(outside="red")
    icon = free_rewards.confirmed_icon(first, second)
    pixels = base64.b64decode(icon)
    assert len(pixels) == 40 * 40 * 3
    assert pixels[:3] == bytes([0, 0, 255]) and pixels[-3:] == bytes(3)
    assert icon == free_rewards.confirmed_icon(first, first)
    assert not free_rewards.confirmed_icon(first, sample("red"))
    assert not free_rewards.confirmed_icon(first, sample(number="2"))
    assert not free_rewards.confirmed_icon(first, sample(extra=True))
    assert not free_rewards.confirmed_icon(sample("black"), sample("black"))
    assert not free_rewards.confirmed_counts(sample(extra=True), sample(extra=True))
    r = Replay(mail(), mail(), mail(), first, second, empty())
    assert r.run("mail") == "done"
    report = next(event for kind, event in r.events if kind == "free_receipt")
    assert report["icon"] == icon
    book = Ledger("test", lambda *args, **kw: None, tmp_path)
    free_rewards.record(book, **report)
    assert book.latest("free")["icon"] == icon


def test_mail_requires_return_after_pop_up():
    r = Replay(mail(), mail(), mail(), popup(), popup(), mail())
    assert r.run("mail") == "manual"
    assert r.inputs == [(338, 661), (640, 664)]


def test_persistently_empty_after_tap_waits_for_optional_reward():
    r = Replay(mail(), mail(), mail(), empty())
    assert r.run("mail") == "done"
    assert len(r.inputs) == 1 and r.now >= 3
    assert "未读到物品明细" in r.events[-1][1]["message"]


@pytest.mark.parametrize(
    "scenario", ["one", "disagree", "misread", "partial", "two", "blocked"]
)
def test_small_digit_requires_one_footer_and_two_matching_local_reads(scenario):
    img = Image.new("RGB", (1280, 720), "black")
    draw = ImageDraw.Draw(img)
    draw.rectangle((637, 457, 644, 470), fill="white")
    if scenario == "two":
        draw.rectangle((743, 457, 750, 470), fill="white")
    view = popup()
    view.hits.pop(1)
    if scenario == "partial":
        view.hits.append(hit("?", 641, 464, 0.57))
    if scenario == "blocked":
        view.hits.append(hit("确认兑换", 640, 430))
    answers = iter(
        ["10" if scenario == "misread" else "1", "7" if scenario == "disagree" else "1"]
    )
    free_rewards.read_center_count(view, img, lambda box: next(answers))
    assert free_rewards.confirmed_counts(view, view) == (
        [1] if scenario == "one" else []
    )
