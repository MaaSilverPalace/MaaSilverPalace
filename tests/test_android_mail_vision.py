"""Replay Android mailbox OCR with source-sized label brightness samples."""

from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from msa import screens
from msa.flow import Manual
from msa.pipeline import PipelineSession, execute_graph
from msa.vision import Hit, View, Vision
from tests.pipeline_daily_replay import (
    _daily_registry,
    _make_runner,
    _prepare_daily_pipeline_dir,
    hit,
)


def _mail_panel(size, *, rendered, disabled):
    """Represent list cards, the reading pane and footer without real mail."""
    frame = Image.new("RGB", screens.BASE, "#171b29")
    draw = ImageDraw.Draw(frame)
    draw.rectangle((60, 18, 196, 72), fill="white")
    draw.rectangle((45, 637, 177, 695), fill="white")
    draw.rectangle((243, 637, 430, 695), fill="#777777" if disabled else "white")
    if rendered:
        for y in (112, 217, 322, 427):
            draw.rectangle((64, y, 415, y + 88), fill="#494459")
            draw.rectangle((98, y + 25, 322, y + 37), fill="#ddd5be")
        draw.rectangle((461, 107, 1206, 579), fill="#e3dbc6")
        for y in (154, 192, 230):
            draw.rectangle((510, y, 983, y + 9), fill="#676068")
    return frame.resize(size)


def read_frame(labels, local, *, size=screens.BASE, line=None, rendered=True, disabled=False):
    from maa.pipeline import JRecognitionType

    vision = Vision.__new__(Vision)
    vision.edges = vision.menu_icons = {}
    vision.templates = {"mail_context": (71, 26, 169, 63, 1280, 720)}
    vision.daylight_menu = lambda *_: None
    calls = []

    def recognize(kind, params, data):
        if kind == JRecognitionType.TemplateMatch:
            return [h for h in labels if h.template_match]
        if params.roi == (0, 0, 0, 0):
            return [h for h in labels if not h.template_match]
        calls.append(params.roi)
        if params.only_rec:
            assert line is not None
            return [Hit(line, params.roi, .98)]
        return local

    vision.recognize = recognize
    view = vision.read(_mail_panel(size, rendered=rendered, disabled=disabled))
    return view, calls


@pytest.mark.parametrize("size", [screens.BASE, (1920, 1080)])
@pytest.mark.parametrize("disabled", [False, True])
def test_mounted_footer_without_mail_content_neither_claims_nor_proves_empty(size, disabled):
    view, _ = read_frame([
        hit("邮件", 118, 45), hit("删除已读", 111, 661), hit("领取全部", 338, 661),
    ], [], size=size, rendered=False, disabled=disabled)
    assert view.transition and not view.single("mail_all") and not view.find("mail_empty")
    runner, dev, *_ = _make_runner([view])
    runner.task = "mail"
    with pytest.raises(Manual):
        runner.mail()
    assert not dev.inputs


@pytest.mark.parametrize("label", ["暂无邮件", "暂无可领取附件"])
def test_explicit_empty_inbox_needs_no_list_or_message_body(label):
    view, _ = read_frame([hit("邮件", 118, 45), hit(label, 640, 360)], [], rendered=False)
    assert view.scene == "mailbox" and not view.transition and view.find("mail_empty")
    runner, dev, *_ = _make_runner([view])
    runner.task = "mail"
    assert runner.mail() == ("empty", "无需领取")
    assert dev.captures == 2 and not dev.inputs


@pytest.mark.parametrize("missing", [0, 1, 2])
@pytest.mark.parametrize("size", [screens.BASE, (1920, 1080)])
def test_read_recovers_one_missing_label_with_real_box_and_scaled_coordinates(size, missing):
    labels = [
        hit("邮件", 118, 45), hit("批量删除", 120, 665, .82), hit("领取 全部", 392, 684, .87),
    ]
    recovered = labels.pop(missing)
    view, calls = read_frame(labels, [replace(recovered, score=.93)], size=size)
    assert len(calls) == 1
    x, y, w, h = calls[0]
    assert x < recovered.point[0] < x + w and y < recovered.point[1] < y + h
    assert view.single("mail_all").point == ((392, 684) if size == screens.BASE else (588, 1026))


@pytest.mark.parametrize("local", [
    [], [hit("领取全部", 338, 661, .72)], [hit("领取", 338, 661)],
    [hit("领取全部", 338, 661), hit("一键收取", 365, 661)],
])
def test_crop_does_not_invent_a_button_when_ocr_is_uncertain(local):
    view, _ = read_frame([hit("邮件", 118, 45), hit("删除已读", 111, 661)], local)
    assert view.scene == "mailbox" and not view.single("mail_all")


def test_header_template_and_delete_recover_claim_even_without_ocr_title():
    labels = [Hit.template("mail_context", (71, 26, 98, 37), .97), hit("删除已读", 111, 661)]
    view, calls = read_frame(labels, [hit("领取全部", 344, 663)])
    assert len(calls) == 1 and view.scene == "mailbox"
    assert view.single("mail_all").point == (344, 663)


@pytest.mark.parametrize("size", [screens.BASE, (1920, 1080)])
@pytest.mark.parametrize("title", ["邮件", "公告"])
def test_merged_icon_and_title_are_reread_inside_the_moving_header(size, title):
    labels = [
        hit("合邮件", 128, 48, .86), Hit.template("mail_context", (79, 30, 98, 37), .97),
        hit("领取全部", 347, 666),
    ]
    page, calls = read_frame(labels, [], line=title, size=size)
    assert calls[-1] == (130, 34, 47, 29)
    assert bool(page.single("mail_all")) == (title == "邮件")


@pytest.mark.parametrize("candidate,expected", [
    (hit("领取全部", 344, 663), (344, 663)),
    (hit("领取全部", 391, 663), None),
    (hit("一键领取", 344, 663), None),
])
def test_weak_label_needs_matching_text_and_position_on_local_read(candidate, expected):
    view, _ = read_frame([
        hit("邮件", 118, 45), hit("删除已读", 111, 661), hit("领取全部", 338, 661, .81),
    ], [candidate])
    button = view.single("mail_all")
    assert (button.point if button else None) == expected


@pytest.mark.parametrize("local", [
    [hit("确认", 111, 661)], [hit("花费60晶体", 111, 661, .70)],
    [hit("删除已读", 111, 661), hit("删除已读", 111, 622)],
    [hit("删除已读", 111, 620, .77)],
])
def test_local_conflicts_cannot_be_bypassed_by_missing_delete_fallback(local):
    page, _ = read_frame([
        hit("邮件", 118, 45), Hit.template("mail_context", (71, 26, 98, 37), .97),
        hit("领取全部", 338, 661),
    ], local)
    assert not page.single("mail_all")


@pytest.mark.parametrize("badge", [
    Hit("邮箱", (71, 26, 98, 37), 1, "mail_context"),
    Hit.template("mail_context", (640, 326, 98, 37), .98),
    Hit.template("mail_context", (71, 26, 98, 37), .72),
    hit("邮件详情", 118, 45),
])
def test_only_calibrated_header_qualifies_as_fallback(badge):
    page = View(screens.BASE, [badge, hit("删除已读", 111, 661), hit("领取全部", 338, 661)])
    assert page.single("mail_all") is None


@pytest.mark.parametrize("with_delete", [True, False])
@pytest.mark.parametrize("reference,claim,expected", [
    ("white", "white", "available"), ("white", "#777777", "empty"), ("#777777", "#666666", "wait"),
])
def test_disabled_or_globally_dim_mailbox(with_delete, reference, claim, expected):
    frame = Image.new("RGB", screens.BASE, "#202535")
    labels = [hit("邮件", 118, 45), hit("领取全部", 338, 661)]
    if with_delete:
        labels.append(hit("删除已读", 111, 661))
    else:
        labels.append(Hit.template("mail_context", (71, 26, 98, 37), .97))
    draw = ImageDraw.Draw(frame)
    draw.rectangle((91, 651, 131, 671) if with_delete else (98, 35, 138, 55), fill=reference)
    draw.rectangle((318, 651, 358, 671), fill=claim)
    page = View(screens.BASE, labels)
    Vision.check_empty_mail(page, frame)
    assert bool(page.single("mail_all")) == (expected == "available")
    assert bool(page.find("mail_empty")) == (expected == "empty")


def test_timeout_reports_which_check_failed_without_message_contents(tmp_path):
    page = View(screens.BASE, [
        hit("邮件", 118, 45), hit("删除已读", 111, 661), hit("领取全部", 820, 663),
        hit("私人邮件内容", 910, 310),
    ])
    runner, device, _, _ = _make_runner([page])
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["mail"]})
    session.current_task = "mail"
    ok, session = execute_graph(
        session, "Mail_Read", {"Mail_Read": {"timeout": 120, "rate_limit": 0}},
        _daily_registry(), pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
    )
    assert not ok and isinstance(session.error, Manual) and not device.inputs
    assert "领取文字不在邮箱底栏" in str(session.error) and "私人邮件" not in str(session.error)
