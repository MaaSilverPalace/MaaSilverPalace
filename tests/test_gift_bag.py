"""Android gift title, quantity, acceptance labels and inventory selection."""

from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from msa import gifting, warrant
from msa.flow import Manual
from msa.screens import BASE
from msa.vision import Hit, View
from tests.gift_replay import (
    GUEST,
    OTHER,
    TASK,
    bag,
    client,
    week,
)
from tests.msa_replay import Replay, hit
from tests.test_level_rewards import icon


@pytest.mark.parametrize(
    "target,second,accepted",
    [
        ("5", "5", True),
        ("5", "3", False),
        ("3", "3", False),
        ("5", "", False),
    ],
)
def test_cropped_gift_title_requires_matching_count_and_both_crops(
    target, second, accepted
):
    screen = week()
    screen.hits[11] = hit("赠送任意5次礼物", 599, 229)
    image = Image.new("RGB", BASE)
    ImageDraw.Draw(image).rectangle((365, 372, 409, 387), fill="white")
    crops = {
        (510, 214, 181, 30): f"赠送任意角色{target}次礼物",
        (511, 213, 183, 32): f"赠送任意角色{second}次礼物" if second else "",
    }
    warrant.enrich(screen, image, lambda box: crops.get(box, ""))
    assert screen.hits[11].text == (TASK["name"] if accepted else "赠送任意5次礼物")


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("missing", ["gain", "trust", "gift_limit", "gift_amount", "gift_mark"])
def test_single_gift_retains_preview_through_a_gap_and_card_drift(legacy, missing):
    first = bag(GUEST, selected=True)
    preview = gifting.selected(first, 1)[0]
    if legacy:
        preview.pop("gain")
    gap = replace(first, hits=[h for h in first.hits if h.icon != missing])
    moved = replace(first, gift_origin=126, hits=[
        replace(h, box=(h.box[0] + 3, *h.box[1:])) if h.icon == "gift_mark" or h.text == "赠送" else h
        for h in first.hits
    ])
    dev = Replay(first, gap, first, moved)
    before, point = gifting._single_selection(client(dev), 1, "", GUEST, preview)
    assert before == preview and point == (1110, 663)
    assert not dev.inputs


@pytest.mark.parametrize("change", ["gain", "gift_amount", "gift_limit", "trust", "gift_mark"])
def test_single_gift_partial_read_with_changed_terms_stops_before_a_clean_pair(change):
    first = bag(GUEST, selected=True)
    values = {"gain": "+100", "gift_amount": "1/2", "gift_limit": "1", "trust": "50/500"}
    conflict = replace(first, hits=[
        replace(h, text=values[change]) if h.icon == change and change in values else
        replace(h, box=(h.box[0] + 79, *h.box[1:])) if h.icon == change else h
        for h in first.hits if h.text != "示例礼物"
    ])
    dev = Replay(first, conflict, first, first)
    with pytest.raises(Manual):
        gifting._single_selection(client(dev), 1, "", GUEST, None)
    assert not dev.inputs


def test_sliding_gift_title_and_overlapping_numbers_use_their_own_regions():
    view = bag(OTHER, selected=True)
    view.hits = [h for h in view.hits if not h.icon and h.text != "示例礼物"]
    view.hits.extend([hit("兔奶糖", 270, 398), hit("+100340/2500", 1114, 232)])
    image = Image.new("RGB", BASE)
    draw = ImageDraw.Draw(image)
    draw.point([(149, 554), (149, 569), (138, 562), (160, 562)], "white")
    crops = {
        (190, 382, 240, 31): "大耳兔奶糖",
        (1094, 454, 26, 40): "3",
        (1099, 217, 80, 30): "340/2500",
        (1068, 219, 43, 28): "+1003",
        (1060, 219, 44, 28): "+100",
        (123, 594, 33, 22): "1/2",
    }
    gifting.add_fields(view, image, lambda rect: crops.get(rect, ""))
    info = gifting._selection_state(view)
    assert (info["item"], info["gain"], info["trust"]) == ("大耳兔奶糖", 100, "340/2500")
    assert info["picks"] == [{"card": 1, "slot": 123, "count": 1, "have": 2}]


def test_shifted_gain_reads_left_crop_and_keeps_the_exact_item():
    view = bag(OTHER, selected=True)
    view.hits = [
        h for h in view.hits if h.icon in ("", "close") and h.text != "示例礼物"
    ]
    view.hits.append(hit("自律机械貓咪玩偶", 266, 398))
    image = Image.new("RGB", BASE)
    draw = ImageDraw.Draw(image)
    draw.point([(149, 554), (149, 569), (138, 562), (160, 562)], "white")
    draw.point([(104, 565), (112, 568), (111, 575)], (240, 100, 100))
    draw.point([(115, 613), (129, 614)], (140, 110, 240))
    crops = {
        (1094, 454, 26, 40): "3",
        (1110, 218, 51, 28): "300/500",
        (1068, 219, 43, 28): "2003",
        (1060, 219, 44, 28): "+200",
        (118, 590, 41, 25): "1/1",
    }
    gifting.add_fields(view, image, lambda rect: crops.get(rect, ""))
    before, _ = gifting.selected(view)
    assert before["item"] == "自律机械猫咪玩偶"
    assert before["trust"] == "300/500" and before["have"] == 1
    assert before["person"] == OTHER and before["cost"] == 1


@pytest.mark.parametrize(("title", "expected"), [
    ("《科学前沿（合订本）", "科学前沿（合订本）"),
    ("《科学前沿(合订本)》", "科学前沿（合订本）"),
    ("科学前沿（合订本）》", "科学前沿（合订本）"),
    ("「No.７-A · 星图」", "No.7-A · 星图"),
    ('“Luna & Co. 24/7”', "Luna & Co. 24/7"),
    ("貓之手", "猫之手"),
    ("1984", "1984"),
])
def test_android_gift_title_is_stable_across_ocr_frames(title, expected):
    view = bag("厄什栗", selected=True)
    view.hits = [h for h in view.hits if h.text != "示例礼物"]
    view.hits += [hit(title, 283, 398), icon("gift_pick", 138, 602, "1/3")]
    assert gifting._selection_state(view)["item"] == expected
    assert gifting.selected(view)[0]["item"] == expected


@pytest.mark.parametrize("titles", [("礼物甲", "礼物乙"), ("赠送",), ("+200",), ("2/3",), ("…",)])
def test_android_gift_title_rejects_ambiguous_or_unrelated_ui(titles):
    view = bag(GUEST, selected=True)
    view.hits = [h for h in view.hits if h.text != "示例礼物"]
    view.hits.extend(hit(title, 283, 398) for title in titles)
    view.hits += [icon("gift_pick", 138, 602, "1/3"), hit("其他区域的标题", 630, 398)]
    assert gifting._selection_state(view) is None
    with pytest.raises(Manual):
        gifting.selected(view)


def test_android_bag_normalizes_zero_quota_and_widens_trust():
    view = bag(GUEST, after=True)
    view.hits = [
        h
        for h in view.hits
        if h.icon not in ("gift_limit", "trust", "gain") and h.text != GUEST
    ]
    reads = {
        (1094, 454, 26, 40): "O",
        (1110, 218, 51, 28): "30/2000",
        (1099, 217, 80, 30): "730/2000",
        (1100, 218, 78, 28): "730/2000",
    }
    gifting.add_fields(view, Image.new("RGB", BASE), lambda rect: reads.get(rect, ""))
    assert gifting.icon(view, "gift_limit") == "0"
    assert gifting.icon(view, "trust") == "730/2000"
    assert gifting.person(view) == GUEST

    # A readable but truncated value is replaced by the full-width crop.
    full = bag(GUEST, after=True)
    full.hits = [
        h for h in full.hits if h.icon not in ("gift_limit", "trust", "gain")
    ]
    full_reads = {
        (1094, 454, 26, 40): "0",
        (1110, 218, 51, 28): "185/120",
        (1099, 217, 80, 30): "985/1200",
        (1100, 218, 78, 28): "985/1200",
    }
    gifting.add_fields(full, Image.new("RGB", BASE), lambda rect: full_reads.get(rect, ""))
    assert gifting.icon(full, "trust") == "985/1200"

    dropped = bag(GUEST, after=True)
    dropped.hits = [h for h in dropped.hits if h.icon != "gift_limit"]
    alt = {
        (1093, 453, 28, 42): "O",
        (1092, 452, 30, 44): "O",
    }
    gifting.add_fields(
        dropped, Image.new("RGB", BASE), lambda rect: alt.get(rect, "")
    )
    assert gifting.icon(dropped, "gift_limit") == "0"


@pytest.mark.parametrize("source", ["limit_page", "limit_crop", "pick_page", "pick_crop", "same"])
def test_android_selected_card_reconciles_quota_and_quantity(source):
    view = bag(GUEST, selected=True)
    view.hits = [h for h in view.hits if h.icon not in {
        "gift_mark", "gift_amount", "gift_pick", "gift_limit"
    }]
    view.hits += [
        hit("３" if source == "limit_page" else "２", 1109, 472),
        hit("２／３" if source == "pick_page" else "１／３", 140, 601),
        hit("2/10", 217, 602),  # The neighboring card is not selected.
    ]
    image = Image.new("RGB", BASE)
    ImageDraw.Draw(image).point([(149, 554), (149, 569), (138, 562), (160, 562)], "white")
    crops = {
        (1094, 454, 26, 40): "2",
        (1093, 453, 28, 42): "3" if source == "limit_crop" else "２",
        (118, 590, 41, 25): "1/3",
        (123, 594, 33, 22): "1/13" if source == "pick_crop" else "１／３",
    }
    gifting.add_fields(view, image, lambda rect: crops.get(rect, ""))
    if source == "same":
        assert gifting._selection_state(view)["total"] == 1
        assert gifting.selected(view, 1)[0]["have"] == 3
    else:
        reason = "个人限额读数冲突" if source.startswith("limit") else "第 1 格已选数量/库存读数冲突"
        with pytest.raises(Manual, match=reason):
            gifting._selection_state(view)
        with pytest.raises(Manual, match="冲突"):
            gifting.selected(view, 1)


def _mumu_gift_frame(dx=0, *, last="1/5", third=None):
    """Replay the two marked cards after three selections on Android."""
    view = bag("厄什栗", selected=True)
    view.hits = [
        replace(h, text="今日可赠送：12") if h.text.startswith("今日可赠送") else h
        for h in view.hits if h.icon not in {"gift_mark", "gift_amount", "gift_limit", "trust", "gain"}
    ]
    image = Image.new("RGB", BASE)
    draw = ImageDraw.Draw(image)
    for x in (248 + dx, 880 + dx):
        draw.rectangle((x + 3, 613, x + 63, 614), fill=(140, 110, 240))
        draw.point([(x + 59, 554), (x + 59, 569), (x + 48, 562), (x + 70, 562)], "white")
    crops = {
        (1094, 454, 26, 40): "3", (1093, 453, 28, 42): "3",
        (1099, 217, 80, 30): "990/2500", (1060, 219, 44, 28): "+500",
        (276 + dx, 590, 41, 25): "2/2", (281 + dx, 594, 33, 22): "2/2",
        (277 + dx, 592, 38, 21): "2/2", (268 + dx, 594, 42, 20): "22",
        (908 + dx, 590, 41, 25): last, (913 + dx, 594, 33, 22): last,
        (909 + dx, 592, 38, 21): last if third is None else third,
        (900 + dx, 594, 42, 20): "51/5",  # The old crop included part of the cover.
    }
    gifting.add_fields(view, image, lambda rect: crops.get(rect, ""))
    return view


def _wait_for_three_gifts(device):
    plan = {"person": "厄什栗", "today": 12, "limit": 3, "trust": "990/2500", "origin": 123}
    return gifting._wait_batch_selection(client(device), plan, {3: 2, 11: 1}, 3, 400)


def test_android_two_stacks_recover_after_a_gap_without_reselecting():
    first = _mumu_gift_frame()
    gap = _mumu_gift_frame(last="")
    device = Replay(first, gap, first, _mumu_gift_frame(3))
    origin, info = _wait_for_three_gifts(device)
    assert (origin, info["total"], info["gain"]) == (126, 3, 500)
    assert info["picks"] == [
        {"card": 3, "slot": 284, "count": 2, "have": 2},
        {"card": 11, "slot": 916, "count": 1, "have": 5},
    ]
    assert not device.inputs


@pytest.mark.parametrize("last, third, reason", [
    ("1/5", "1/15", "读数冲突.*1/15.*1/5"),
    ("1/5", "51/5", "读数冲突.*1/5.*51/5"),
    ("2/1", "2/1", "已选 2 件超过库存 1 件"),
])
def test_android_genuine_quantity_conflicts_stop_before_a_later_clean_pair(last, third, reason):
    clean = _mumu_gift_frame()
    device = Replay(clean, _mumu_gift_frame(last=last, third=third), clean, clean)
    with pytest.raises(Manual, match="第 11 格.*" + reason):
        _wait_for_three_gifts(device)
    assert not device.inputs


@pytest.mark.parametrize("gain_crop", [(1068, 219, 43, 28), (1060, 219, 44, 28)])
def test_android_bag_reads_multiple_selected_quantities(gain_crop):
    view = bag(GUEST, selected=True)
    view.hits = [
        h
        for h in view.hits
        if h.icon not in (
            "gift_mark", "gift_amount", "gain", "gift_pick", "gift_limit", "trust"
        )
    ]
    image = Image.new("RGB", BASE)
    draw = ImageDraw.Draw(image)
    for x in (90, 169):
        draw.point(
            [(x + 59, 554), (x + 59, 569), (x + 48, 562), (x + 70, 562)],
            fill="white",
        )
        draw.point((x + 59, 562), fill="black")
    reads = {
        (1094, 454, 26, 40): "3",
        (1110, 218, 51, 28): "385/800",
        gain_crop: "+1400",
        (118, 590, 41, 25): "1/1",
        (197, 590, 41, 25): "2/9",
    }
    gifting.add_fields(view, image, lambda rect: reads.get(rect, ""))
    picks = [(h.text, h.point) for h in view.hits if h.icon == "gift_pick"]
    assert picks == [("1/1", (138, 602)), ("2/9", (217, 602))]
    assert gifting.icon(view, "gift_amount") == ""
    state = gifting._selection_state(view)
    assert state["total"] == 3
    assert state["picks"] == [
        {"card": 1, "slot": 123, "count": 1, "have": 1},
        {"card": 2, "slot": 202, "count": 2, "have": 9},
    ]


def test_android_bag_recovers_recipient_from_label_crops():
    view = bag(GUEST)
    view.hits = [
        h for h in view.hits if h.text != GUEST and "今日可接受" not in h.text
    ]
    reads = {
        (1045, 424, 150, 36): GUEST + "今日可接受",
        (1046, 425, 148, 34): GUEST + "今日可接受",
    }
    gifting.add_fields(view, Image.new("RGB", BASE), lambda rect: reads.get(rect, ""))
    assert gifting.person(view) == GUEST
    assert gifting.candidate(view)[0] == GUEST


@pytest.mark.parametrize("conflict", [hit(OTHER, 974, 180), hit(OTHER + "今日可接受", 1118, 440)])
def test_android_conflicting_names_are_not_treated_as_blurred(conflict):
    for selected, read in ((False, gifting.candidate), (True, gifting.selected)):
        view = bag(GUEST, selected=selected)
        view.hits.append(conflict)
        assert not gifting.visitor(view)
        with pytest.raises(Manual):
            read(view)


@pytest.mark.parametrize("label", ["厄什栗今日可接受", "古科今日可接受", ""])
def test_android_fading_acceptance_label_must_match_clear_name(label):
    view = bag("厄什栗", selected=True)
    view.hits = [h for h in view.hits if "今日可接受" not in h.text]
    view.hits.append(Hit(label, (1045, 424, 150, 36), .8968))
    if label == "厄什栗今日可接受":
        assert gifting.selected(view)[0]["person"] == "厄什栗"
    else:
        with pytest.raises(Manual):
            gifting.selected(view)


def test_android_selected_uses_accept_label_when_name_is_blurred():
    for view, read in (
        (bag(GUEST), gifting.candidate),
        (bag(GUEST, selected=True), gifting.selected),
    ):
        hits = [
            h
            for h in view.hits
            if not (
                h.text == GUEST
                and abs(h.point[0] - 974) <= 85
                and abs(h.point[1] - 180) <= 16
            )
        ]
        blurred = View(BASE, hits)
        assert blurred.scene == view.scene
        result = read(blurred)
        assert (result[0] if isinstance(result[0], str) else result[0]["person"]) == GUEST


def test_android_scrolled_gift_strip_uses_visible_card_centres_for_selection_and_counts():
    image = Image.new("RGB", BASE)
    draw = ImageDraw.Draw(image)
    purple = (140, 110, 240)
    draw.line((61, 613, 89, 613), purple)  # Leftmost card is clipped.
    for x in (107, 186, 265):
        draw.rectangle((x, 613, x + 62, 614), fill=purple)
    initial = bag(GUEST)
    gifting.add_fields(initial, image, lambda _: "")
    plan, point = gifting._batch_plan(initial, 0, "purple", count=1)
    assert plan["origin"] == 137 and point == (137, 583)
    assert plan["order"] == [1, 2, 3]
    view = bag(GUEST, selected=True)
    view.hits = [h for h in view.hits if h.icon not in ("gift_mark", "gift_amount")]
    draw.point([(163, 554), (163, 569), (152, 562), (174, 562)], fill="white")
    gifting.add_fields(view, image, lambda rect: "1/3" if rect == (132, 590, 41, 25) else "")
    assert gifting._selection_state(view)["picks"] == [{"card": 1, "slot": 137, "count": 1, "have": 3}]


def test_rarity_preference_and_count_control_selection():
    view = bag(GUEST)
    view.hits = [h for h in view.hits if h.icon != "gift_choice"]
    image = Image.new("RGB", BASE)
    draw = ImageDraw.Draw(image)
    # Slot 1 (x=90): gold with heart; Slot 2 (x=169): purple without heart; Slot 3 (x=248): purple with heart.
    draw.point([(115, 613), (129, 614)], (251, 208, 93))
    draw.point([(104, 565), (112, 568), (111, 575)], (255, 112, 112))
    draw.point([(194, 613), (208, 614)], (140, 110, 240))
    draw.point([(273, 613), (287, 614)], (140, 110, 240))
    draw.point([(262, 565), (270, 568), (269, 575)], (255, 112, 112))
    gifting.add_fields(view, image, lambda _: "")

    # Both hearts come before ordinary cards. Purple wins a tie.
    assert gifting.candidate(view, 0, "favorite")[1] == (281, 583)
    favorites, _ = gifting._batch_plan(view, 0, "favorite", count=3)
    assert favorites["order"] == [3, 1, 2] and favorites["want"] == 2

    # Prefer purple: loved purple (slot 3) -> normal purple (slot 2) -> loved gold (slot 1).
    assert gifting.candidate(view, 0, "purple")[1] == (281, 583)
    plan_purple, _ = gifting._batch_plan(view, 0, "purple", count=2)
    assert plan_purple["order"] == [3, 2, 1] and plan_purple["want"] == 2

    # Prefer gold: loved gold (slot 1) -> loved purple (slot 3) -> normal purple (slot 2).
    assert gifting.candidate(view, 0, "gold")[1] == (123, 583)
    plan_gold, _ = gifting._batch_plan(view, 0, "gold", count=1)
    assert plan_gold["order"] == [1, 3, 2] and plan_gold["want"] == 1


@pytest.mark.parametrize("strategy, order", [
    ("favorite", [4, 5, 3, 2, 1]),
    ("purple", [4, 5, 2, 3, 1]),
    ("gold", [3, 1, 4, 5, 2]),
])
def test_gift_strategies_prefer_the_leftmost_tie_and_skip_unknown_quality(strategy, order):
    view = bag(GUEST)
    view.hits.extend([
        Hit("偏好", (485, 550, 67, 67), 1, "gift_slot"),
        Hit("偏好", (406, 550, 67, 67), 1, "gift_purple"),
        Hit("普通", (90, 550, 67, 67), 1, "gift_gold"),
        Hit("偏好", (327, 550, 67, 67), 1, "gift_purple"),
        Hit("偏好", (248, 550, 67, 67), 1, "gift_gold"),
        Hit("普通", (169, 550, 67, 67), 1, "gift_purple"),
    ])
    plan, _ = gifting._batch_plan(view, 0, strategy)
    assert plan["order"] == order
    assert gifting.candidate(view, slot=2, rarity=strategy)[1] == (202, 583)
