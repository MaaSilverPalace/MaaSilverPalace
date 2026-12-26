"""Guard the quantity dialog against overlapping OCR reads during transitions."""

from dataclasses import replace

import pytest

from msa import screens
from msa.states import identify
from msa.vision import Hit, View
from tests.test_pc_adaptation import quantity


@pytest.fixture(params=["android", "pc"])
def exchange(request):
    if request.param == "pc":
        return quantity(have=0, held=6)
    labels = [
        ("精力补充SUH", 443, 192), ("稳定剂", 539, 357), ("精力", 738, 358),
        ("1/6", 557, 328), ("60", 767, 327), ("兑换次数：1", 640, 403),
        ("6", 794, 443), ("0/240", 1174, 40),
        ("取消", 496, 507), ("确认", 780, 506),
    ]
    return View(screens.BASE, [Hit(text, (x - 6, y - 6, 12, 12)) for text, x, y in labels])


def assert_blocked(page):
    assert screens.stabilizer_exchange(page) is None
    assert identify(page).key != "energy_exchange"


def test_valid_exchange_at_zero_energy(exchange):
    buttons = ((754, 479), (525, 479)) if exchange.pc else ((780, 506), (496, 507))
    assert screens.stabilizer_exchange(exchange) == (6, "0/240", *buttons)
    assert identify(exchange).key == "energy_exchange"


@pytest.mark.parametrize("field,other", [
    ("1/6", "2/6"), ("1/6", "1/5"), ("60", "120"), ("60", "6O"),
    ("兑换次数：1", "2"), ("6", "5"), ("0/240", "60/240"), ("0/240", "0/200"),
])
@pytest.mark.parametrize("score", [.50, .99])
def test_conflicting_number_vetoes_even_a_confident_match(exchange, field, other, score):
    original = next(h for h in exchange.hits if h.text == field)
    exchange.hits.append(replace(original, text=other, score=score))
    assert_blocked(exchange)


def test_pc_slider_minimum_cannot_have_an_alternative_value():
    page = quantity()
    original = next(h for h in page.hits if h.text == "1")
    page.hits.append(replace(original, text="2"))
    assert_blocked(page)


def test_balance_still_visible_behind_the_dialog_blocks_confirmation(exchange):
    exchange.hits.append(Hit("30/240+", (1013, 26, 71, 29), .82))
    assert_blocked(exchange)


@pytest.mark.parametrize("warning", [
    "晶体", "充值", "消耗", "支付", "溢出", "购买", "不足", "重试", "上限",
])
def test_warning_vetoes_exchange_even_when_amounts_match(exchange, warning):
    exchange.hits.append(Hit(warning, (610, 260, 60, 20), .51))
    assert_blocked(exchange)


@pytest.mark.parametrize("field", ["1/6", "60", "兑换次数：1", "6", "0/240"])
def test_uncertain_number_cannot_confirm_exchange(exchange, field):
    exchange.hits = [replace(h, score=.91) if h.text == field else h for h in exchange.hits]
    assert_blocked(exchange)
