"""Replay free submissions, then exercise handoff through the real queue."""

from dataclasses import replace

import pytest

from msa import coffee, gifting, screens, warrant, warrant_rewards
from msa.flow import Manual, TaskOptions
from msa.ledger import Ledger, exclusive
from msa.pipeline import run_pipeline
from msa.vision import View
from tests.pipeline_daily_replay import _make_runner, hit, mail_view, pc_esc_menu_view
from tests.pipeline_warrant_replay import _android_home, _pc_warrant_log
from tests.test_chronicle import log_page
from tests.test_level_rewards import book_view, icon
from tests.test_navigation_continuity import control
from tests.test_queue_options import GIFT, PEAK


def claim_page(pc, target, shift=0):
    if target == "mail":
        page = control(pc, "mail_all", shift)
        return page, page.single("mail_all").point
    if target == "warrant":
        page = _pc_warrant_log() if pc else log_page()
        if not pc:
            page.hits.append(icon("warrant_close", 1185, 42))
        x, y = (937, 658) if pc else (818, 664)
        page.hits.append(hit("一键收取", x + shift, y))
    else:
        page = View(screens.BASE, [
            hit("侦探行令", 97, 32), hit("行录", 100, 52),
            icon("warrant_log", 592, 42), hit("等级购买", 919, 181),
        ], pc=True) if pc else book_view(None)
        x, y = (937, 658) if pc else warrant_rewards.CLAIM
        page.hits.append(icon("rail_collect", x + shift, y, "一键收取"))
    return page, (x + shift, y)


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("target", ["mail", "warrant", "level"])
@pytest.mark.parametrize("prompt", ["花费60晶体", "提示", "确定", "是否购买", None])
def test_free_claim_rejects_a_dialog_but_recovers_after_a_blank(tmp_path, pc, target, prompt):
    first, _ = claim_page(pc, target)
    moving, _ = claim_page(pc, target, 1)
    last, point = claim_page(pc, target, 4)
    # Later clean frames must not authorize a click past an identified dialog.
    second = (replace(first, hits=[*first.hits, hit(prompt, 640, 390)])
              if prompt else View(screens.BASE, [], pc=pc))
    runner, device, _, _ = _make_runner(
        [second, moving, last], is_pc=pc, serial="pc-cn-test" if pc else "emu-1",
        options=TaskOptions(claim_warrant=True, warrant_tabs=tuple(warrant.TABS), claim_levels=True),
    )
    runner.task = "mail" if target == "mail" else "warrant"
    ledger = Ledger(runner.serial, runner.emit, tmp_path)

    def submit():
        if target == "mail":
            runner.press(first, "mail_all", "领取附件")
        elif target == "warrant":
            warrant.collect_all(runner, first)
        else:
            with exclusive(tmp_path):
                state = warrant_rewards.inspect(first, require_stats=False)
                warrant_rewards.submit(runner, ledger, state, quick=True)

    if prompt:
        with pytest.raises(Manual):
            submit()
        assert not device.inputs and not runner.claim_started
        assert ledger.latest("level") is None
    else:
        submit()
        assert device.inputs == [point]


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("kind", ["gift", "coffee"])
@pytest.mark.parametrize("followed_by_mail", [False, True])
def test_manual_result_is_independent_of_queue_position(
    tmp_path, monkeypatch, pc, kind, followed_by_mail,
):
    menu = pc_esc_menu_view() if pc else _android_home(in_menu=True)
    if not pc:
        menu.hits.append(icon("mail", 942, 218, "邮箱"))
    mail = menu.single("mail").point

    def on_input(action, device):
        assert action == ("tap", *mail)
        device.frames = [mail_view(empty=True, pc=pc)]

    runner, device, events, _ = _make_runner(
        [menu], is_pc=pc, serial="pc-cn-test" if pc else "emu-1", on_input=on_input,
    )
    device.close_game = lambda: device.inputs.append("exit")

    def interrupted(*args):
        raise Manual("当前页面信息不完整，未提交")

    monkeypatch.setattr(gifting if kind == "gift" else coffee, "run", interrupted)
    result = run_pipeline(runner, {
        "op": "run", "tasks": [kind, "mail"] if followed_by_mail else [kind],
        "activities": {kind: GIFT if kind == "gift" else PEAK}, "closeAfterRun": True,
    }, root=tmp_path)
    terminal = [(data["task"], data["status"]) for event, data in events
                if event == "task" and data["status"] != "running"]
    expected = [("enter", "done"), (kind, "manual")]
    if followed_by_mail:
        expected.append(("mail", "empty"))
    assert terminal == expected
    assert result == "manual"
    assert device.inputs == ([mail] if followed_by_mail else [])
