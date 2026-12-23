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
    pc_hud,
    pc_ui,
    pc_warrant,
    rewards,
    roam,
    screens,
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
    view.hits.append(hit("确认", 688, 540))
    assert not screens.income(view)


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
    image.paste("black", (208, 300, 235, 323))
    assert not screens.unlocked_tier(view, image)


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
