"""Simulated PC visitors. Every input remains in the fake controller's list."""

from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from msa import entry, gifting, pc_gift, pc_hud
from msa.flow import Manual
from msa.ledger import Ledger
from tests.test_pc_adaptation import replay
from tests.test_pc_layout import city, hit, page

WHO = "厄什栗"


def inventory(*, selected=False, today=8, quota=2):
    view = page(
        ("赠送礼物", 101, 37),
        ("默契等级", 1158, 119),
        (WHO, 1011, 169),
        (WHO + "今日可接受", 1136, 456),
        (str(quota), 1127, 483),
        (f"今日可赠送：{today}", 1140, 514),
        ("60/500", 1168, 222),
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


def test_pc_gifting_from_visitor_to_verified_change(tmp_path):
    visit = page(
        ("提示", 640, 276),
        ("取消", 525, 426),
        ("确认", 754, 426),
        (f"是否返回事务所，向{WHO}赠送礼物？", 640, 350),
    )
    home = city()
    pc_hud.enrich(home)
    home.hits.extend([hit("F", 630, 375), hit("对话", 732, 375)])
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
    gifting.run(
        runner, book, {"tab": "gift"}, "run", {"recipient": WHO, "reserve": 5}, None
    )
    assert taps == [(754, 426), "F", (978, 356), (86, 583), (1147, 655)]
    assert runner.claim_started
    assert book.latest("gift")["state"] == "verified"
    assert book.latest("gift")["after"]["today"] == 7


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
