"""Normalized PC observations. No player data or game images are needed."""

from dataclasses import replace
from unittest.mock import Mock

import pytest
from PIL import Image

from msa import (
    combat,
    combat_nav,
    dungeons,
    growth,
    mission,
    party,
    pc_hud,
    pc_ui,
    pc_warrant,
    rewards,
    roam,
    screens,
    vision_fields,
    warrant,
)
from msa.flow import Runner
from msa.states import identify
from msa.vision import Hit, View


def hit(text, x, y, icon=""):
    return Hit(text, (x - 8, y - 4, 16, 8), 1, icon)


def page(*labels):
    return View(screens.BASE, [hit(*a) for a in labels], pc=True)


def city():
    return page(
        ("Enter", 84, 687),
        ("功能轮盘Tab", 1201, 689),
        ("观察", 1223, 549),
        ("召唤马匹", 1211, 578),
        ("跳跃", 1210, 606),
        ("冲刺Shift", 1212, 634),
    )


@pytest.mark.parametrize("grab_y,look_y", [(578, 605), (606, 635)])
def test_indoor_pc_hud_needs_full_set_of_legends_and_no_dialog(grab_y, look_y):
    view = page(
        ("Enter", 70, 687),
        ("Alt", 1224, 68),
        ("功能轮盘Tab", 1201, 689),
        ("缓行Ctrl", 1213, 662),
        ("抓取", 1223, grab_y),
        ("观察", 1223, look_y),
    )
    assert pc_hud.world_anchor(view)
    for i in range(len(view.hits)):
        assert not pc_hud.world_anchor(replace(view, hits=view.hits[:i] + view.hits[i + 1:]))
    assert not pc_hud.world_anchor(replace(view, hits=view.hits + [hit("确认", 640, 200)]))
    pc_hud.enrich(view)
    assert identify(view).key == "home"


@pytest.mark.parametrize("second", ["缓行", "", "其他"])
def test_pc_cafe_recovers_joined_walk_key_only_with_matching_crops(second):
    view = page(("Enter", 81, 687), ("Alt", 1225, 68), ("功能轮盘Tab", 1201, 689),
                ("抓取", 1223, 606), ("观察", 1223, 635), ("缓行Crl", 1213, 662))
    assert not pc_hud.world_anchor(view)
    crops = {(1181, 653): "缓行", (1183, 655): second}
    pc_ui.enrich(view, Image.new("RGB", view.size), lambda roi, *_: crops.get(roi[:2], ""))
    assert bool(pc_hud.world_anchor(view)) == (second == "缓行")


def test_pc_sunlit_gate_after_weekly_return_needs_complete_world_prompt():
    view = page(("Alt", 1225, 68), ("功能轮盘Tab", 1201, 690),
                ("召唤马匹V", 1212, 578), ("冲刺Shift", 1212, 634),
                ("F", 630, 375), ("开启历练", 730, 374))
    assert pc_hud.world_anchor(view)
    for i in range(len(view.hits)):
        assert not pc_hud.world_anchor(replace(view, hits=view.hits[:i] + view.hits[i + 1:]))
    for extra in [hit("F", 629, 371), hit("确认", 640, 365), hit("消耗x60", 620, 350),
                  hit("00:12.24", 620, 105), hit("领取奖励", 730, 374)]:
        assert not pc_hud.world_anchor(replace(view, hits=[*view.hits, extra]))
    faded = replace(view, hits=[*view.hits[:2], *view.hits[4:], hit("Enter", 84, 687),
                                replace(hit("冲刺Shift", 1213, 634), score=.876),
                                replace(hit("缓行Ctrl", 1214, 662), score=.82)])
    assert pc_hud.world_anchor(faded)
    for i in range(len(faded.hits)):
        assert not pc_hud.world_anchor(replace(faded, hits=faded.hits[:i] + faded.hits[i+1:]))
    pc_hud.enrich(view)
    assert identify(view).key == "home"
    assert pc_hud.interaction(view, "开启历练")


def test_glowing_gate_needs_the_complete_split_outdoor_strip():
    # PC after leaving 逃犯的计谋. Only the Ctrl and Shift keycaps
    # survive the glare, while the separate Look row is still visible.
    view = page(("Enter", 85, 687), ("Alt", 1226, 68), ("功能轮盘Tab", 1202, 689),
                ("缓行", 1199, 662), ("观察", 1216, 550), ("Shift", 1225, 634),
                ("Ctrl", 1227, 663), ("V", 1235, 578))
    view.hits[-1] = replace(view.hits[-1], score=.804)
    view.hits[-3] = replace(view.hits[-3], score=.878)
    assert pc_hud.world_anchor(view)
    dim = replace(view, hits=[*view.hits[:-1], replace(view.hits[-1], score=.655)])
    assert not pc_hud.world_anchor(dim)
    dim.hits.append(replace(hit("召映马匹", 1204, 578), score=.738))
    assert pc_hud.world_anchor(dim)
    dim.hits[-1] = hit("召映马匹", 1204, 606)
    assert not pc_hud.world_anchor(dim)
    for i in range(len(view.hits)):
        assert not pc_hud.world_anchor(replace(view, hits=view.hits[:i] + view.hits[i + 1:]))
    for extra in (hit("确认", 640, 220), hit("00:12.24", 620, 105),
                  hit("退出", 50, 50, "battle_exit"), hit("购买", 630, 410)):
        assert not pc_hud.world_anchor(replace(view, hits=[*view.hits, extra]))
    pc_hud.enrich(view)
    assert identify(view).key == "home"


def test_pc_reward_on_bright_paving_allows_split_sprint_and_faint_mount():
    view = page(("Alt", 1225, 68), ("Enter", 83, 687), ("功能轮盘Tab", 1202, 689),
                ("缓行Ctrl", 1214, 662), ("中刺", 1196, 633), ("Shift", 1226, 634),
                ("F", 630, 375), ("领取奖励", 732, 375))
    view.hits[3] = replace(view.hits[3], score=.88)
    view.hits.append(replace(hit("召唤马匹V", 1209, 577), score=.64))
    pc_hud.enrich(view)
    assert identify(view).key == "battle_arrived"
    assert screens.reward_button(view).point == (732, 375)


def test_gate_glare_after_role_change_keeps_three_caption_and_key_pairs():
    view = page(("Enter", 82, 687), ("Alt", 1223, 68),
                ("功能轮盘", 1183, 690), ("Tab", 1226, 690),
                ("缓行", 1198, 662), ("Ctrl", 1229, 662),
                ("冲刺", 1195, 634), ("Shift", 1226, 634))
    assert pc_hud.world_anchor(view)
    for i in range(len(view.hits)):
        assert not pc_hud.world_anchor(replace(view, hits=view.hits[:i] + view.hits[i + 1:]))
    assert not pc_hud.world_anchor(replace(view, transition=True))
    assert not pc_hud.world_anchor(replace(view, hits=[*view.hits, hit("消耗x60", 620, 350)]))


def test_low_contrast_plaza_uses_complete_shift_ctrl_strip_without_clicking_on_partial_evidence():
    view = page(("Alt", 1225, 68), ("缓行Ctrl", 1214, 662), ("中刺Shift", 1213, 634),
                ("观察", 1223, 550), ("召唤马匹V", 1211, 578), ("跳跃", 1206, 606))
    view.hits[-2] = replace(view.hits[-2], score=.78)
    view.hits[-1] = replace(view.hits[-1], score=.71)
    assert pc_hud.world_anchor(view)
    for i in range(len(view.hits)):
        assert not pc_hud.world_anchor(replace(view, hits=view.hits[:i] + view.hits[i + 1:]))
    for text in ("确认", "消耗精力：30", "01:12.83", "击败所有敌人：0/1"):
        assert not pc_hud.world_anchor(replace(view, hits=[*view.hits, hit(text, 640, 350)]))


def test_reflective_floor_requires_independent_outdoor_legends():
    # Only keyboard keycaps survived the whole-frame read on a bright rooftop.
    base = page(("Alt", 1225, 68), ("Enter", 81, 687), ("Shift", 1225, 634),
                ("爱行Ctrl", 1215, 662), ("召净马匹", 1202, 578))
    crops = {
        (1160, 683): "功能轮盘", (1158, 681): "功能轮盘",
        (1185, 655): "缓行", (1183, 653): "缓行",
        (1202, 544): "观察", (1200, 542): "观察",
        (1178, 572): "召唤马匹", (1179, 573): "召唤马匹",
        (1177, 595): "跳跃", (1182, 600): "跳跃",
    }

    def recover(view, readings):
        view = replace(view, hits=view.hits.copy())
        pc_ui.enrich(view, Image.new("RGB", view.size),
                     lambda roi, *_: readings.get(roi[:2], ""))
        pc_hud.enrich(view)
        return identify(view).key == "home"

    assert not pc_hud.world_anchor(base)
    assert recover(base, crops)
    # A bright plaza can leave only Alt/Enter and the truncated Shift
    # keycap. Re-read the captions, never accept that key on its own.
    faded = page(("Alt", 1225, 68), ("Enter", 84, 687), ("Shit", 1223, 634))
    faded.hits[-1] = replace(faded.hits[-1], score=.89)
    assert recover(faded, crops) and not recover(faded, {})
    # Four independently positioned captions suffice, even with a missing
    # mouse or movement label. Two missing rows leave too little evidence.
    for missing in ((1202, 544), (1200, 542), (1179, 573), (1177, 595)):
        assert recover(base, {**crops, missing: ""})
    assert not recover(base, {**crops, (1179, 573): "", (1177, 595): ""})
    for invalid in (
        replace(base, pc=False), replace(base, transition=True),
        replace(base, hits=base.hits[1:]), replace(base, hits=base.hits[:2]),
        replace(base, hits=base.hits + [hit("支付", 640, 350)]),
        replace(base, hits=base.hits + [hit("击败所有敌人：0/1", 155, 228)]),
    ):
        assert not recover(invalid, crops)


def test_plaza_can_lose_enter_and_misread_the_sprint_suffix():
    view = page(("Bnter", 69, 687), ("Alt", 1225, 67), ("功能轮盘Tab", 1201, 689),
                ("缓行", 1198, 661), ("冲刺Shit", 1211, 634), ("召唤马匹V", 1211, 578))
    view.hits[-1] = replace(view.hits[-1], score=.80)
    assert pc_hud.world_anchor(view)
    assert not pc_hud.world_anchor(replace(view, hits=view.hits[2:]))
    assert not pc_hud.world_anchor(replace(view, hits=view.hits + [hit("支付", 640, 380)]))


def test_indoor_lobby_recovers_faded_chat_and_look_but_never_guesses_grab():
    def lobby():
        view = page(("Alt", 1225, 68), ("功能轮盘", 1189, 690),
                    ("冲刺Shift", 1213, 634), ("缓行Ctrl", 1213, 662),
                    ("凯取", 1223, 578))
        view.hits.extend([replace(hit("…Enter", 69, 687), score=.871),
                          replace(hit("观察", 1218, 606), score=.895)])
        return view

    crops = {
        (67, 680): "Enter", (70, 681): "Enter",
        (1201, 598): "观察", (1203, 600): "观察",
    }
    for missing in [None, *crops]:
        view = lobby()
        assert not pc_hud.world_anchor(view)
        pc_ui.enrich(view, Image.new("RGB", view.size),
                     lambda roi, *_, omitted=missing: "" if roi[:2] == omitted else crops.get(roi[:2], ""))
        assert bool(pc_hud.world_anchor(view)) == (missing is None)
        assert not any(h.text == "抓取" for h in view.hits)
        if missing is None:
            for i in range(4):
                assert not pc_hud.world_anchor(replace(view, hits=view.hits[:i] + view.hits[i+1:]))
            for label in ("确认", "支付", "击败所有敌人：1/10", "00:14.01"):
                assert not pc_hud.world_anchor(replace(view, hits=[*view.hits, hit(label, 640, 285)]))


def test_pc_title_logo_needs_the_complete_sidebar_and_unobstructed_title():
    title = page(
        ("白银之城", 632, 329),
        ("公告", 1237, 180),
        ("设置", 1237, 247),
        ("登出", 1237, 313),
        ("修复", 1237, 381),
        ("退出", 1237, 663),
        ("版本号：1.0.0.36", 84, 681),
        ("著作权人：公司", 639, 677),
    )
    assert title.scene == "title" and pc_ui.is_title_logo(title)
    for i in range(len(title.hits)):
        assert not pc_ui.is_title_logo(replace(title, hits=title.hits[:i] + title.hits[i + 1:]))
    for label in ("更新公告", "账号登录", "确认", "CLICK"):
        assert not pc_ui.is_title_logo(replace(title, hits=title.hits + [hit(label, 640, 510)]))
    assert not pc_ui.is_title_logo(replace(title, pc=False))
    prompt = hit("CLICKTOSTART", 640, 509, "start")
    opened = replace(title, hits=title.hits + [prompt])
    assert not pc_ui.is_title_logo(opened)
    assert opened.single("start") is prompt

    # The same animated logo was read three different ways on a cold launch.
    from msa.capabilities import resolve_template

    path, (x, y, *_), _ = resolve_template("title_logo", pc=True)
    image = Image.new("RGB", title.size)
    with Image.open(path) as logo:
        image.paste(logo, (x + 3, y - 2))
    for text in ("白银之城", "门银之城", "门银城"):
        noisy = replace(title, hits=[Hit(text, (500, 281, 280, 98), .68), *title.hits[1:]])
        assert not pc_ui.is_title_logo(noisy)
        vision_fields.recover_navigation_labels(noisy, image, tuple, lambda *_: [], {})
        assert pc_ui.is_title_logo(noisy) and noisy.single("start").point == (643, 328)
        noisy.hits.append(hit("确认", 640, 450))
        assert not noisy.single("start")


def test_pc_monthly_card_distinguishes_claim_from_dismiss():
    card = page(("剩余天数:24", 657, 201), ("点击领取", 639, 565))
    assert identify(card).key == "monthly_card"
    assert not screens.monthly_card_close(card)
    result = page(("剩余天数:24", 657, 201), ("点击空白区域关闭", 640, 564))
    assert identify(result).key == "monthly_card_reward"
    assert not screens.monthly_card_claim(result)
    assert not screens.monthly_card_claim(replace(card, pc=False))
    assert not screens.monthly_card_claim(page(("点击领取", 639, 565)))


def test_pc_city_needs_independent_evidence_and_no_dialog():
    view = city()
    assert pc_hud.world_anchor(view)
    assert not pc_hud.world_anchor(replace(view, pc=False))
    assert not pc_hud.world_anchor(replace(view, hits=view.hits[1:]))
    pc_hud.enrich(view)
    assert identify(view).key == "home"
    for text in ("确认", "是否购买", "击败所有敌人：1/10", "00:14.01"):
        assert not pc_hud.world_anchor(
            replace(view, hits=view.hits + [hit(text, 640, 200)])
        )


@pytest.mark.parametrize("shift", [0, -20])
def test_pc_menu_uses_caption_position_while_tab_splits_after_loading(shift):
    joined, split = city(), city()
    joined.hits[1] = Hit("功能轮盘Tab", (1161, 682, 83, 15), .996)
    split.hits[1] = Hit("功能轮盘", (1160 + shift, 682, 54, 15), 1)
    split.hits.append(Hit("Tab", (1212 + shift, 685, 30, 11), .985))
    for view in (joined, split):
        pc_hud.enrich(view)
        assert pc_hud.world_anchor(view)
    device = Mock(is_pc=True)
    runner = Runner(device, Mock(), Mock(), wait=lambda _: None)
    runner.task = "mail"
    runner.vision.read.return_value = split
    runner.press(joined, "menu", "菜单")
    assert runner.vision.read.call_count == (2 if shift else 1)
    device.back.assert_called_once()
    device.tap.assert_not_called()


@pytest.mark.parametrize(
    "key,hotkey,task",
    [("guide", "F2", "battle"), ("events", "F1", "sign"), ("warrant", "L", "warrant")],
)
def test_pc_shortcut_verifies_home_twice_and_waits_for_destination(key, hotkey, task):
    home = city()
    pc_hud.enrich(home)
    device = Mock(is_pc=True)
    runner = Runner(device, Mock(), Mock(), wait=lambda _: None)
    runner.task = task
    destination = Mock()
    runner.until = Mock(side_effect=[home, destination])
    runner.vision.read.return_value = home
    assert runner.open_page(key, key, {"expected"}) is destination
    device.shortcut.assert_called_once_with(hotkey)
    device.tap.assert_not_called()
    device.back.assert_not_called()
    assert runner.until.call_args.args[0] == {"expected"}

    runner.sent.clear()
    runner.until.side_effect = [home]
    runner.vision.read.return_value = page(("确认", 629, 331))
    with pytest.raises(combat.Manual):
        runner.open_page(key, key, {"expected"})
    device.shortcut.assert_called_once()


@pytest.mark.parametrize("name", ["开启历练", "领取奖励"])
def test_pc_f_interaction_is_not_a_spend_button(name):
    view = city()
    view.hits.append(hit(name, 731, 374))
    assert not pc_hud.interaction(view, name)
    view.hits.append(hit("F", 629, 374))
    pc_hud.enrich(view)
    assert pc_hud.interaction(view, name).point == (731, 374)
    if name == "领取奖励":
        assert identify(view).key == "battle_arrived"
    view.hits.append(hit("消耗x30获取奖励", 534, 318))
    assert not pc_hud.interaction(view, name)


def test_pc_return_waits_for_a_stable_title_and_never_exits_a_changed_page():
    device = Mock(is_pc=True)
    runner = Runner(device, Mock(), Mock(), wait=lambda _: None)
    runner._wait_closed = Mock()
    first = training()
    shifted = training()
    shifted.hits[0] = hit("待办事项", 112, 32)
    runner.vision.read.side_effect = [shifted, shifted]
    runner.return_home(first)
    assert runner.vision.read.call_count == 2
    device.back.assert_called_once()
    home = city()
    pc_hud.enrich(home)
    runner.vision.read.side_effect = [home]
    with pytest.raises(combat.Manual):
        runner.return_home(first)
    device.back.assert_called_once()


def test_esc_menu_rejects_ambiguous_tiles_and_phone_positions():
    view = page(
        ("城中大事", 300, 319),
        ("角色", 445, 319),
        ("地图", 1050, 319),
        ("侦探行令", 976, 319),
        ("待办事项", 371, 319),
        ("邮箱", 944, 217, "mail"),
    )
    assert identify(view).key == "menu"
    assert all(view.single(k) for k in ("guide", "warrant", "events", "mail"))
    view.hits.append(hit("待办事项", 371, 319))
    assert not view.single("guide")
    view.hits[-2] = hit("邮箱", 1040, 213, "mail")
    assert not view.single("mail")


def test_esc_menu_accepts_small_estate_caption_after_a_gap():
    menu = page(("城中大事", 300, 319), ("角色", 445, 319),
                ("地图", 1050, 319), ("侦探行令", 976, 319))

    def estate(x, score):
        return replace(menu, hits=menu.hits + [Hit("地产", (x - 8, 394, 17, 11), score)])

    device = Mock(is_pc=True)
    runner = Runner(device, Mock(), Mock(), wait=lambda _: None)
    runner.task = "estate"
    runner.vision.read.side_effect = [menu, estate(900, .93), estate(904, .92)]
    runner.press(estate(902, .99), "estate", "地产")
    device.tap.assert_called_once_with(904, 399)
    assert not estate(900, .48).single("estate")
    assert not estate(975, .95).single("estate")


def test_pc_income_only_at_verified_estate_panel():
    view = page(
        ("城市地产", 103, 42),
        ("计划阶段", 639, 100),
        ("里程碑", 68, 178),
        ("172,792", 1008, 40),
        ("15,442", 1105, 40),
        ("当前可领取", 242, 75),
        ("10,171", 122, 103),
        ("122", 265, 103),
        ("+166/分钟", 68, 132),
        ("+2/分钟", 248, 132),
    )
    assert screens.income(view).ready == (156, 105)
    view.hits[5] = hit("04:59后可领取收益", 214, 75)
    assert screens.income(view).wait == "04:59"
    assert not screens.income(view).ready
    view.hits[5] = hit("36后可领取收益", 219, 75)
    assert screens.income(view).wait == "00:36"
    assert not screens.income(view).ready
    view.hits[5] = hit("04后可领取收益", 219, 75)
    assert screens.income(view).wait == "00:04"
    view.hits.append(hit("当前可领取", 242, 75))
    assert not screens.income(view)
    view.hits.pop()
    view.hits[5] = hit("60后可领取收益", 219, 75)
    assert not screens.income(view)
    view.hits[5] = hit("04:59后可领取收益", 214, 75)
    view.hits.append(hit("确认", 688, 540))
    assert not screens.income(view)


@pytest.mark.parametrize("clipped", [False, True])
def test_pc_estate_cross_checks_the_leading_digit_of_six_digit_totals(clipped):
    view = page(
        ("城市地产", 103, 42), ("计划阶段", 639, 100), ("里程碑", 68, 178),
        ("198.523", 999, 40), ("131.360", 1101, 40), ("当前可领取*", 238, 75),
        ("18,323", 118, 102), ("866", 265, 104), ("3/3", 1223, 136),
        ("+254/分钟", 69, 132), ("+12/分钟", 246, 132),
    )
    assert not screens.income(view)
    seen = set()

    def read(box):
        seen.add(box)
        x, y, w, _ = box
        if y > 80:
            return "866"
        if x < 1040:
            return "198,523" if x <= 970 and x + w >= 1028 else "98,523"
        if clipped and y > 28:
            return "31,360"
        return "131,360" if x <= 1076 and x + w >= 1133 else "31,360"

    pc_ui.estate_fields(view, read)
    assert len([box for box in seen if box[1] < 40]) == 4
    if clipped:
        assert not screens.income(view)
    else:
        info = screens.income(view)
        assert (info.bonds, info.coins, info.production) == (198523, 131360, (18323, 866))


def test_pc_chronicle_row_requires_own_travel_button():
    view = page(
        ("侦探行令", 97, 32),
        ("纪事", 90, 51),
        ("累计采集5个采集物", 389, 321),
        ("1/5", 367, 361),
        ("前往", 1126, 338),
        ("领取", 1126, 414),
    )
    view.active_warrant = "week"
    (row,) = warrant.missions(view)
    assert row.progress == "1/5"
    assert mission.target(view, row) == (1126, 338)
    view.hits.append(hit("购买", 1126, 336))
    with pytest.raises(combat.Manual):
        mission.target(view, row)


def test_pc_roam_keeps_unfinished_rows_out():
    view = page(
        ("待办事项", 97, 32),
        ("城中漫游", 104, 51),
        ("进度0/1", 401, 270),
        ("领取", 1028, 243),
        ("前往", 1028, 355),
        ("进度1/1", 401, 382),
    )
    assert roam.target(view) is None
    view.hits[2] = hit("进度1/1", 401, 270)
    assert roam.target(view).point == (1028, 243)


def training(*labels):
    return page(
        ("待办事项", 97, 32),
        ("历练", 89, 51),
        ("日常筹备", 233, 281),
        ("潜质探索", 233, 347),
        ("94/240+", 1079, 38),
        *labels,
    )


def test_pc_growth_skips_nearby_stack_counts():
    view = training(
        ("培养目标", 231, 217),
        ("培养还需获取资源", 433, 210),
        ("更换培养目标", 981, 554),
        ("通用材料", 399, 234),
        ("雾宁", 216, 234),
        ("实战锻炼", 437, 430),
        ("30", 914, 429),
        ("359", 850, 445),
        ("前往", 1014, 429),
    )
    goal = growth.growth_view(view)
    assert goal.name == "雾宁" and goal.top and goal.rows[0].cost == 30
    assert not growth.growth_view(replace(view, pc=False))


@pytest.mark.parametrize(
    "name,x,y,cx,cy,bx,by,cost",
    [
        ("实战锻炼", 565, 216, 514, 307, 581, 305, 30),
        ("腐化实验", 565, 424, 508, 514, 580, 515, 30),
        ("狼王的狩猎", 409, 214, 505, 213, 447, 556, 30),
        ("永恒与瞬息", 409, 214, 507, 213, 448, 557, 60),
    ],
)
def test_pc_card_never_confuses_the_price(name, x, y, cx, cy, bx, by, cost):
    view = training((name, x, y), (str(cost), cx, cy), ("前往", bx, by))
    assert dungeons.catalogue(view).stages[0].entry == "前往"
    assert combat_nav.card(view, name).point == (bx, by)
    view.hits[-2] = hit("90", cx, cy)
    assert not combat_nav.card(view, name)


def test_pc_map_requires_price_and_target():
    view = page(
        ("实战锻炼", 970, 39),
        ("可获得奖励：", 964, 513),
        ("消耗精力：30", 1083, 613),
        ("快速移动", 1083, 657),
    )
    assert identify(view).key == "battle_map"
    assert not screens.map_action(view, "燃烧实验")
    assert not screens.map_action(replace(view, pc=False), screens.DRILL)
    view.hits[2] = hit("消耗精力：60", 1083, 613)
    assert not screens.map_action(view, screens.DRILL)


@pytest.mark.parametrize("tracking", ["追踪", "取消追踪"])
def test_pc_map_recognizes_the_pair_without_treating_it_as_fast_travel(tracking):
    view = page(
        ("电激实验", 987, 40), ("可获得奖励：", 964, 513), ("消耗精力：30", 1083, 613),
        ("前往", 993, 658), (tracking, 1168, 658),
    )
    assert identify(view).key == "battle_map"
    assert screens.map_action(view, "电激实验").text == "前往"
    runner = Mock()
    with pytest.raises(combat.Manual, match="没有快速移动"):
        combat_nav.travel_to(runner, view, "电激实验")
    assert not runner.device.mock_calls
    for i in range(len(view.hits)):
        partial = replace(view, hits=view.hits[:i] + view.hits[i + 1:])
        assert not screens.map_action(partial, "电激实验")
    for extra in (hit("快速移动", 1083, 657), hit("前往", 1020, 658), hit("追踪", 1150, 661)):
        assert not screens.map_action(replace(view, hits=[*view.hits, extra]), "电激实验")
    assert not screens.map_action(view, "凝结实验")
    assert not screens.map_action(replace(view, pc=False), "电激实验")


def test_pc_stage_requires_contiguous_locks_and_selected_tier():
    view = page(
        ("实战锻炼", 106, 43),
        ("实战锻炼·一阶", 1043, 81),
        ("敌方情报", 997, 235),
        ("阅历5", 1021, 289),
        ("消耗：30", 1113, 621),
        ("进入历练", 1112, 657),
        ("94/240+", 1118, 39),
    )
    image = Image.new("RGB", screens.BASE)
    image.paste("white", (166, 83, 235, 110))
    for y in (258, 312, 366):
        image.paste((90, 90, 90), (212, y - 5, 227, y + 5))
    assert screens.unlocked_tier(view, image) == 3
    assert screens.entrance(view).point == (1112, 657)
    assert not screens.entrance(view, "二阶")
    # The lower edge of the PC 新 badge extends into the top two scanlines.
    image.paste((79, 79, 79), (215, 139, 230, 141))
    assert screens.unlocked_tier(view, image) == 3
    ambiguous = image.copy()
    ambiguous.paste((79, 79, 79), (215, 150, 230, 152))
    assert not screens.unlocked_tier(view, ambiguous)
    image.paste("black", (208, 300, 235, 323))
    assert not screens.unlocked_tier(view, image)


def test_pc_five_digit_health_preserves_validation_and_party_switching(monkeypatch):
    image = Image.new("RGB", screens.BASE)
    readings = iter(["1341213412", "13412/13412", "13412|13412"])
    monkeypatch.setattr(combat, "line", lambda *a, **kw: next(readings, ""))
    hp = pc_hud._health(Mock(), image)
    assert hp == "13412/13412"
    hud = combat.Hud(0, 160, (640, 360), hp, 1)
    assert combat.living_hud(hud)
    assert combat.restored_pair((hud, .4), replace(hud, hp="9921/13412"), .9)
    team = party.Party()
    assert team.observe(hp, .4) == "ready" and team.maximum == 13412
    assert team.observe("0/13412", .8) == "wait"
    assert team.observe("9952/11934", 1) == "wait"
    assert team.observe("9952/11934", 1.2) == "changed" and team.maximum == 11934
    for invalid in ("13412/13012", "00001/13412", "1341213412", "1/134121", "0/13412"):
        assert not combat.living_hud(replace(hud, hp=invalid))
    readings = iter(["13412/13412", "13012/13412", "13412/13412"])
    assert not pc_hud._health(Mock(), image)


@pytest.mark.parametrize("shift", [0, 40])
def test_pc_combat_crops_both_layouts_and_confirms_health(monkeypatch, shift):
    vision = Mock()
    vision.read.return_value = page()
    image = Image.new("RGB", screens.BASE)
    data = {
        (1188 + shift, 385): "化解",
        (1165 + shift, 412): "闪避",
        (51, 169): "击败所有敌人：",
        (143, 169): "9/10",
        (619, 108): "01:12.30",
        (604, 662): "4169|5375",
        (605, 663): "4169/5375",
    }
    monkeypatch.setattr(
        combat, "line", lambda v, im, rect, **kw: data.get(rect[:2], "")
    )
    hud = pc_hud.scan(vision, image, 10)
    assert (hud.kills, hud.total, hud.seconds, hud.hp) == (9, 10, 72, "4169/5375")
    assert not pc_hud.scan(vision, image, 7)
    data[(605, 663)] = "169/537"
    assert not pc_hud.scan(vision, image, 10)
    data.pop((619, 108))
    assert not pc_hud.scan(vision, image, 10)
    data[(143, 169)] = "10/10"
    assert pc_hud.scan(vision, image, 10) == combat.Hud(10, total=10)
    assert not pc_hud.scan(vision, image, 0)
    assert not pc_hud.scan(vision, image, 7)
    data.pop((1188 + shift, 385))
    assert not pc_hud.scan(vision, image, 10)


def pc_combat_readings(shift=0):
    return {
        (1186 + shift, 386): "化解",
        (1167 + shift, 412): "闪避",
        (50, 167): "击败所有敌人：0/1.",
        (51, 168): "击败所有敌人：0/1",
        (619, 108): "02:54.741",
        (621, 110): "02:54.74",
        (604, 662): "18238/8657",
        (605, 663): "18238/8657",
        (606, 663): "18238/8657",
        (602, 665, 677, 675): "8238/8657",
        (604, 665, 679, 676): "8238|8657",
    }


@pytest.mark.parametrize("shift", [0, 40])
def test_pc_rechecks_flickering_labels_clock_and_hp_on_current_frame(monkeypatch, shift):
    vision = Mock()
    vision.read.return_value = page()
    image = Image.new("RGB", screens.BASE)
    data = pc_combat_readings(shift)
    monkeypatch.setattr(combat, "line", lambda v, im, box, **kw: data.get(box, data.get(box[:2], "")))
    assert pc_hud.scan(vision, image, 1) == combat.Hud(0, 174, (640, 360), "8238/8657", 1)
    assert not pc_hud.scan(vision, image, 2)
    assert not pc_hud.scan(vision, image, 1, weekly=True, stage="告别与焚毁")
    for key in ((1186 + shift, 386), (1167 + shift, 412), (51, 168), (621, 110),
                (602, 665, 677, 675), (604, 665, 679, 676)):
        saved = data.pop(key)
        assert pc_hud.scan(vision, image, 1) is None
        data[key] = saved
    data[(1167 + 40 - shift, 412)] = data.pop((1167 + shift, 412))
    assert not pc_hud.scan(vision, image, 1)


@pytest.mark.parametrize("second", ["", "0/8657", "18238/8657", "8238/3657",
                                    "8238/8651", "8237/8657", "823818657"])
def test_pc_hp_never_infers_a_digit_or_uses_a_lone_read(monkeypatch, second):
    data = pc_combat_readings()
    data[(604, 665, 679, 676)] = second
    monkeypatch.setattr(combat, "line", lambda v, im, box, **kw: data.get(box, data.get(box[:2], "")))
    assert not pc_hud._health(None, None)


def test_pc_wait_checks_esc_and_the_same_live_encounter_without_sending_input(monkeypatch):
    frame = page(("Esc", 46, 60))
    image = Image.new("RGB", screens.BASE)
    data = pc_combat_readings()
    data.pop((1167, 412))
    monkeypatch.setattr(combat, "line", lambda v, im, box, **kw: data.get(box, data.get(box[:2], "")))
    vision = Mock()
    vision.read.return_value = frame
    assert not pc_hud.scan(vision, image, 1)
    check = combat.same_encounter
    assert check(vision, image, frame, 0, 1, 178, 5)
    for other in (page(), page(("Esc", 1235, 68)), page(("Esc", 46, 60), ("确认", 640, 450)),
                  replace(frame, transition=True), replace(frame, dark=True)):
        assert not check(vision, image, other, 0, 1, 178, 5)
    for progress, total, remaining in ((0, 7, 178), (1, 1, 178), (0, 1, 122), (0, 1, 190)):
        assert not check(vision, image, frame, progress, total, remaining, 5)
    for key in ((51, 168), (621, 110), (604, 665, 679, 676)):
        value = data.pop(key)
        assert not check(vision, image, frame, 0, 1, 178, 5)
        data[key] = value


def test_pc_payout_needs_both_prices_and_exactly_one_selection():
    view = page(
        ("领取奖励", 364, 192),
        ("可消耗精力领取对应奖励，请确认是否领取", 513, 249),
        ("消耗x30获取奖励", 534, 318),
        ("消耗x60获取2倍奖励", 547, 408),
        ("放弃奖励", 525, 507),
        ("领取奖励", 754, 507),
        ("95/240+", 1193, 38),
    )
    assert identify(view).key == "battle_claim"
    assert screens.energy(view) == "95/240" and screens.claim_button(view).point == (
        754,
        507,
    )
    assert not screens.reward_prompt(replace(view, pc=False))
    view.hits[2] = hit("消耗x60获取奖励", 534, 318)
    assert not screens.reward_prompt(view)
    image = Image.new("RGB", screens.BASE)
    image.paste((235, 220, 140), (870, 312, 882, 324))
    assert rewards.selected(image, pc=True) == "single"
    assert not rewards.selected(image)
    image.paste((235, 220, 140), (870, 402, 882, 414))
    assert not rewards.selected(image, pc=True)
    image.paste("black", (870, 312, 882, 324))
    assert rewards.selected(image, pc=True) == "double"


@pytest.mark.parametrize(
    "first,second,expected",
    [
        ("0/1000", "0/1000", "0/1000"),
        ("700/1000", "700/1000", "700/1000"),
        ("0/1000", "200/1000", ""),
        ("1100/1000", "1100/1000", ""),
        ("10/20", "10/20", ""),
        ("", "", ""),
    ],
)
def test_pc_warrant_xp_recovers_only_matching_fractions(first, second, expected):
    view = page(("41", 59, 168))
    pc_warrant.read_xp(view, Mock(side_effect=[first, second]))
    assert warrant.metadata(view)["xp"] == expected
    conflict = page(("200/1000", 107, 174), ("300/1000", 108, 175))
    pc_warrant.read_xp(conflict, Mock(side_effect=AssertionError))
    assert not warrant.metadata(conflict)["xp"]


def test_pc_warrant_does_not_report_a_dropped_experience_digit():
    view = page(("0600/1000", 116, 175), ("本周经验上限：0600/12000", 903, 175))
    assert not warrant.metadata(view)["weekly"] and not warrant.metadata(view)["xp"]
    pc_warrant.read_xp(view, Mock(side_effect=["600/1000", "600/1000"]))
    assert warrant.metadata(view)["xp"] == "600/1000"
    for value in ("0/12000", "600/12000", "6600/12000", "12000/12000"):
        view.hits[1] = hit("本周经验上限：" + value, 903, 175)
        assert warrant.metadata(view)["weekly"] == value


@pytest.mark.parametrize("tab,offset", [("行录", 0), ("纪事", 250)])
def test_pc_weekly_counter_checks_the_correct_tab_before_replacing_a_digit(tab, offset):
    view = page(("侦探行令", 97, 32), (tab, 100, 52), ("本周经验上限：7200/12000", 775 + offset, 175))
    read = Mock(side_effect=["本周经验上限：7800/12000", "本周经验上限:7800/12000"])
    pc_warrant.read_weekly(view, read)
    assert warrant.metadata(view)["weekly"] == "7800/12000"
    assert [c.args[0] for c in read.call_args_list] == [
        (697 + offset, 166, 157, 20), (695 + offset, 165, 163, 22)
    ]
    pc_warrant.read_weekly(view, Mock(side_effect=["本周经验上限：7900/12000", "本周经验上限：7600/12000"]))
    assert not warrant.metadata(view)["weekly"]


def test_pc_weekly_counter_needs_both_crops_and_one_unambiguous_label():
    view = page(("侦探行令", 97, 32), ("行录", 100, 52))
    for text in ("7800/12000", "本周经验上限：0800/12000", "本周经验上限：12800/12000"):
        pc_warrant.read_weekly(view, Mock(return_value=text))
        assert not warrant.metadata(view)["weekly"]
    pc_warrant.read_weekly(view, Mock(return_value="本周经验上限：0/12000"))
    assert warrant.metadata(view)["weekly"] == "0/12000"
    view.hits.append(hit("本周经验上限：7800/12000", 775, 175))
    pc_warrant.read_weekly(view, Mock(side_effect=AssertionError))
    assert not warrant.metadata(view)["weekly"]


@pytest.mark.parametrize("label", ["当日纪事", "当目纪事"])
def test_pc_day_tab_needs_both_crops_and_unique_neighbors(label):
    def tabs():
        view = page((label, 131, 300), ("本周纪事", 130, 364), ("本期纪事", 130, 428))
        view.hits[0] = replace(view.hits[0], score=.89956)
        return view

    view = tabs()
    assert not view.single("warrant_day")
    pc_warrant.read_day(view, Mock(side_effect=["当日纪事", "当目纪事"]))
    assert not view.single("warrant_day")
    pc_warrant.read_day(view, Mock(return_value="当日纪事"))
    assert view.single("warrant_day").point == (131, 300)
    for change in ("missing", "duplicate", "other"):
        view = tabs()
        if change == "missing":
            view.hits.pop()
        elif change == "duplicate":
            view.hits.append(view.hits[0])
        else:
            view.hits[0] = replace(view.hits[0], text="其他纪事")
        pc_warrant.read_day(view, Mock(side_effect=AssertionError))
        assert not view.single("warrant_day")


@pytest.mark.parametrize("text,score,expected", [
    ("03/5", .99, []), ("3/5", .81, []), ("0/5", .99, ["0/5"]),
    ("2000/2000", .923, ["2000/2000"]),
])
def test_pc_clipped_meter_ignores_noise_without_normalizing_progress(text, score, expected):
    view = page((text, 365, 536))
    view.hits[0] = replace(view.hits[0], score=score)
    assert warrant.meters(view, 498) == expected


@pytest.mark.parametrize("left,right", [("完成任务", "一"), ("完成任务一", "-")])
def test_pc_story_split_on_dash_needs_full_line_confirmation(left, right):
    title = "重案追踪第四幕：到暗处去"
    view = page((left, 347, 422), (right + title, 396, 422), ("1/1", 366, 462))
    reads = ["完成任务——" + title, "完成任务—一" + title]
    original = list(view.hits)
    pc_warrant.read_story(view, Mock(side_effect=[reads[0], "完成任务——其他章节"]))
    assert view.hits == original
    assert warrant.anchors(view) == []
    pc_warrant.read_story(view, Mock(side_effect=reads))
    assert warrant.anchors(view) == [("完成任务 · " + title, 423)]


def test_pc_double_rewards_require_the_two_rows_and_all_five_badges():
    view = page(
        ("历练成功", 639, 159),
        ("获得", 639, 189),
        ("退出历练", 469, 658),
        ("再来一次", 809, 657),
        ("消耗：30", 809, 623),
        ("150", 781, 385),
        ("150", 683, 496),
        *(("双倍", x, 299) for x in (417, 513, 612, 710, 808)),
    )
    assert rewards.pc_double_grid(view)
    assert not rewards.pc_double_grid(replace(view, pc=False))
    for i in range(len(view.hits)):
        assert not rewards.pc_double_grid(replace(view, hits=view.hits[:i] + view.hits[i + 1:]))
    for extra in ("双倍", "确认购买"):
        assert not rewards.pc_double_grid(replace(view, hits=view.hits + [hit(extra, 200, 100)]))
    view.hits[-1] = hit("双倍", 809, 405)
    assert not rewards.pc_double_grid(view)


def test_pc_exit_only_after_results_settle():
    view = page(
        ("历练成功", 639, 159),
        ("获得", 639, 189),
        ("退出历练", 470, 658),
        ("再来一次", 809, 657),
        ("1600", 487, 441),
        ("4", 585, 440),
        ("6", 683, 441),
        ("150", 781, 441),
    )
    assert screens.victory(view).point == (470, 658)
    assert list(rewards.quantities(None, None, view).values()) == [1600, 4, 6, 150]
    view.hits[2] = hit("退出历练", 469, 669)
    assert not screens.victory(view)
