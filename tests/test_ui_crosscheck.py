"""Replay missing or conflicting HUD and price evidence without game images."""

from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from msa import combat, entry, pc_gift, pc_hud, pc_ui, pc_weekly, screens
from msa.flow import Manual
from msa.states import identify
from msa.vision import View
from tests.pipeline_daily_replay import _make_runner, activity_view
from tests.pipeline_enter_replay import _android_home, _android_title
from tests.test_daily_e2e import difficulty
from tests.test_pc_layout import city, hit, page
from tests.test_pc_visitors import expanded_office


def keycap():
    image = Image.new("RGB", screens.BASE)
    draw = ImageDraw.Draw(image)
    draw.rectangle((621, 367, 639, 384), outline="white")
    draw.line((628, 371, 628, 380), fill="white")
    draw.line((628, 371, 633, 371), fill="white")
    draw.line((628, 375, 632, 375), fill="white")
    return image


def read_key(box, *_):
    return "F" if box[:2] in ((623, 368), (622, 368)) else ""


@pytest.mark.parametrize("pixel", [True, False])
def test_world_reward_label_can_recover_its_missing_key_before_overlay_check(pixel):
    view = city()
    view.hits.append(hit("领取奖励", 732, 375))
    assert screens.overlay(view)
    pc_ui.enrich(view, keycap() if pixel else Image.new("RGB", screens.BASE),
                 None if pixel else read_key)
    pc_hud.enrich(view)
    assert not screens.overlay(view)
    assert screens.reward_button(view).point == (732, 375)


def test_gate_local_key_read_does_not_require_the_world_anchor_it_establishes():
    # At the gate the standalone Ctrl and sprint legends are visible, while
    # Jump, both mouse labels and the horse caption are missing.
    view = page(("功能轮盘Tab", 1201, 690), ("缓行Ctrl", 1214, 662),
                ("冲刺Shift", 1212, 634), ("Alt", 1225, 68),
                ("Enter", 84, 687), ("开启历练", 732, 375))
    assert not pc_hud.world_anchor(view)
    pc_ui.enrich(view, Image.new("RGB", screens.BASE), read_key)
    pc_hud.enrich(view)
    assert pc_hud.interaction(view, "开启历练").point == (732, 375)


@pytest.mark.parametrize("risk", ["确认", "消耗：30", "取消", "支付", "领取奖励"])
def test_reward_prompt_does_not_override_an_actual_dialog(risk):
    view = city()
    view.hits.extend([hit("领取奖励", 732, 375), hit(risk, 754, 507)])
    pc_ui.enrich(view, keycap(), read_key)
    pc_hud.enrich(view)
    assert screens.overlay(view)
    assert not screens.reward_button(view)
    assert not pc_hud.world_anchor(view)


@pytest.mark.parametrize("risk", [None, "提示", "确定", "充值", "花费", "退出历练"])
def test_weekly_reward_prompt_does_not_authorize_input_behind_dialog(risk):
    view = page(("历练完成", 74, 180), ("Esc", 46, 60), ("领取奖励", 732, 375))
    if risk:
        view.hits.append(hit(risk, 640, 230))
    image = keycap()
    pc_ui.enrich(view, image)
    pc_hud.enrich(view)
    expected = None if risk else ("prompt", 732, 375)
    assert pc_weekly._target(view, image, pc_weekly.ORB_STAGE) == expected


@pytest.mark.parametrize("edge,expected", [
    ((117, 116, 117), True), ((117, 83, 117), True),
    ((50, 220, 50), False), ((65, 60, 65), False),
])
def test_office_key_uses_the_edge_across_area_scaling(edge, expected):
    image = Image.new("RGB", screens.BASE)
    image.paste(keycap().crop((619, 365, 641, 386)), (619, 390))
    for row, gray in zip((6, 9, 13), edge, strict=True):
        image.putpixel((639, 390 + row), (gray,) * 3)
    assert pc_ui._f_keycap(page(), image, 400) is expected


@pytest.mark.parametrize("rows", [(350,), (350, 400), (400,), ()])
def test_office_wrong_row_keycap_vetoes_ocr_even_when_border_is_missing(rows):
    view = expanded_office(*rows, extra=(("F", 630, 400),))
    if 350 in rows:
        assert not pc_gift.office_action(view)
    else:
        assert pc_gift.office_action(view)[0] == "F"


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("risk", ["提示", "确定", "花费60晶体"])
def test_daily_sign_rejects_dialog_appearing_above_the_same_card(pc, risk):
    first = activity_view("开幕签到", pc=pc)
    first.hits.append(hit("待领取", 696, 629))
    assert first.sign_status == "available"
    other = replace(first, hits=[*first.hits, hit(risk, 640, 390)])
    runner, device, _, _ = _make_runner([other, first, first], is_pc=pc)
    with pytest.raises(Manual):
        runner.press(first, "sign_take", "今日签到")
    assert not device.inputs and not runner.claim_started


@pytest.mark.parametrize("label", ["消耗：.60", "消耗：。60", "消耗：·60", "消耗：.30"])
def test_android_price_with_separator_must_agree_with_full_frame_price(label):
    first = difficulty(90)
    other = replace(first, hits=[*first.hits, hit(label, 1039, 617)])
    runner, device, _, _ = _make_runner([first, other, first, first])
    runner.battle_name = screens.stage_name(first)
    runner.battle_tier = screens.tier(first)
    if label.endswith("30"):
        assert combat.stage(runner) == ((1038, 663), "90/240")
    else:
        with pytest.raises(Manual, match="标价"):
            combat.stage(runner)
    assert not device.inputs


def pc_title(*prompts):
    return page(("公告", 1237, 180), ("设置", 1237, 247), ("登出", 1237, 313),
                ("修复", 1237, 381), ("点击进入", 1230, 651), *prompts)


def test_pc_title_start_in_sidebar_only_waits():
    view = pc_title()
    assert view.on_title and not view.single("start")
    assert identify(view).mode == "wait"


@pytest.mark.parametrize("text,icon", [("点击进入", ""), ("CLICKTOSTART", "start")])
def test_pc_title_reacquires_only_the_center_prompt_alongside_sidebar(text, icon):
    first = pc_title((text, 640, 509, icon))
    last = pc_title((text, 644, 510, icon))
    runner, device, _, _ = _make_runner([pc_title(), first, last], is_pc=True)
    assert runner.press(first, "start", "开始游戏") is last
    assert device.inputs == [(644, 510)]


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("risk", ["提示", "确定", "花费60晶体", "充值"])
def test_start_prompt_behind_a_dialog_never_accepts_the_dialog(pc, risk):
    first = pc_title(("点击进入", 640, 509)) if pc else _android_title(640, 535)
    covered = replace(first, hits=[*first.hits, hit(risk, 640, 512)])
    assert first.single("start") and not covered.single("start")
    runner, device, _, _ = _make_runner([covered], is_pc=pc)
    with pytest.raises(Manual):
        runner.press(first, "start", "开始游戏")
    assert not device.inputs


def identity_page(x=1123):
    return View(screens.BASE, [hit("角色身份", 153, 31), hit("同谋", 1007, 662),
                               hit("角色身份", x, 41, "inner_home")])


def test_android_exit_waits_for_identity_to_recover_before_using_latest_home():
    first, last = identity_page(), identity_page(1127)
    gap = replace(first, hits=[first.hits[0], first.hits[2]])
    assert first.scene == "gift_identity" and gap.scene == "inner_page"
    runner, device, _, _ = _make_runner([gap, first, last, _android_home()])
    assert entry.unwind(runner, first).scene == "home"
    assert device.inputs == [(1127, 41)]


@pytest.mark.parametrize("change", ["missing", "heading", "page"])
def test_android_exit_never_uses_an_unverified_or_changed_subpage(change):
    first = identity_page()
    if change == "page":
        frames = [_android_home(), first, first]
    else:
        heading = "角色身份" if change == "missing" else "其他页面"
        gap = View(screens.BASE, [hit(heading, 153, 31), hit(heading, 1123, 41, "inner_home")])
        assert gap.scene == "inner_page"
        frames = [gap] if change == "missing" else [gap, first, first]
    runner, device, _, _ = _make_runner(frames)
    with pytest.raises(Manual):
        entry.unwind(runner, first)
    assert not device.inputs
