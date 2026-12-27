"""Training catalogue, growth targets, articles and practice input guards."""


import pytest
from PIL import Image

from msa import combat_nav, practice
from msa.dungeons import GROUPS, catalogue
from msa.flow import Manual, plan
from msa.growth import growth_view, scan_growth
from msa.states import Journal, identify
from msa.vision import Hit, View
from tests.msa_replay import Replay, configured, goal, hit, page, training


def combat_lesson(title, scale=1):
    def text(label, x, y):
        return Hit(label, ((x - 18) * scale, (y - 10) * scale, 36 * scale, 20 * scale))

    return View(
        (1280 * scale, 720 * scale),
        [
            text("教程百科", 155, 31),
            text("战斗", 144, 53),
            text("蓝光攻击", 225, 152),
            text("绝技", 205, 334),
            text(title, 865, 473),
        ],
    )


@pytest.mark.parametrize("scale", [1, 2])
def test_encyclopedia_uses_article_heading_and_never_plays(scale):
    view = combat_lesson("红光攻击", scale)
    view.hits.append(Hit("获得奖励", (845, 180, 70, 20)))
    state = identify(view)
    assert state.key == "combat_article" and state.mode == "manual"
    assert state.label == "战斗教程 · 红光攻击"
    assert "无法化解" in state.hint
    replay = Replay(view)
    assert replay.run("enter") == "manual"
    assert not replay.inputs


def test_encyclopedia_stores_known_headings_only(tmp_path):
    journal = Journal("sample", path=tmp_path / "events.jsonl")
    journal.observe(identify(combat_lesson("黄光攻击")))
    journal.observe(identify(combat_lesson("化解反击")))
    journal.observe(identify(combat_lesson("未校准文本123")))
    data = journal.path.read_text(encoding="utf-8")
    assert "黄光攻击" in data and "化解反击" in data
    assert "未校准文本123" not in data and "蓝光攻击" not in data
    assert identify(page("教程百科", "战斗", "蓝光攻击")).key != "combat_article"


def test_training_never_counts_tutorial_as_stage():
    view = training(hit("前往", 1150, 200), title="作战范式")
    assert identify(view).key == "tutorial"
    replay = Replay(view)
    with pytest.raises(Manual):
        combat_nav.training(configured(replay))
    assert replay.inputs == [(412, 114)]


@pytest.mark.parametrize(
    "prompt", ["确认挑战", "开始挑战", "扫荡", "购买精力", "精力不足", "出战"]
)
def test_challenge_or_energy_prompt_stops_before_input(prompt):
    view = training(hit(prompt, 640, 476))
    replay = Replay(view)
    assert replay.run("enter") == "manual"
    assert not replay.inputs


def test_grid_cost_must_belong_to_same_card():
    view = training(
        hit("实战锻炼", 547, 185),
        hit("前往", 565, 299),
        hit("动机分析", 862, 185),
        hit("30", 799, 300),
        hit("前往", 883, 298),
        hit("60", 484, 470),
    )
    result = catalogue(view)
    assert result.energy == "195/240" and result.group == "daily"
    assert [(s.name, s.cost, s.entry) for s in result.stages] == [
        ("实战锻炼", None, "前往"),
        ("动机分析", 30, "前往"),
    ]
    assert identify(view).summary == "历练 · 日常筹备 · 精力 195/240"


def test_passive_catalogue_and_queue_without_scan():
    costs = []
    for group in GROUPS.values():
        name = next(iter(group["stages"]))
        if group["layout"] == "vertical":
            frame = training(
                hit(name, 350, 183), hit("60", 470, 181), hit("前往", 400, 612)
            )
        else:
            frame = training(
                hit(name, 547, 184), hit("30", 495, 299), hit("前往", 564, 299)
            )
        costs.extend(s.cost for s in catalogue(frame).stages)
    assert costs == [30, 30, 60, 30, 60]
    with pytest.raises(ValueError):
        plan(["dungeon", "mail"])
    assert plan(["battle", "mail", "sign"]) == ["enter", "battle", "mail", "sign"]


def test_goal_is_not_catalogue_or_tutorial():
    first = goal(
        hit("通用材料", 339, 208),
        hit("资金筹集", 386, 288),
        hit("1962530", 893, 308),
        hit("30", 982, 289),
        hit("前往", 1109, 289),
        hit("实战锻炼", 386, 451),
        hit("307", 904, 473),
        hit("前往", 1109, 453),
        hit("重力实验", 386, 563),
    )
    state = identify(first)
    assert state.key == "growth" and state.amount == "精力 195/240"
    assert state.label == "培养目标 · 雾宁"
    assert state.hint == "资金筹集、实战锻炼"
    assert not catalogue(first).stages
    assert [r.cost for r in growth_view(first).rows] == [30, None]
    assert growth_view(training(hit("培养目标", 130, 185))) is None
    assert growth_view(training(*first.hits[11:], title="作战范式")) is None
    assert growth_view(goal(name="UID123456")) is None
    first.hits.append(hit("60", 984, 289))
    assert growth_view(first).rows[0].cost is None


def test_growth_scans_only_the_list_and_returns_to_top():
    first = goal(
        hit("通用材料", 339, 208),
        hit("重力实验", 387, 371),
        hit("30", 981, 373),
        hit("前往", 1109, 374),
        hit("于采集区获取", 410, 493),
        hit("78", 990, 513),
        hit("前往", 1109, 494),
    )
    last = goal(
        hit("大世界击败【狼人】类敌人后获取", 463, 214),
        hit("前往", 1107, 214),
        hit("英雄的道路", 398, 379),
        hit("46", 832, 400),
        hit("66", 909, 400),
        hit("30", 983, 380),
        hit("前往", 1109, 380),
        hit("本周剩余收取奖励次数：3/3", 435, 458),
        hit("告别与焚毁", 398, 499),
        hit("60", 983, 499),
        hit("前往", 1109, 499),
    )
    replay = Replay(first, first, last, last, last, last, first)
    replay.scroll_growth = lambda up: replay.inputs.append("up" if up else "down")
    assert scan_growth(configured(replay)) == "done"
    assert replay.inputs == ["up", "up", "down"]
    result = next(row for kind, row in replay.events if kind == "growth")
    assert [(r["kind"], r["cost"]) for r in result["sources"]] == [
        ("stage", 30),
        ("world", None),
        ("world", None),
        ("stage", 30),
        ("weekly", 60),
    ]
    assert result["sources"][-1]["weekly"] == "3/3"


def test_growth_stops_before_input_if_target_changes():
    for other in (goal(name="其他角色"), training(), page("邮件", "暂无邮件")):
        replay = Replay(goal(), other)
        with pytest.raises(Manual):
            scan_growth(configured(replay))
        assert not replay.inputs and all(k != "growth" for k, _ in replay.events)


def test_single_category_can_still_be_identified():
    result = catalogue(
        training(
            hit("永恒与瞬息", 350, 183), hit("60", 470, 181), hit("前往", 400, 612)
        )
    )
    assert [stage.category for stage in result.stages] == ["重案回顾"]


def practice_view():
    frame = View((1280, 720), [hit("角色教学·侦探", 155, 226), hit("短按", 678, 53)])
    for key, (x, y) in practice.LANDMARKS.items():
        frame.hits.append(Hit(key, (x - 15, y - 15, 30, 30), 0.98, key))
    return frame


def test_practice_not_queued_or_blind():
    with pytest.raises(ValueError):
        plan(["practice"])
    with pytest.raises(ValueError):
        practice.Practice.parse({"presses": 999, "interval_ms": 500, "hold_ms": 65})
    assert (
        practice.Practice.parse({"presses": 8, "interval_ms": 500, "hold_ms": 65})
        == practice.Practice()
    )
    for other in [
        training(),
        combat_lesson("绝技"),
        page("邮件", "城中大事"),
        page("暂停中"),
        page("将退出当前挑战，是否确认？"),
    ]:
        replay = Replay(other)
        assert configured(replay).practice(practice.Practice()) == "manual"
        assert not replay.inputs
    for key in practice.LANDMARKS:
        frame = practice_view()
        frame.hits = [h for h in frame.hits if h.icon != key]
        assert practice.target(frame) is None
    frame = practice_view()
    frame.hits.append(hit("确认挑战", 640, 405))
    replay = Replay(frame)
    assert configured(replay).practice(practice.Practice()) == "manual"
    assert not replay.inputs


def test_practice_stops_on_change(monkeypatch):
    ready = practice_view()
    assert identify(ready).key == "practice"
    assert practice.target(ready) == (1020, 540)
    charge = practice_view()
    charge.hits.append(hit("蓄力攻击·双刃剑·真与诡教学", 199, 260))
    assert identify(charge).key == "practice_hold"
    assert practice.target(charge) is None
    monkeypatch.setattr(practice, "local_view", lambda _v, img: img)
    replay = Replay(ready, ready, ready, charge, charge)
    replay.short_press = lambda x, y, ms: replay.inputs.append((x, y, ms, replay.now))
    assert configured(replay).practice(practice.Practice()) == "done"
    assert replay.inputs == [(1020, 540, 65, 0), (1020, 540, 65, 0.5)]
    assert "蓄力" in replay.events[-1][1]["message"]
    replay = Replay(ready, ready, page("暂停中"))
    replay.short_press = lambda *_: replay.inputs.append("press")
    assert configured(replay).practice(practice.Practice()) == "manual"
    assert replay.inputs == ["press"]


def test_practice_dark_roi_and_wrong_position():
    frame = practice_view()
    frame.hits[-1] = Hit("普攻", (890, 470, 50, 50), 0.99, "battle_attack")
    assert practice.target(frame) is None

    class Dark:
        def __init__(self):
            self.templates = {"battle_exit": [74, 33, 108, 67, 1280, 720]}

    assert not practice.local_view(Dark(), Image.new("RGB", (1280, 720))).hits


def test_weekly_cards_keep_separate_prices_and_buttons():
    from msa.combat_nav import card
    view = training(
        hit("永恒与瞬息", 350, 183), hit("60", 471, 181), hit("前往", 399, 611),
        hit("告别与焚毁", 590, 183), hit("建60", 706, 181), hit("前往", 635, 610),
    )
    assert card(view, "告别与焚毁") is None
    view.hits.append(hit("60", 723, 184))
    assert card(view, "告别与焚毁").point == (635, 610)
    assert card(view, "永恒与瞬息").point == (399, 611)
    assert catalogue(view).stages[1].material == "不灭的淬火链剑"
