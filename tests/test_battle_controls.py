"""Consecutive-frame checks at battle navigation and lesson input boundaries."""

from dataclasses import replace

import pytest

from msa import combat_nav, combat_read, practice, rewards, route, screens
from msa.flow import Manual
from msa.ledger import Ledger
from tests.combat_replay import Replay, equipment_cards, hit, panel, travel_panel
from tests.pipeline_battle_replay import _stage_view
from tests.pipeline_tools_replay import _practice_view


def test_swipe_waits_out_a_missing_title_and_motion():
    first = equipment_cards(0)
    partial = replace(first, hits=first.hits[:4] + first.hits[7:])
    moving = replace(first, hits=first.hits[:4] + [
        hit(h.text, h.point[0] + 20, h.point[1]) for h in first.hits[4:]
    ])
    end = equipment_cards(4)
    replay = Replay(partial, moving, first, first, end)
    assert combat_nav._find_card(replay.runner(), first, "逃犯的计谋") is end
    assert replay.actions == [("gesture", 1000, 355, 508, 355, 600)]


def test_loading_during_catalogue_reread_preserves_one_scroll_and_one_selection():
    first, last = equipment_cards(0), equipment_cards(4)
    loading = replace(panel(), transition=True)
    name = "逃犯的计谋"
    latest = replace(last, hits=last.hits[:-1] + [hit("前往", 1111, 612)])
    target = travel_panel()
    target.hits[0] = hit(name, 876, 42)
    replay = Replay(loading, first, first, loading, last, loading, last, latest, loading, target)
    assert combat_nav.select_stage(replay.runner(), first, name) is target
    assert replay.actions == [("gesture", 1000, 355, 508, 355, 600), ("tap", 1111, 612)]


def test_missing_fast_travel_button_then_motion_and_gap(monkeypatch):
    first = travel_panel()
    first.hits.pop()
    arrived = panel(("菜单", 1188, 47, "menu"))
    replay = Replay(travel_panel(), panel(), travel_panel(1016), travel_panel(1004),
                    travel_panel(1006), arrived)
    monkeypatch.setattr(route, "seek_gate", lambda *args, **kwargs: arrived)
    assert combat_nav.travel_to(replay.runner(), first, "燃烧实验") is arrived
    assert replay.actions == [("tap", 1006, 663)]


def test_blank_difficulty_opening_still_requires_two_consistent_readings():
    name = "亡者的谕示"
    ready = _stage_view(name, "四阶", unlocked_tier=4)
    latest = replace(ready)
    device = Replay(ready, panel(), ready, latest)
    assert combat_nav.select_tier(device.runner(), panel(), name, 0)[0] is latest
    assert not device.actions
    device = Replay(ready, panel(), _stage_view(name, "三阶"), ready, ready)
    with pytest.raises(Manual, match="难度发生变化"):
        combat_nav.select_tier(device.runner(), panel(), name, 0)
    assert not device.actions


@pytest.mark.parametrize("pc", [False, True])
def test_missing_tier_row_and_fading_entry_only_select_once(pc):
    name = "亡者的谕示"
    x, y = (107 if pc else 173), screens.tier_row(name, 2, pc=pc)
    first = _stage_view(name, pc=pc)

    def ready(dx):
        return replace(first, hits=first.hits + [hit(name + "·二阶", x + dx, y)])

    opened = _stage_view(name, "二阶", pc=pc)
    device = Replay(ready(0), replace(first, unlocked_tier=0), ready(-2), ready(3), first, opened)
    assert combat_nav.select_tier(device.runner(), first, name, 0) == (opened, "二阶")
    assert device.actions == [("tap", x + 3, y)]


@pytest.mark.parametrize("change", ["stage", "tier", "price", "highest", "popup"])
def test_tier_change_during_a_gap_prevents_selection(change):
    name = "亡者的谕示"
    first = _stage_view(name)
    changed = {
        "stage": _stage_view("证人的裁决"), "tier": _stage_view(name, "三阶"),
        "price": _stage_view(name, cost=60), "highest": _stage_view(name, unlocked_tier=3),
        "popup": panel(("确认", 640, 410)),
    }[change]
    good = replace(first, hits=first.hits + [hit(name + "·二阶", 173, 178)])
    device = Replay(panel(), changed, good, good)
    with pytest.raises(Manual):
        combat_nav.select_tier(device.runner(), first, name, 0)
    assert not device.actions


def test_assist_prompt_requires_two_fresh_cancel_buttons():
    first = panel(
        ("模式切换", 273, 181), ("确认", 782, 515),
        ("是否开启辅助化解？即使暂不开启，后续也可在设置中自行更改", 640, 347),
    )
    ready = replace(first, hits=first.hits + [hit("取消", 495, 515)])
    latest = replace(first, hits=first.hits + [hit("取消", 498, 516)])
    device = Replay(ready, panel(), ready, latest)
    combat_read.cancel_assist(device.runner(), first)
    assert device.actions == [("tap", 498, 516)]
    device = Replay(replace(ready, hits=ready.hits + [hit("购买", 640, 380)]), ready, latest)
    with pytest.raises(Manual):
        combat_read.cancel_assist(device.runner(), ready)
    assert not device.actions


def test_refill_preview_waits_for_cancel_and_never_approves(monkeypatch):
    monkeypatch.setattr(combat_nav, "open_refill_preview", lambda _: None)

    def dialog(label, dx=0):
        return panel(
            ("选择精力补充方式", 375, 200), (label, 640, 399), ("取消", 495 + dx, 544),
            ("确认", 782, 544), ("115/240", 1050, 40), ("6", 580, 343), ("62", 700, 343),
        )

    item = dialog("消耗1稳定剂补充60精力")
    crystal = dialog("消耗60反应釜晶体补充60精力")
    latest = dialog("消耗60反应釜晶体补充60精力", 3)
    device = Replay(panel(), item, item, crystal, panel(), crystal, latest, equipment_cards(0))
    assert "已取消" in combat_nav.refill(device.runner())
    assert device.actions == [("tap", 700, 281), ("tap", 498, 544)]
    device = Replay(item, dialog("消耗2稳定剂补充60精力"), item, item)
    with pytest.raises(Manual, match="补充方式"):
        combat_nav.refill(device.runner())
    assert not device.actions


def test_only_the_final_receipt_pair_can_exit(tmp_path):
    def receipt(x):
        return panel(("历练成功", 639, 190), ("获得", 639, 226),
                     ("退出历练", x, 663), ("再来一次", 851, 663))

    device = Replay(receipt(427), panel(), receipt(429), receipt(418), receipt(421))
    runner = device.runner()
    book = Ledger("test", runner.emit, tmp_path)
    row = book.save({"kind": "battle", "id": "one", "task": screens.battle_task("三阶")},
                    "pending", "提交", claim="single")
    assert rewards.finish(runner, book, row)["receipt"]
    assert device.actions == [("tap", 421, 663)]


def test_lesson_requires_a_fresh_pair_before_first_attack():
    ready, hold = _practice_view(), _practice_view("长按", hold=True)
    latest = replace(ready, hits=ready.hits[:2] + [hit("普攻", 1023, 541, "battle_attack")]
                     + ready.hits[3:])
    device = Replay(panel(), ready, replace(ready, transition=True), ready, latest, hold)
    settings = practice.Practice(presses=1)
    assert practice.run_practice(device.runner(), settings)[0] == "done"
    assert device.actions == [("press", 1023, 541, settings.hold_ms)]
    device = Replay(ready, hold, ready, latest)
    assert practice.run_practice(device.runner(), settings)[0] == "manual"
    assert not device.actions
