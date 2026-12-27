import json

import pytest
from PIL import Image

from msa import coffee, coffee_nav, failure_trace, screens
from msa.dungeons import GROUPS, card_controls, energy_cost
from msa.flow import Manual
from msa.page_readiness import check_content
from msa.states import identify
from msa.vision import View
from tests.coffee_replay import menu
from tests.gift_replay import GUEST, grid, profile
from tests.msa_replay import mail_menu, training, warrant_frame
from tests.pipeline_daily_replay import (
    _make_runner,
    estate_board,
    hit,
    mail_view,
    pc_esc_menu_view,
    pc_estate_board,
)
from tests.pipeline_warrant_replay import (
    _android_roam_view,
    _pc_roam_guide_view,
    _pc_roam_training_view,
    _pc_warrant_log,
)


def _screen(*, loaded=False):
    frame = Image.new("RGB", screens.BASE, "#141827")
    frame.paste("white", (80, 25, 200, 55))
    frame.paste("silver", (640, 346, 660, 366))  # spinner
    if loaded:
        for x in range(100, 1100, 215):
            for y in (165, 305, 435):
                frame.paste("silver", (x, y, x + 130, y + 80))
    return frame


@pytest.mark.parametrize(
    "view",
    [
        mail_menu(), pc_esc_menu_view(), mail_view(), mail_view(pc=True),
        estate_board(), pc_estate_board(), warrant_frame(), _pc_warrant_log(),
        _android_roam_view(has_row=False), _pc_roam_guide_view(has_row=False),
        menu(coffee.STAGES["intro"]), profile(GUEST), grid(),
    ],
)
def test_heading_and_spinner_do_not_authorize_use_of_a_blank_page(view):
    waiting = check_content(view, _screen())
    assert waiting.transition and waiting.pc == view.pc
    assert not waiting.hits
    assert waiting.pending_content.hits == tuple(view.hits)
    state = identify(waiting)
    assert state.mode == "wait" and waiting.pending_content.reason in state.label
    assert check_content(view, _screen(loaded=True)) is view


@pytest.mark.parametrize("make", [training, _pc_roam_training_view])
@pytest.mark.parametrize("entry", ["未解锁", "前往"])
def test_training_waits_for_a_complete_card_even_on_a_textured_background(make, entry):
    view = make()
    frame = _screen(loaded=True)
    spec = GROUPS["daily"]
    name = next(iter(spec["stages"]))
    cx, cy, bx, by = card_controls(view, spec["layout"], 500, 180)
    for element in (hit(name, 500, 180), hit(str(energy_cost(name)), cx, cy), hit(entry, bx, by)):
        waiting = check_content(view, frame)
        assert waiting.transition and "副本卡片" in waiting.pending_content.reason
        view.hits.append(element)
    assert check_content(view, frame) is view


@pytest.mark.parametrize("make", [training, _pc_roam_training_view])
def test_growth_plan_shares_training_sidebar_but_needs_its_own_body(make):
    view = make()
    frame = _screen(loaded=True)
    view.hits.append(hit("培养还需获取资源", 433, 210))
    assert check_content(view, frame).transition
    view.hits.append(hit("更换培养目标", 981, 554))
    assert check_content(view, frame) is view


def test_only_an_explicit_empty_message_survives_a_blank_mail_body():
    text = mail_view(empty=True)
    dim = mail_view(pc=True, empty=True)
    assert check_content(text, _screen()) is text
    assert check_content(dim, _screen()).transition


def _city_tasks(*extra):
    return View(screens.BASE, [
        hit("城中动向", 155, 31), hit("万能事务", 163, 55),
        hit("咖啡工坊", 183, 566), hit("红藤秘弈", 689, 566), *extra,
    ])


@pytest.mark.parametrize("restored", [False, True])
def test_reconnect_after_selecting_shop_only_waits_for_map(restored):
    # MuMu left the whole task list visible under the spinner for 30 seconds.
    frame = _screen(loaded=True)
    tasks = check_content(_city_tasks(), frame)
    pending = check_content(_city_tasks(hit("网络重新连接中", 635, 443)), frame)
    assert not pending.hits and pending.pending_content.scene == "city_tasks"
    assert identify(pending).mode == "wait"
    travel = View(screens.BASE, [
        hit("相关活动地点", 123, 128), hit("咖啡工坊", 140, 225),
        hit("奖励预览", 840, 507), hit("快速移动", 995, 663),
    ])
    frames = [tasks, tasks, pending, pending]
    if restored:
        frames.append(travel)
    runner, device, *_ = _make_runner(frames)
    runner.task = "activity"
    if restored:
        assert coffee_nav.route_to_shop(runner, tasks) is travel
    else:
        with pytest.raises(Manual, match="网络重新连接中"):
            coffee_nav.route_to_shop(runner, tasks)
    assert device.inputs == [(183, 566)]


@pytest.mark.parametrize("pc", [False, True])
def test_reconnect_waits_on_other_pages_but_never_hides_relogin(pc):
    frame = _screen(loaded=True)
    view = View(screens.BASE, [hit("网络重新连接中…", 638, 444)], pc=pc)
    assert check_content(view, frame).transition
    view.hits.append(hit("网络波动，连接已断开，请重新登录", 638, 338))
    state = identify(check_content(view, frame))
    assert state.key == "relogin" and state.mode == "manual"


def test_incomplete_menu_breaks_a_pair_and_discards_the_first_position():
    left_only = _screen(loaded=True)
    left_only.paste("black", (800, 120, 1230, 580))
    loading = check_content(mail_menu(), left_only)
    assert loading.transition
    ready = _screen(loaded=True)
    frames = [loading]
    for x in (305, 309):
        view = mail_menu()
        view.hits[-1] = hit("待办事项", x, 314)
        frames.append(check_content(view, ready))
    runner, device, *_ = _make_runner(frames)
    runner.task = "battle"
    runner.press(mail_menu(), "guide", "待办事项")
    assert device.captures == 3
    assert device.inputs == [(309, 314)]


@pytest.mark.parametrize("payment", [False, True])
def test_persistent_gap_or_payment_prompt_cannot_be_clicked(payment):
    view = mail_menu(hit("是否支付", 640, 360)) if payment else mail_menu()
    frame = check_content(view, _screen())
    if payment:
        assert frame is view and screens.overlay(frame)
    runner, device, *_ = _make_runner([frame])
    runner.task = "battle"
    with pytest.raises(Manual):
        runner.press(mail_menu(), "guide", "待办事项")
    assert device.inputs == []
    assert device.captures == (1 if payment else 5)


def test_wait_reason_and_non_actionable_hits_are_saved_with_original_scene_mask(tmp_path):
    runner, *_ = _make_runner([])
    frame = _screen()
    waiting = check_content(mail_menu(hit("角色昵称", 145, 41)), frame)
    with failure_trace.recording(failure_trace.FailureTrace(runner, tmp_path, "run")):
        failure_trace.observed(frame, waiting)
        failure_trace.fail("manual", "菜单未展开", task="battle")
    path, = tmp_path.glob("failures/*/recognition.json")
    data, = json.loads(path.read_text(encoding="utf-8"))["frames"]
    assert data["scene"] == "world_loading" and data["pending_scene"] == "menu"
    assert data["waiting_for"] == waiting.pending_content.reason
    assert "待办事项" in [item["text"] for item in data["hits"]]
    assert "角色昵称" not in str(data)
    with Image.open(path.parent / data["image"]) as image:
        assert image.getpixel((145, 41)) == (0, 0, 0)
