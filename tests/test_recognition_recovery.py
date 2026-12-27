"""Recognition gaps on the real daily reward and return-home paths."""

from dataclasses import replace

import pytest

from msa import combat_nav
from msa.flow import Manual, TaskOptions
from msa.pipeline import PipelineSession, execute_graph, run_pipeline
from msa.vision import View
from tests import pipeline_daily_replay as daily
from tests import pipeline_enter_replay as nav
from tests import test_pc_repeat_nav as pc_nav
from tests.msa_replay import training, warrant_frame


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("gap", ["black", "missing", "transition", "moving", "purchase"])
def test_mail_reward_rechecks_dismiss_after_gap(tmp_path, pc, gap):
    ready = daily.mail_view(pc=pc)
    reward = replace(daily.reward_view(), pc=pc)
    title, close = reward.hits
    x, y = close.point
    moved = replace(reward, hits=[title, daily.hit(close.text, x + 3, y)])
    if gap == "black":
        frames = [reward, View(reward.size, [], pc=pc, dark=True), reward, moved]
    elif gap == "missing":
        frames = [reward, replace(reward, hits=[title]), reward, moved]
    elif gap == "transition":
        frames = [reward, replace(reward, transition=True), reward, moved]
    elif gap == "moving":
        sliding = replace(reward, hits=[title, daily.hit(close.text, x + 60, y)])
        frames = [reward, sliding] * 10
    else:
        purchase = replace(reward, hits=[title, close, daily.hit("购买", 650, 355)])
        frames = [reward, purchase, reward, moved]

    def on_input(_action, device):
        device.frames = frames if len(device.inputs) == 1 else [daily.mail_view(pc=pc, empty=True)]

    runner, device, _, _ = daily._make_runner(
        [ready], is_pc=pc, on_input=on_input, options=TaskOptions(claim_mail=True)
    )
    status = run_pipeline(runner, {"op": "run", "tasks": ["mail"]}, root=tmp_path)
    claim = ready.single("mail_all").point
    if gap in ("black", "missing", "transition"):
        assert status == "done"
        assert device.inputs == [claim, (x + 3, y)]
    else:
        assert status == "manual"
        assert device.inputs == [claim]


@pytest.mark.parametrize("pipeline", [False, True])
@pytest.mark.parametrize("page", ["signin", "training", "warrant", "mailbox", "mail_icon"])
def test_android_return_home_reacquires_initially_missing_close(tmp_path, pipeline, page):
    if page == "mailbox":
        mailbox = nav._android_mailbox(with_close=False)
        frames = [mailbox, nav._text_view(), mailbox, mailbox]
        expected = "back"
    else:
        if page == "signin":
            first = daily.activity_view("开幕签到", "今日可领")
        elif page == "mail_icon":
            first = nav._android_mailbox(with_close=False)
        elif page == "training":
            first = training()
        else:
            first = warrant_frame("season")
        icon = "warrant_close" if page == "warrant" else "close"
        frames = [first] + [
            replace(first, hits=[*first.hits, nav._icon(icon, x, 42)])
            for x in (1185, 1188)
        ]
        expected = (1188, 42)
    runner, dev, _ = nav._make_runner([*frames, nav._android_home()])
    runner.task = "enter"
    if pipeline:
        session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["enter"]})
        ok, session = execute_graph(
            session, "Android_ReturnHome", {}, nav._registry(), pipeline_dir=nav._pipeline_dir(tmp_path)
        )
        assert ok and session.error is None
    else:
        runner.return_home()
    assert dev.taps == [expected]


def test_android_mailbox_back_allows_multiple_labels_when_title_is_missing():
    footer = daily.hit("删除已读", 111, 661)
    empty = daily.hit("暂无邮件", 640, 360)
    first = View((1280, 720), [footer, daily.hit("邮件列表", 110, 130), empty])
    fresh = replace(first, hits=[daily.hit("邮件列表", 113, 130), empty, footer])
    runner, device, _ = nav._make_runner([first, fresh, nav._android_home()])
    runner.return_home()
    assert device.taps == ["back"]


@pytest.mark.parametrize("change", ["page", "prompt", "unstable"])
def test_android_exit_aborts_on_changed_or_unstable_page(change):
    first = nav._android_mailbox(with_close=False)
    if change == "page":
        frames = [nav._android_signin(), nav._android_signin()]
    elif change == "prompt":
        frames = [replace(first, hits=[*first.hits, daily.hit("确认", 640, 355)]), first, first]
    else:
        frames = [nav._text_view(), first] * 5
    runner, device, _ = nav._make_runner([first, *frames])
    with pytest.raises(Manual):
        runner.return_home()
    assert not device.taps


@pytest.mark.parametrize("gap", ["missing", "black", "blank"])
def test_pc_stage_recovers_when_first_two_frames_lack_group_tab(gap):
    def growth(y):
        return pc_nav.training(
            ("培养目标", 232, 217), ("培养还需获取资源", 432, 210),
            ("更换培养目标", 982, 555), ("行装整顿", 233, y),
        )

    first = growth(410)
    missing = replace(first, hits=first.hits[:-1])
    second = missing if gap == "missing" else nav._text_view(pc=True, dark=gap == "black")
    target = pc_nav.difficulty()
    runner, taps = pc_nav.replay(
        second, growth(407), first,
        pc_nav.listing(976), pc_nav.listing(976), target,
    )
    runner.task = "practice"
    assert combat_nav.select_stage(runner, missing, pc_nav.NAME) is target
    assert taps == [(233, 410), (1015, 557)]
