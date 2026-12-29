"""Simulated PC visitors. Every input remains in the fake controller's list."""

from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from msa import entry, gift_profile, gifting, pc_gift, pc_hud, pc_ui
from msa.flow import Manual
from msa.ledger import Ledger, exclusive
from msa.vision import Hit
from tests.test_pc_adaptation import replay
from tests.test_pc_layout import city, hit, page

WHO = "厄什栗"


@pytest.mark.parametrize(
    "subtitle,second,verified",
    [("厄什慄", WHO, True), ("厄什慄", "厄什慄", False), ("尔阁", WHO, False)],
)
def test_profile_variant_requires_matching_title_and_both_crops(subtitle, second, verified):
    view = page(
        ("默契等级", 455, 182), ("侧写", 85, 31), ("赠礼", 557, 162),
        (WHO, 97, 50), (subtitle, 236, 214),
    )
    reads = {(192, 198, 95, 36): WHO, (193, 197, 92, 37): second}
    gift_profile._pc_profile(view, lambda box, **_: reads.get(box, ""))
    assert bool(gift_profile.matching_body(view, WHO)) is verified


@pytest.mark.parametrize("change", ["", "mismatch", "duplicate", "shifted", "dialog"])
def test_faint_name_needs_unobscured_unique_visitor_and_two_matching_reads(change):
    view = page(("默契等级", 1191, 109))
    view.hits.append(Hit(WHO, (958 if change == "shifted" else 1002, 138, 72, 30), .89))
    if change == "duplicate":
        view.hits.append(Hit(WHO, (1001, 139, 72, 30), .91))
    if change == "dialog":
        view.hits.append(hit("确认", 754, 426))
    reads = {(999, 139, 78, 31): WHO, (1000, 141, 76, 28): "尔阁" if change == "mismatch" else WHO}
    pc_gift.verify_name(view, lambda box: reads.get(box, ""))
    assert pc_gift.person(view) == ("" if change else WHO)


def office(y):
    home = city()
    pc_hud.enrich(home)
    home.hits.extend([hit("互动", 721, 350), hit("对话", 721, 400), hit("F", 630, y)])
    return home


@pytest.mark.parametrize("after", ["ok", "unchanged", "moved", "extra", "overlay"])
def test_office_follows_the_f_legend_once(after):
    top, bottom = office(350), office(400)
    last = bottom
    if after == "unchanged":
        bottom = last = top
    elif after == "moved":
        last = top
    elif after == "extra":
        last = replace(last, hits=last.hits + [hit("F", 630, 350)])
    elif after == "overlay":
        last = replace(last, hits=last.hits + [hit("确认", 754, 426)])
    runner, taps = replay(top, top, bottom, *[last] * 8)
    runner.device.next_interaction = lambda: taps.append("down")
    if after == "ok":
        pc_gift.open_dialogue(runner)
        assert taps == ["down", "F"]
    else:
        with pytest.raises(Manual):
            pc_gift.open_dialogue(runner)
        assert taps == ["down"]


def test_office_waits_through_alternating_unknown_frames_without_scrolling_again():
    top, bottom = office(350), office(400)
    runner, taps = replay(top, top, *([page(), bottom] * 3), page(), bottom, bottom)
    runner.device.next_interaction = lambda: taps.append("down")
    pc_gift.open_dialogue(runner)
    assert taps == ["down", "F"]


def test_office_timeout_reports_the_missing_f_prompt_not_an_inventory_error():
    top = office(350)
    runner, taps = replay(top, top, *([page(), office(400)] * 5))
    runner.device.next_interaction = lambda: taps.append("down")
    with pytest.raises(Manual, match="滚轮切换.*对话.*F"):
        pc_gift.open_dialogue(runner)
    assert taps == ["down"]


def test_office_may_lose_movement_legends_but_not_the_label_or_key():
    def room():
        return page(("Enter", 84, 687), ("Alt", 1225, 68),
                    ("抓取", 1223, 578), ("观察", 1223, 606),
                    ("互动", 720, 350), ("回对话", 705, 399))

    crops = {
        (1161, 683): "功能轮盘", (1162, 684): "功能轮盘",
        (1181, 653): "缓行", (1183, 655): "缓行",
        (704, 390): "对话", (705, 392): "对话",
        (623, 393): "F", (622, 393): "F",
    }
    for missing in [None, *crops]:
        view = room()
        pc_ui.enrich(view, Image.new("RGB", view.size),
                     lambda roi, omitted=missing: "" if roi[:2] == omitted else crops.get(roi[:2], ""))
        pc_hud.enrich(view)
        if missing is None or missing[0] > 1100:
            assert pc_gift.office_action(view) == ("F", (630, 401))
        else:
            assert not pc_gift.office_action(view)


def expanded_office(*key_rows, dx=0, extra=(), chat=True, toolbar=True, borders=(), missing="", read=None):
    # Sanitized two-scale observations. No movement captions survived reliably.
    view = page(("互动", 720, 350), ("对话", 717 + dx, 399))
    if missing:
        skipped = ("互动", "对话") if missing == "both" else (missing,)
        view.hits = [h for h in view.hits if h.text not in skipped]
    view.hits.extend(hit(*label) for label in extra)
    if toolbar:
        view.hits.extend([hit("Alt", 722, 68), hit("F1", 888, 67), hit("F2", 945, 67),
                          hit("F3", 1002, 68), hit("动能轮盘", 1195, 689), hit("F", 1120, 150)])
    if chat:
        view.hits.append(hit("Enter", 69, 686))
    image = Image.new("RGB", view.size)
    draw = ImageDraw.Draw(image)
    for row in borders:
        draw.rectangle((665, row - 18, 831, row + 19), outline=(240, 216, 158))
    for row in key_rows:
        draw.rectangle((621, row - 8, 639, row + 9), outline="white")
        draw.line((628, row - 4, 628, row + 5), fill="white")
        draw.line((628, row - 4, 633, row - 4), fill="white")
        draw.line((628, row, 632, row), fill="white")
    pc_ui.enrich(view, image, read)
    pc_hud.enrich(view)
    return view


@pytest.mark.parametrize("missing,y", [("互动", 350), ("对话", 400)])
@pytest.mark.parametrize("conflict", [False, True])
def test_office_recovers_one_missing_caption_from_only_the_panel(missing, y, conflict):
    reads = []

    def read(box, *_):
        reads.append(box)
        if box == (704, y - 10, 36, 22):
            return missing
        if box == (705, y - 8, 33, 18):
            return "其他" if conflict else missing
        return ""

    view = expanded_office(400, chat=False, toolbar=False, borders=(400,), missing=missing, read=read)
    if conflict:
        assert pc_gift.office_action(view) is None
    else:
        assert pc_gift.office_action(view) == ("F", (630, 401))
        assert reads == [(704, y - 10, 36, 22), (705, y - 8, 33, 18)]


@pytest.mark.parametrize("row,action", [(350, "wheel"), (400, "F")])
def test_office_recovers_both_labels_only_from_a_focused_keycap(row, action):
    fields = {(704, 340): "互动", (705, 342): "互动", (704, 390): "对话", (705, 392): "对话"}
    reads = []

    def read(box, *_):
        reads.append(box[:2])
        return fields.get(box[:2], "")

    def panel(*keys, borders, extra=()):
        return expanded_office(*keys, missing="both", chat=False, toolbar=False,
                               borders=borders, extra=extra, read=read)

    for incomplete in (panel(row, borders=()), panel(borders=(row,)), panel(row, borders=(750 - row,)),
                       panel(row, borders=(row,), extra=(("购买", 640, 390),))):
        assert not pc_gift.office_action(incomplete)
    assert not reads
    assert pc_gift.office_action(panel(row, borders=(row,)))[0] == action
    assert reads == list(fields)
    fields[705, 392] = "交易"
    assert not pc_gift.office_action(panel(row, borders=(row,)))


@pytest.mark.parametrize("missing", ["", "both"])
@pytest.mark.parametrize("label", ["解锁训练", "交易", "互动", "离开"])
def test_office_crops_cannot_replace_a_conflicting_action(missing, label):
    def read(box, *_):
        return "互动" if box[1] in (340, 342) else "对话"

    view = expanded_office(400, borders=(400,), extra=((label, 721, 400),), missing=missing, read=read)
    assert not pc_gift.office_action(view)
    runner, taps = replay(*([view] * 6))
    with pytest.raises(Manual):
        pc_gift.open_dialogue(runner)
    assert not taps


def test_expanded_office_with_missing_key_recovers_and_uses_the_selected_row_once():
    top = expanded_office(350)
    bottom = expanded_office(400, chat=False)
    gap = expanded_office()
    assert gap.scene == "home" and not pc_gift.office_action(gap)
    assert pc_gift.office_action(bottom) == ("F", (630, 401))
    runner, taps = replay(top, top, bottom, gap, bottom, expanded_office(400, dx=-12))
    runner.device.next_interaction = lambda: taps.append("down")
    pc_gift.open_dialogue(runner)
    assert taps == ["down", "F"]


def test_expanded_office_requires_a_single_aligned_key_and_unobstructed_hud():
    for view in (expanded_office(350, 400), expanded_office(400, dx=-40),
                 expanded_office(400, extra=(("确认", 754, 426),)),
                 expanded_office(400, extra=(("击败所有敌人：1/10", 155, 228),))):
        assert not pc_gift.office_action(view)
    partial = page(("互动", 720, 350), ("对话", 717, 399), ("F", 630, 400),
                   ("F1", 888, 67), ("F2", 781, 67), ("Alt", 722, 68))
    pc_hud.enrich(partial)
    assert not pc_gift.office_action(partial)


def test_office_can_use_the_panel_alone_but_waits_for_highlight_and_key_to_agree():
    def panel(*rows, borders=()):
        return expanded_office(*rows, borders=borders, chat=False, toolbar=False)

    top = panel(350, borders=(351,))
    bottom = panel(400, borders=(398,))
    assert pc_gift.office_action(top)[0] == "wheel"
    assert pc_gift.office_action(bottom)[0] == "F"
    conflict = expanded_office(400, borders=(350,))
    for uncertain in (panel(400), panel(borders=(400,)), conflict,
                      expanded_office(350, borders=(350, 400))):
        assert not pc_gift.office_action(uncertain)
    runner, taps = replay(bottom, conflict, bottom, bottom)
    pc_gift.open_dialogue(runner)
    assert taps == ["F"]
    runner, taps = replay(*([conflict] * 6))
    with pytest.raises(Manual):
        pc_gift.open_dialogue(runner)
    assert not taps


@pytest.mark.parametrize("key_y,action", [(343, "wheel"), (393, "F")])
def test_office_dialogue_when_ocr_joins_caption_with_icon(key_y, action):
    def read(box, *args):
        if box[:2] in ((67, 680), (70, 681)):
            return "Enter"
        return "F" if box[:2] in ((622, key_y), (623, key_y)) else ""

    for x, y in [(705, 350), (695, 350), (705, 331)]:
        view = page(
            ("功能轮盘Tab", 1203, 689), ("缓行", 1199, 661),
            ("观察", 1217, 605), ("抓取", 1223, 578), ("Alt", 1225, 69),
            ("互动", x, y), ("对话", 718, 400),
        )
        pc_ui.enrich(view, Image.new("RGB", view.size), read)
        pc_hud.enrich(view)
        if (x, y) == (705, 350):
            assert pc_gift.office_action(view)[0] == action
        else:
            assert not pc_gift.office_action(view)


def inventory(*, selected=False, today=8, quota=2, trust="60/500"):
    view = page(
        ("赠送礼物", 101, 37),
        ("默契等级", 1158, 119),
        (WHO, 1011, 169),
        (WHO + "今日可接受", 1136, 456),
        (str(quota), 1127, 483),
        (f"今日可赠送：{today}", 1140, 514),
        (trust, 1168, 222),
    )
    if selected:
        view.hits += [
            hit("清空选择", 935, 656),
            hit("赠送", 1147, 655),
            hit("大耳兔奶糖", 219, 382),
            hit("可作为礼物赠送", 222, 417),
            hit("+200", 1111, 222),
            hit("1/6", 96, 601),
        ]
    else:
        view.hits.append(hit("请选择要赠送的礼物", 1110, 658))
    image = Image.new("RGB", (1280, 720))
    draw = ImageDraw.Draw(image)
    for x in range(86, 86 + 64 * 14, 64):
        draw.rectangle((x - 27, 556, x + 27, 610), outline="white", width=2)
    draw.rectangle((67, 565, 79, 579), fill=(240, 102, 110))
    draw.rectangle((73, 605, 98, 608), fill=(145, 110, 230))
    if selected:
        draw.rectangle((97, 557, 119, 574), fill="white")
        draw.rectangle((105, 564, 111, 568), fill="black")
    gifting.add_fields(view, image, lambda _: "")
    return view


def test_pc_gift_keeps_the_book_edition():
    view = inventory(selected=True)
    view.hits = [h for h in view.hits if h.text != "大耳兔奶糖"]
    view.hits.append(hit("《科学前沿（合订本）》", 219, 382))
    assert gifting.selected(view)[0]["item"] == "科学前沿（合订本）"


def test_inventory_is_measured_before_selecting_and_never_uses_a_touch_slot():
    bag = inventory()
    assert bag.scene == "gift_bag"
    assert gifting.candidate(bag) == (WHO, (86, 583))
    assert gifting.candidate(bag, 14) == (WHO, (918, 583))
    assert entry.exit_point(bag) == "esc"
    chosen = inventory(selected=True)
    before, point = gifting.selected(chosen)
    assert (before["person"], before["slot"], before["have"], point) == (
        WHO,
        86,
        6,
        (1147, 655),
    )
    assert gifting.selected(chosen, 1)[0] == before
    assert not entry.exit_point(chosen)
    with pytest.raises(Manual):
        gifting.selected(chosen, 2)
    with pytest.raises(Manual):
        gifting.candidate(
            replace(bag, hits=[h for h in bag.hits if h.icon != "gift_slot"]), 3
        )
    with pytest.raises(Manual):
        gifting.selected(replace(chosen, hits=chosen.hits + [hit("赠送", 1176, 655)]))
    assert not pc_gift._cards(Image.new("RGB", (1280, 720)))


@pytest.mark.parametrize("panel", [False, True])
def test_pc_gifting_from_visitor_to_verified_change(tmp_path, panel):
    visit = page(
        ("提示", 640, 276),
        ("取消", 525, 426),
        ("确认", 754, 426),
        (f"是否返回事务所，向{WHO}赠送礼物？", 640, 350),
    )
    home = city()
    pc_hud.enrich(home)
    home.hits.extend([hit("F", 630, 375), hit("对话", 732, 375)])
    if panel:
        home = expanded_office(400, chat=False, toolbar=False, borders=(400,))
    talk = page(
        ("赠送礼物", 978, 356),
        ("更换访客", 978, 406),
        ("离开", 957, 456),
        (WHO, 1028, 181),
    )
    assert entry.exit_point(talk) == (957, 456)
    bag = inventory()
    selected = inventory(selected=True)
    after = inventory(today=7, quota=1)
    runner, taps = replay(
        *(
            [visit] * 3
            + [home] * 3
            + [talk] * 3
            + [bag] * 3
            + [selected] * 3
            + [after] * 2
        )
    )
    book = Ledger(runner.serial, runner.emit, tmp_path)
    def tap(*point):
        if point == (1147, 655):
            assert runner.claim_started
        taps.append(point)

    runner.device.tap = tap
    gifting.run(
        runner, book, {"tab": "gift"}, "run", {"recipient": WHO, "reserve": 5}, None
    )
    assert taps == [(754, 426), "F", (978, 356), (86, 583), (1147, 655)]
    assert not runner.claim_started
    assert book.latest("gift")["state"] == "verified"
    assert book.latest("gift")["after"]["today"] == 7


def test_gift_waits_for_delayed_counter_animation_without_resubmitting(tmp_path):
    old, after = inventory(today=10, quota=1), inventory(today=9, quota=0)
    # The daily and personal counters repaint separately, even after the first good frame.
    runner, taps = replay(*([old] * 10), inventory(today=10, quota=0), after,
                          inventory(today=9, quota=1), old, after, after)
    book = Ledger(runner.serial, runner.emit, tmp_path)
    row = {
        "kind": "gift", "id": "late", "task": {"tab": "gift"}, "replay": True,
        "before": {"person": WHO, "today": 10, "limit": 1}, "state": "pending",
    }
    with exclusive(tmp_path):
        gifting.verify(runner, book, row)
        assert book.latest("gift")["after"]["today"] == 9
    assert not taps


@pytest.mark.parametrize("linger", [0, 2, 40])
def test_each_verified_gift_can_dismiss_its_own_receipt_once(tmp_path, linger):
    award = page(("已获得", 640, 156), ("10000", 640, 437), ("点击空白区域关闭", 640, 660))
    runner, taps = replay(*([award] * (2 + linger)), *([inventory(today=9, quota=1)] * 2),
                          award, award, *([inventory(today=8, quota=0)] * 2))
    book = Ledger(runner.serial, runner.emit, tmp_path)
    with exclusive(tmp_path):
        for i in range(2):
            row = {
                "kind": "gift", "id": str(i), "task": {"tab": "gift"}, "replay": True,
                "before": {"person": WHO, "today": 10 - i, "limit": 2 - i}, "state": "pending",
            }
            if linger == 40:
                with pytest.raises(Manual, match="未识别到赠礼结果"):
                    gifting.verify(runner, book, row)
                assert taps == [(640, 660)] and book.latest("gift") is None
                return
            gifting.verify(runner, book, row)
            assert book.latest("gift")["after"]["limit"] == 1 - i
            assert taps == [(640, 660)] * (i + 1)


@pytest.mark.parametrize("change", ["", "unsafe", "quota", "account", "overspend", "recipient"])
def test_gift_level_up_only_closes_a_free_receipt_then_checks_both_limits(tmp_path, change):
    award = page(("已获得", 640, 156), ("10000", 640, 437), ("点击空白区域关闭", 640, 660))
    fresh = replace(award, hits=award.hits + [hit("购买", 640, 512)]) if change == "unsafe" else award
    after = inventory(today=10 if change == "account" else 9, quota=1 if change == "quota" else 0)
    if change == "recipient":
        after.hits.append(hit("尔阁今日可接受", 1120, 455))
    if change == "overspend":
        after = inventory(today=8, quota=0)
    # A half-updated read that persists must time out without a second gift.
    runner, taps = replay(award, fresh, *([after] * (100 if change in {"quota", "account"} else 2)))
    book = Ledger(runner.serial, runner.emit, tmp_path)
    row = {
        "kind": "gift", "id": "last", "task": {"tab": "gift"}, "replay": True,
        "before": {"person": WHO, "today": 10, "limit": 1}, "state": "pending",
    }
    with exclusive(tmp_path):
        if change:
            with pytest.raises(Manual):
                gifting.verify(runner, book, row)
            assert book.latest("gift") is None
        else:
            gifting.verify(runner, book, row)
            assert book.latest("gift")["after"]["limit"] == 0
            assert book.latest("gift")["after"]["today"] == 9
            assert book.latest("free")["drops"] == [10000]
    assert taps == ([] if change == "unsafe" else [(640, 660)])


@pytest.mark.parametrize(
    "change", ["role", "limit", "quantity", "cost", "overlap", "multiple"]
)
def test_pc_no_confirmation_on_unverified_inventory(tmp_path, change):
    view = inventory(selected=True)
    if change == "role":
        view.hits = [
            h if h.text != WHO else hit("馨西亚二世", 1011, 169) for h in view.hits
        ]
    elif change == "limit":
        view.hits = [h for h in view.hits if h.icon != "gift_limit"]
    elif change == "quantity":
        view.hits.append(hit("2/6", 96, 601, "gift_amount"))
    elif change == "cost":
        view.hits.append(hit("购买", 633, 415))
    elif change == "multiple":
        view.hits.append(hit("已选", 150, 583, "gift_mark"))
    else:
        view.hits.append(hit("确认", 711, 421))
    runner, taps = replay(*([view] * 100))
    book = Ledger(runner.serial, runner.emit, tmp_path)
    with pytest.raises(Manual):
        gifting.run(runner, book, {"tab": "gift"}, "run", {"recipient": WHO}, None)
    assert not taps and book.latest("gift") is None


def test_pc_scene_cache_is_not_shared_with_android():
    view = inventory()
    assert view.scene == "gift_bag"
    view.pc = False
    assert view.scene != "gift_bag"
    view.pc = True
    assert view.scene == "gift_bag"


@pytest.mark.parametrize("shade", ["gold", "purple", "mixed", "other"])
def test_compact_inventory_reads_both_rows_below_the_dim_upper_edge(shade):
    view = page(
        ("赠送礼物", 99, 42), ("默契等级", 1191, 109), (WHO, 1037, 154),
        (WHO + "今日可接受", 1186, 481), ("！今日可赠送：12", 1194, 535),
        ("990/2500", 1190, 195), ("请选择要赠送的礼物", 1105, 657),
    )
    image = Image.new("RGB", view.size)
    draw = ImageDraw.Draw(image)
    gold, purple, other = (255, 214, 105), (146, 110, 230), (82, 233, 117)
    top, bottom = {"gold": (gold, gold), "purple": (purple, purple),
                   "mixed": (gold, purple), "other": (other, other)}[shade]
    for x in (73, 136, 199, 263):
        draw.line((x - 23, 568, x + 23, 568), fill=(54, 54, 52))
        draw.line((x - 24, 617, x + 24, 617), fill=(178, 141, 72))
        draw.line((x - 24, 618, x + 24, 618), fill=top)
        draw.line((x - 24, 619, x + 24, 619), fill=bottom)
    draw.rectangle((121, 579, 127, 588), fill=(254, 111, 111))
    crops = {(1157, 492): "3/3", (1156, 491): "3"}
    gifting.add_fields(view, image, lambda rect: crops.get(rect[:2], ""))
    if shade in ("mixed", "other"):
        with pytest.raises(Manual):
            gifting.candidate(view, rarity="purple")
        return
    assert gifting.candidate(view, rarity="purple") == (WHO, (136, 594))
    if shade == "purple":
        assert gifting.candidate(view) == (WHO, (136, 594))
    else:
        with pytest.raises(Manual):
            gifting.candidate(view)


def _highlighted_gift(index, *, change="", offset=0, slash=0):
    """Compact PC strip. Selection clips the centre of the purple gradient to white."""
    view = page(
        ("赠送礼物", 99, 42), ("默契等级", 1191, 109), (WHO, 1037, 154),
        (WHO + "今日可接受", 1187, 481), ("今日可赠送：12", 1193, 536),
        ("1890/2500", 1189, 194), ("+100", 1144, 193), ("礼物名称", 157, 445),
        ("可作为礼物赠送，提升与赠礼角色的默契", 237, 466),
        ("清空选择", 992, 657), ("赠送", 1168 + offset, 658),
    )
    image = Image.new("RGB", view.size)
    draw = ImageDraw.Draw(image)
    for i in range(16):
        if change == "hole" and i == 3:
            continue
        x = round(73 + 63.2 * i)
        draw.line((x - 23, 568, x + 23, 568), fill=(54, 54, 52))
        draw.rectangle((x - 24, 618, x + 24, 619), fill=(175, 128, 245))
    x = round(73 + 63.2 * index)
    draw.rectangle((x - 24, 618, x + 24, 619), fill=(228, 185, 250))
    if change != "no_edge":
        draw.rectangle((x - 24, 618, x - 20, 619), fill=(213, 165, 250))
    if change == "gold":
        draw.rectangle((x - 24, 618, x + 24, 619), fill=(255, 210, 96))
    if slash:
        draw.rectangle((x + 8, 618, x + 7 + slash, 619), fill="white")
    if change != "no_outline":
        draw.line((x - 25, 621, x + 25, 621), fill=(190, 189, 168))
        draw.line((x - 25, 622, x + 25, 622), fill=(255, 255, 226))
    if change != "no_badge":
        draw.rectangle((x + 9, 565, x + 33, 589), fill="white")
        draw.line((x + 16, 577, x + 26, 577), fill="black")
    crops = {(1154, 492): "3/3", (1156, 491): "3", (x - 5, 598): "1/5",
             (x - 6, 597): "1/6" if change == "stock" else "1/5"}
    gifting.add_fields(view, image, lambda rect: crops.get(rect[:2], ""))
    return view


@pytest.mark.parametrize("index", [0, 9, 15])
def test_pc_highlighted_card_keeps_the_row_after_a_gap(index):
    x = round(73 + 63.2 * index)
    chosen = _highlighted_gift(index)
    assert len([h for h in chosen.hits if h.icon == "gift_purple"]) == 16
    runner, taps = replay(chosen, _highlighted_gift(index, change="no_outline"), chosen,
                          _highlighted_gift(index, offset=3))
    before, point = gifting._single_selection(
        runner, 0, "purple", WHO, None, known={"slot": x, "quality": "gift_purple"})
    assert (before["slot"], before["have"], before["gain"], point) == (x, 5, "+100", (1171, 658))
    assert not taps


def test_pc_selected_quantity_slash_can_split_the_colour_bar():
    # In the settled PC frame the white slash masks columns 650–652.
    for width in range(1, 6):
        view = _highlighted_gift(9, slash=width)
        before, _ = gifting.selected(view, rarity="purple")
        assert (before["slot"], before["have"]) == (642, 5)
    for change, width in (("", 6), ("no_outline", 3), ("no_badge", 4), ("hole", 3), ("stock", 3)):
        with pytest.raises(Manual):
            gifting.selected(_highlighted_gift(9, slash=width, change=change), rarity="purple")


@pytest.mark.parametrize("change", ["hole", "no_outline", "no_badge", "no_edge", "gold", "stock"])
def test_pc_highlight_does_not_authorize_a_missing_or_different_card(change):
    bad = _highlighted_gift(9, change=change)
    runner, taps = replay(*[bad] * 6)
    with pytest.raises(Manual):
        gifting._single_selection(runner, 0, "purple", WHO, None,
                                  known={"slot": 642, "quality": "gift_purple"})
    assert not taps


@pytest.mark.parametrize("change", ["quality", "slot", "person", "item", "limit", "daily", "amount", "unstable"])
def test_pc_start_on_selected_gift_keeps_visible_terms_across_a_gap(tmp_path, change):
    first = _highlighted_gift(9)
    gap = _highlighted_gift(9, change="no_outline")
    changed = _highlighted_gift(10 if change == "slot" else 9, change="gold" if change == "quality" else "")
    if change in {"person", "item", "limit", "daily", "amount"}:
        altered = {
            "person": (WHO, "馨西亚二世"), "item": ("礼物名称", "其他礼物"),
            "limit": ("3", "2"), "daily": ("今日可赠送：12", "今日可赠送：11"), "amount": ("1/5", "1/4"),
        }
        old, new = altered[change]
        changed.hits = [replace(h, text=new) if h.text == old else h for h in changed.hits]
    frames = [gap, first] * 4 if change == "unstable" else [gap, changed, first, first]
    runner, taps = replay(first, *frames)
    book = Ledger(runner.serial, runner.emit, tmp_path)
    with pytest.raises(Manual):
        gifting.run(runner, book, {"tab": "gift"}, "run", {"recipient": WHO, "rarity": "purple"}, None)
    assert not taps and not book.latest("gift")


def test_pc_selected_card_rechecks_missing_quality_without_selecting_again(tmp_path):
    first = _highlighted_gift(9)
    after = inventory(today=11, quota=2, trust="1990/2500")
    runner, taps = replay(first, _highlighted_gift(9, change="no_edge"), first,
                          _highlighted_gift(9, offset=3), after, after)
    book = Ledger(runner.serial, runner.emit, tmp_path)
    gifting.run(runner, book, {"tab": "gift"}, "run", {"recipient": WHO, "rarity": "purple"}, None)
    assert taps == [(1171, 658)] and book.latest("gift")["state"] == "verified"


@pytest.mark.parametrize("strategy, preferred", [("favorite", 150), ("purple", 86), ("gold", 150)])
def test_pc_gift_strategy_uses_updated_card_position_after_a_gap(strategy, preferred):
    bag = inventory()
    bag.hits = [
        replace(h, text="普通") if h.icon == "gift_purple" else h
        for h in bag.hits if h.icon != "gift_choice"
    ]
    bag.hits.append(Hit("偏好", (123, 556, 54, 54), 1, "gift_gold"))
    gap = replace(bag, hits=[h for h in bag.hits if h.icon not in ("gift_purple", "gift_gold")])
    moved = replace(bag, hits=[
        replace(h, box=(h.box[0] + 2, *h.box[1:])) if h.icon in ("gift_purple", "gift_gold") else h
        for h in bag.hits
    ])
    runner, taps = replay(bag, gap, bag, moved, inventory(selected=True))
    assert gifting.prepare(runner, WHO, rarity=strategy) == WHO
    assert taps == [(preferred + 2, 583)]


@pytest.mark.parametrize("missing", ["quality", "name", "accept", "limit", "daily"])
def test_pc_selection_waits_for_inventory_fields_and_uses_latest_position_once(missing):
    bag = inventory()
    omit = {
        "quality": lambda h: h.icon in ("gift_purple", "gift_choice"),
        "name": lambda h: h.text == WHO,
        "accept": lambda h: h.text.endswith("今日可接受"),
        "limit": lambda h: h.icon == "gift_limit",
        "daily": lambda h: h.text.startswith("今日可赠送"),
    }[missing]
    empty = replace(bag, hits=[h for h in bag.hits if not omit(h)])
    shifted = replace(bag, hits=[
        replace(h, box=(h.box[0] + 3, *h.box[1:])) if h.icon else h for h in bag.hits
    ])
    runner, taps = replay(bag, empty, bag, empty, bag, shifted, inventory(selected=True))
    assert gifting.prepare(runner, WHO, rarity="purple") == WHO
    assert taps == [(89, 583)]


@pytest.mark.parametrize("change", ["quota", "daily", "role", "colour", "heart", "page", "cost"])
def test_pc_inventory_conflict_after_a_gap_never_selects(change):
    bag = inventory()
    changed = inventory(quota=1 if change == "quota" else 2, today=7 if change == "daily" else 8)
    if change == "role":
        changed.hits = [replace(h, text=h.text.replace(WHO, "馨西亚二世")) for h in changed.hits]
    if change in ("colour", "heart"):
        alternate = {"colour": {"icon": "gift_gold"}, "heart": {"text": "普通"}}[change]
        changed.hits = [replace(h, **alternate) if h.icon == "gift_purple" else h for h in changed.hits]
    if change == "page":
        changed = inventory(selected=True)
    if change == "cost":
        changed.hits.append(hit("购买", 700, 510))
    missing = replace(bag, hits=[h for h in bag.hits if h.icon != "gift_limit"])
    runner, taps = replay(bag, bag, missing, changed, changed, bag, bag)
    with pytest.raises(Manual):
        gifting.prepare(runner, WHO, rarity="purple")
    assert not taps


@pytest.mark.parametrize("missing,message", [
    ("gift_purple", "紫色或金色"), ("gift_limit", "个人限额"), ("animation", "切换"),
])
def test_pc_inventory_timeout_explains_what_was_not_verified(missing, message):
    bag = inventory()
    pending = page() if missing == "animation" else replace(
        bag, hits=[h for h in bag.hits if h.icon != missing]
    )
    runner, taps = replay(bag, *[pending] * 6)
    with pytest.raises(Manual, match=message):
        gifting.prepare(runner, WHO, rarity="purple")
    assert not taps


@pytest.mark.parametrize("change", ["ok", "missing", "gray", "quota", "gain", "stock",
                                    "dim", "partial", "different", "denominator", "delta",
                                    "full_conflict", "noise"])
def test_compact_inventory_requires_slot_quota_and_both_counter_crops(change):
    view = page(
        ("赠送礼物", 99, 42), ("默契等级", 1191, 109), (WHO, 1037, 154),
        (WHO + "今日可接受", 1186, 481), ("！今日可赠送：12", 1194, 535),
        ("+400780/1800", 1174, 193), ("永生花束", 157, 445),
        ("可作为礼物赠送，提升与赠礼角色的默契", 236, 466),
        ("清空选择", 992, 657), ("赠送", 1167, 658),
    )
    image = Image.new("RGB", view.size)
    draw = ImageDraw.Draw(image)
    for x in (73, 136, 199, 263):
        if change == "missing" and x == 136:
            continue
        draw.line((x - 23, 568, x + 23, 568), fill=(54, 54, 52))
        shade = (83, 73, 44) if change == "gray" and x == 73 else (255, 210, 96)
        draw.rectangle((x - 24, 618, x + 24, 619), fill=shade)
    draw.rectangle((82, 565, 106, 589), fill="white")
    draw.line((89, 577, 99, 577), fill="black")
    draw.line((82, 618, 83, 618), fill="white")
    crops = {
        (1157, 492): "3/3", (1156, 491): "2" if change == "quota" else "3",
        (1127, 185): "+400", (1129, 187): "+200" if change == "gain" else "+400",
        (1163, 185): "780/1800", (1164, 187): "780/1800",
        (68, 598): "1/8", (67, 597): "1/3" if change == "stock" else "1/8",
    }
    if change in {"dim", "partial", "different", "denominator", "delta"}:
        # The 3440×1440 captures lost the slash in the tighter box. The
        # separate left digit still read 3, with (+0) visible on the right.
        crops[1157, 492] = "373"
        crops[1154, 492] = {"denominator": "3/2", "delta": "(+0)"}.get(change, "3/3")
        text = WHO + ("今可接受" if change == "partial" else "今日可接受")
        view.hits[3] = replace(view.hits[3], text=text, score=.91)
        crops[1124, 470] = WHO + "今日可接受"
        crops[1122, 468] = ("尔阁" if change == "different" else WHO) + "今日可接受"
    if change in {"full_conflict", "noise"}:
        view.hits.extend([
            hit("3/3", 1180, 508), hit("373", 1180, 508), hit("0", 1180, 508),
            hit("(+0)", 1227, 508), hit("0/3", 1227, 508),
            replace(hit("0/3", 1180, 508), score=1 if change == "full_conflict" else .88),
        ])
    gifting.add_fields(view, image, lambda rect: crops.get(rect[:2], ""))
    if change == "full_conflict":
        assert view.find("gift_conflict")
    if change not in {"ok", "dim", "partial", "noise"}:
        with pytest.raises(Manual):
            gifting.selected(view, 1)
        return
    before, point = gifting.selected(view, 1)
    assert point == (1167, 658)
    assert (before["slot"], before["item"], before["have"]) == (73, "永生花束", 8)
    assert (before["limit"], before["today"], before["trust"]) == (3, 12, "780/1800")
    assert gifting.icon(view, "gain") == "+400"
    with pytest.raises(Manual):
        gifting.selected(view, 0)  # A gold item cannot substitute for preferred purple.


def _profile_frame(offset=0, body=WHO):
    return page(("侧写", 85, 32), (WHO, 97, 50), (body, 237, 214),
                ("默契等级", 455, 182), ("赠礼", 557 + offset, 162))


def test_pc_profile_discards_old_entry_after_gap_and_uses_latest_label():
    bag = inventory()
    runner, taps = replay(_profile_frame(), _profile_frame(), page(), _profile_frame(-4),
                          _profile_frame(4), bag)
    assert gifting._open_bag(runner, WHO) == (bag, WHO)
    assert taps == [(551, 191)]


@pytest.mark.parametrize("case", ["motion", "different"])
def test_pc_profile_rejects_unstable_or_changed_name(case):
    frames = [_profile_frame(8 if n % 2 else -8) for n in range(10)]
    if case == "different":
        frames[1] = _profile_frame(body="法索")
    runner, taps = replay(_profile_frame(), *frames)
    with pytest.raises(Manual):
        gifting._open_bag(runner, WHO)
    assert not taps


def test_pc_dialogue_waits_out_the_wheel_animation_and_missing_key():
    before, after = office(350), office(400)
    missing = replace(after, hits=[h for h in after.hits if h.text != "F"])
    runner, taps = replay(before, before, before, after, missing, after, after)
    runner.device.next_interaction = lambda: taps.append("wheel")
    pc_gift.open_dialogue(runner)
    assert taps == ["wheel", "F"]


def test_pc_grid_selects_once_then_waits_for_matching_border_and_name():
    def grid(active, offset):
        return page(("选择角色", 67, 31), ("默契度", 103, 657), (WHO, 1118, 568),
                    (WHO, 164 + offset, 118, "profile_candidate"),
                    ("选中", (164 if active else 68) + offset, 118, "profile_selected"))

    first = grid(False, 0)
    runner, taps = replay(first, page(), grid(False, 1), grid(False, 3),
                          first, first, grid(True, 1), grid(True, 2), _profile_frame())
    assert gift_profile.name(gift_profile.choose(runner, first, WHO)) == WHO
    assert taps == [(167, 118), "Esc"]
