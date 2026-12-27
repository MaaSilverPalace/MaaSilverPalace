"""Android mailbox footer replays, with OCR results in normalized coordinates."""

from dataclasses import replace

import pytest

from msa import screens
from msa.flow import Manual, TaskOptions
from msa.pipeline import run_pipeline
from msa.vision import Hit, View
from tests.pipeline_daily_replay import _make_runner, activity_view, hit, mail_view


def footer(anchor, x=338, y=661):
    # A template independently confirms the panel when one OCR label is missing.
    landmark = hit("邮件", 118, 45) if anchor == "title" else hit("删除已读", 111, 661)
    return View(screens.BASE, [
        landmark, hit("领取全部", x, y, .98), Hit.template("mail_context", (71, 26, 98, 37), .97),
    ])


@pytest.mark.parametrize("anchor", ["title", "delete"])
@pytest.mark.parametrize("claim", [False, True])
def test_mail_pipeline_verifies_a_partial_footer_before_claiming(tmp_path, anchor, claim):
    first, last = footer(anchor), footer(anchor, 342, 663)

    def submitted(_action, device):
        # A lingering button after submission must not trigger another claim.
        device.frames = [last, last, mail_view(empty=True)]

    runner, device, events, _ = _make_runner(
        [first, first, last], options=TaskOptions(claim_mail=claim), on_input=submitted,
    )
    assert run_pipeline(runner, {"op": "run", "tasks": ["mail"]}, root=tmp_path) == "done"
    assert device.inputs == ([(342, 663)] if claim else [])
    assert events[-1][1]["status"] == ("done" if claim else "available")


@pytest.mark.parametrize("anchor", ["title", "delete"])
@pytest.mark.parametrize("gap", ["label", "blank", "transition", "moving"])
def test_mail_reacquires_after_interruption_and_uses_the_last_stable_position(anchor, gap):
    first = footer(anchor)
    landmark, _, template = first.hits
    interruption = {
        "label": replace(first, hits=[landmark, template]),
        "blank": View(screens.BASE, []),
        "transition": replace(first, transition=True),
        "moving": footer(anchor, 318),
    }[gap]
    # Even a return to within 2 px of the initial hit needs a fresh pair.
    last = footer(anchor, 344, 663)
    frames = [interruption, footer(anchor, 340), last]
    runner, device, _, _ = _make_runner(frames)
    runner.task = "mail"
    assert runner.press(first, "mail_all", "领取附件", bottom=.42) is last
    assert device.inputs == [(344, 663)] and device.captures == len(frames)
    with pytest.raises(Manual, match="不重复"):
        runner.press(last, "mail_all", "领取附件", bottom=.42)
    assert device.inputs == [(344, 663)]


@pytest.mark.parametrize("problem", [
    "moving", "duplicate", "body", "wrong_row", "no_landmark", "no_header", "delete", "weak",
])
def test_mail_never_uses_an_unverified_or_moving_footer(problem):
    first = footer("title")
    title, claim, template = first.hits
    if problem == "moving":
        frames = [footer("title", x) for x in (316, 356) * 5]
    else:
        page = {
            "duplicate": replace(first, hits=[*first.hits, hit("一键收取", 810, 654)]),
            "body": footer("title", 1050, 660),
            "wrong_row": replace(first, hits=[*first.hits, hit("删除已读", 101, 578)]),
            "no_landmark": replace(first, hits=[claim]),
            "no_header": replace(first, hits=[hit("删除已读", 111, 661), claim]),
            "delete": footer("title", 111),
            "weak": replace(first, hits=[title, replace(claim, score=.61), template]),
        }[problem]
        frames = [page]
    runner, device, _, _ = _make_runner(frames)
    runner.task = "mail"
    with pytest.raises(Manual):
        runner.press(first, "mail_all", "领取附件", bottom=.42)
    assert not device.inputs and not runner.claim_started and device.captures <= 6


@pytest.mark.parametrize("change", ["overlay", "cost", "empty", "other_page"])
def test_mail_stops_on_a_changed_target_even_if_the_original_control_returns(change):
    first = footer("delete")
    other = {
        "overlay": replace(first, hits=[*first.hits, hit("确认", 640, 355)]),
        "cost": replace(first, hits=[*first.hits, hit("花费60晶体", 640, 355, .70)]),
        "empty": mail_view(empty=True),
        "other_page": activity_view("开幕签到", "今日可领"),
    }[change]
    runner, device, _, _ = _make_runner([other, first, first])
    runner.task = "mail"
    with pytest.raises(Manual):
        runner.press(first, "mail_all", "领取附件", bottom=.42)
    assert not device.inputs and not runner.claim_started
