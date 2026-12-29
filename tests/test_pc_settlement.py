"""PC-only battle guards and ledger reconciliation on recorded inputs."""

from dataclasses import replace
from datetime import datetime
from unittest.mock import Mock

import pytest
from PIL import Image

from msa import combat, energy, pc_hud, rewards, screens, vision
from msa.flow import Manual
from msa.ledger import Ledger
from msa.practice import Practice
from tests.test_pc_adaptation import replay, stage
from tests.test_pc_layout import city, hit, page


def pc_offer(*, weekly=False):
    view = page(
        ("领取奖励", 365, 192),
        ("可消耗精力领取对应奖励，请确认是否领取", 513, 249),
        ("消耗x60获取奖励" if weekly else "消耗x30获取奖励", 534, 318),
        ("放弃奖励", 525, 507),
        ("领取奖励", 753, 507),
    )
    if not weekly:
        view.hits.append(hit("消耗x60获取2倍奖励", 547, 408))
    return view


@pytest.mark.parametrize("weekly", [False, True])
@pytest.mark.parametrize("hint", ["", "49/240+", "49/240（"])
def test_pc_stage_balance_uses_the_entrance_position(weekly, hint):
    view = stage(have=49, weekly=weekly)
    view.hits.pop(6)
    if hint:
        view.hits.append(replace(hit(hint, 1118, 39), score=.885))
    assert not screens.energy(view)
    read = Mock(return_value="49/240")
    vision.verify_stage_energy(view, read)
    assert screens.energy(view) == "49/240"
    assert screens.refill_icon(view) == ((1159, 41) if hint == "49/240+" else None)
    assert [c.args for c in read.call_args_list] == [
        ((1090, 29, 61, 24), .96), ((1092, 30, 58, 22), .96)
    ]


def test_pc_fourth_tier_icon_glint_requires_two_matching_numeric_crops():
    view = stage(have=56)
    view.hits[:2] = [hit("证人的裁决", 113, 43), hit("证人的裁决·四阶", 1035, 80)]
    view.hits[6] = hit(".56/240+", 1118, 39)
    assert not screens.energy(view)
    read = Mock(side_effect=["56/240", "56/240"])
    vision.verify_stage_energy(view, read)
    assert [c.args for c in read.call_args_list] == [
        ((1090, 29, 61, 24), .96), ((1092, 30, 58, 22), .96)
    ]
    assert screens.energy(view) == "56/240"
    assert screens.refill_icon(view) == (1159, 41)


@pytest.mark.parametrize(("hint", "second"), [
    (".56/240+", "55/240"), (".56/240+", ""), (".55/240+", "56/240"),
    ("..56/240+", "56/240"), ("A56/240+", "56/240"), ("5.6/240+", "56/240"),
    (".156/240+", "56/240"), (".56/240+1", "56/240"),
])
def test_pc_stage_glint_never_overrides_other_text_or_crop_disagreement(hint, second):
    view = stage(have=56)
    original = hit(hint, 1118, 39)
    view.hits[6] = original
    read = Mock(side_effect=["56/240", second])
    vision.verify_stage_energy(view, read)
    assert view.hits[6] == original
    assert not screens.energy(view)
    assert not screens.refill_icon(view)


@pytest.mark.parametrize("weekly", [False, True])
def test_pc_reward_panel_rejects_leading_dot_even_when_both_crops_agree(weekly):
    view = pc_offer(weekly=weekly)
    view.hits.append(hit(".56/240+", 1193, 39))
    read = Mock(return_value="56/240")
    vision.verify_pc_reward_energy(view, read)
    assert read.call_count == 2
    assert not screens.energy(view)


@pytest.mark.parametrize("case", ["different", "conflict", "price", "duplicate", "confirm",
                                  "moved", "fading", "bad_total", "missing_weekly_count"])
def test_pc_stage_balance_does_not_override_conflicts_or_invalid_entrances(case):
    view = stage(have=49, weekly=case == "missing_weekly_count")
    view.hits[6] = replace(view.hits[6], score=.885)
    if case == "conflict":
        view.hits[6] = replace(view.hits[6], text="45/240+")
    elif case == "price":
        view.hits.pop(5)
    elif case == "duplicate":
        view.hits.append(replace(view.hits[6], text="48/240+"))
    elif case == "confirm":
        view.hits.append(hit("确认", 670, 510))
    elif case == "moved":
        view.hits[6] = replace(hit("49/240+", 1193, 39), score=.885)
    elif case == "fading":
        view.transition = True
    elif case == "missing_weekly_count":
        view.hits.pop()
    first = "49/200" if case == "bad_total" else "49/240"
    read = Mock(side_effect=[first, "50/240" if case == "different" else first])
    vision.verify_stage_energy(view, read)
    assert not screens.energy(view)


@pytest.mark.parametrize("hint", ["", "43/240+", "43/240（", "43/240("])
@pytest.mark.parametrize("weekly", [True, False])
def test_pc_offer_recovers_current_balance_without_the_icon_or_plus(hint, weekly):
    view = pc_offer(weekly=weekly)
    if hint:
        view.hits.append(replace(hit(hint, 1193, 38), score=.81))
    assert not screens.energy(view)
    read = Mock(return_value="43/240")
    vision.verify_pc_reward_energy(view, read)
    assert screens.energy(view) == "43/240"
    assert bool(screens.weekly_offer(view)) == weekly
    assert bool(screens.reward_prompt(view)) != weekly
    assert [c.args for c in read.call_args_list] == [
        ((1163, 29, 61, 24), .96), ((1164, 28, 60, 26), .96)
    ]


@pytest.mark.parametrize("case", ["android", "conflict", "partial", "pay", "extra", "changed",
                                  "invalid", "bad_total", "wrong_area", "fading", "unknown"])
def test_pc_reward_energy_fails_closed_on_other_or_inconsistent_frames(case):
    view = pc_offer()
    if case == "android":
        view.pc = False
    if case == "partial":
        view.hits.pop()
    if case == "pay":
        view.hits.append(hit("购买", 650, 380))
    if case == "extra":
        view.hits.extend([hit("43/240+", 1193, 39), hit("44/240+", 1210, 39)])
    if case == "fading":
        view.transition = True
    if case in ("conflict", "wrong_area"):
        view.hits.append(replace(hit("42/240+" if case == "conflict" else "43/240+",
                                     1193 if case == "conflict" else 1040, 40), score=.82))
    if case == "unknown":
        view = page(("领取奖励", 733, 374), ("F", 632, 373))
    first = {"invalid": "241/240", "bad_total": "43/200"}.get(case, "43/240")
    read = Mock(side_effect=[first, "44/240" if case == "changed" else first])
    vision.verify_pc_reward_energy(view, read)
    assert not screens.energy(view)


@pytest.mark.parametrize("text,expected", [
    ("062/240+", "62/240"), ("162/240+", ""), ("063/240+", ""), ("062/200+", ""),
])
def test_pc_offer_merged_icon_requires_both_digit_crops(text, expected):
    view = pc_offer()
    view.hits.append(vision.Hit(text, (1141, 25, 108, 27), .846))
    read = Mock(side_effect=["62/240", "62/240"])
    vision.verify_pc_reward_energy(view, read)
    assert read.call_count == 2 and screens.energy(view) == expected


def test_pc_payout_still_requires_selection_and_two_matching_live_frames():
    image = Image.new("RGB", screens.BASE)
    image.paste((240, 215, 106), (870, 312, 882, 324))
    runner, taps = replay(*[image] * 4)
    balances = iter(["43/240", "43/240", "43/240", "40/240"])

    def read(_):
        view, value = pc_offer(), next(balances)
        vision.verify_pc_reward_energy(view, lambda *_: value)
        return view

    runner.vision.read = read
    assert rewards.stable(runner, Practice()).energy == "43/240"
    with pytest.raises(Manual, match="正在变化"):
        rewards.stable(runner, Practice())
    assert not taps


@pytest.mark.parametrize("change", ["", "unrelated", "amount", "multiple", "cost"])
def test_refill_receipt_during_loading_is_single_use(change):
    def result(n="60"):
        return page(("已获得", 640, 156), (n, 640, 438), ("点击空白区域关闭", 640, 660))

    fresh = result("600" if change == "amount" else "60")
    if change == "multiple":
        fresh.hits.append(hit("1", 736, 438))
    if change == "cost":
        fresh.hits.append(hit("购买", 640, 385))
    r, taps = replay(fresh, result())
    r.refill_result_pending = change != "unrelated"
    if change:
        with pytest.raises(Manual):
            energy.dismiss_refill_result(r, result())
        assert not taps
    else:
        energy.dismiss_refill_result(r, result())
        with pytest.raises(Manual):
            energy.dismiss_refill_result(r, result())
        assert taps == [(640, 660)]


@pytest.mark.parametrize("case", ["clear", "确认", "消耗x80获取奖励", "weekly", "weekly_gap", "stuck"])
def test_fading_world_hud_between_claim_and_success_never_repeats_claim(tmp_path, case):
    world = city()
    pc_hud.enrich(world)
    marker = city()
    marker.hits.extend([hit("F", 629, 374), hit("领取奖励", 731, 374)])
    if case in ("确认", "消耗x80获取奖励"):
        marker.hits.append(hit(case, 640, 308))
    pc_hud.enrich(marker)
    if case.startswith("weekly"):
        marker = pc_offer(weekly=True)
        if case == "weekly":
            marker.hits.append(hit("94/240+", 1193, 38))
    win = page(("历练成功", 639, 159), ("获得", 639, 189),
               ("退出历练", 469, 658), ("再来一次", 809, 657))
    r, taps = replay(world, *[marker] * (10 if case == "stuck" else 1), win, win)
    book = Ledger(r.serial, r.emit, tmp_path)
    pending = book.save({
        "kind": "battle", "id": "result", "task": screens.battle_task("四阶", "凶手的执意"),
        "before": {"cost": 30, "have": "94/240"},
    }, "pending", "单倍领奖", claim="single")
    if case == "clear":
        assert rewards.finish(r, book, pending)["receipt"]
        with pytest.raises(Manual):
            rewards.finish(r, book, pending)
        assert taps == [(469, 658)]
    else:
        with pytest.raises(Manual):
            rewards.finish(r, book, pending)
        assert not taps and book.latest("battle") == pending


def _scrolling_receipt(columns=(416, 514, 612, 711, 809, 909), dx=0):
    # PC capture: six first-row badges and a seventh on the next row.
    return page(
        ("历练成功", 639, 159), ("获得", 639, 189),
        ("退出历练", 470 + dx, 658), ("再来一次", 809, 657),
        ("消耗：", 791, 624), ("30", 832, 623),
        ("500", 485, 375), ("150", 882, 374), ("500", 584, 485),
        ("双倍", 415, 398), *(("双倍", x + dx, 287 + dx) for x in columns),
    )


def _double_pending(book):
    return book.save({
        "kind": "battle", "id": "result", "task": screens.battle_task("三阶", "逃犯的计谋"),
        "before": {"cost": 60, "have": "87/240"},
    }, "pending", "双倍领奖", claim="double")


def test_pc_scrolling_double_waits_for_same_row_and_exits_once(tmp_path):
    receipt = _scrolling_receipt()
    missing = _scrolling_receipt(())
    old = _scrolling_receipt(())
    old.hits.append(hit("双倍", 809, 300))
    fresh = _scrolling_receipt((416, 909), dx=2)
    r, taps = replay(receipt, missing, replace(receipt, transition=True), old, receipt, fresh)
    book = Ledger(r.serial, r.emit, tmp_path)
    result = rewards.finish(r, book, _double_pending(book))
    assert result["receipt"] and result["loot"] == {}
    assert taps == [(472, 658)]


@pytest.mark.parametrize("case", ["isolated", "disjoint", "charge"])
def test_pc_scrolling_double_rejects_unstable_or_unsafe_receipts(tmp_path, case):
    a, b = _scrolling_receipt((416, 514)), _scrolling_receipt((809, 909))
    if case == "isolated":
        a = b = _scrolling_receipt((416,))
    if case == "charge":
        b = _scrolling_receipt()
        b.hits.append(hit("购买60晶体", 640, 450))
    r, taps = replay(*([a, b] * 24))
    book = Ledger(r.serial, r.emit, tmp_path)
    pending = _double_pending(book)
    with pytest.raises(Manual, match="额外消耗" if case == "charge" else "等待结算超时"):
        rewards.finish(r, book, pending)
    assert not taps and book.latest("battle") == pending


def test_weekly_requires_budget_two_consistent_frames_and_no_paid_revival():
    v = page(
        ("领取奖励", 364, 192),
        ("放弃奖励", 525, 507),
        ("领取奖励", 754, 507),
        ("本周可收取奖励次数：3/3", 626, 300),
        ("消耗：60", 639, 382),
        ("120/240", 1119, 40),
    )
    row = {"before": {"weekly": 3, "cost": 60, "have": "120/240"}, "progress": "1/1"}
    runner, taps = replay(v, v, v, v)
    runner.allow_weekly = True
    settings = Practice(reward="weekly")
    assert rewards.weekly_result(runner, row, settings).point == (754, 507)
    with pytest.raises(Manual):
        rewards.weekly_result(runner, row, Practice(reward="weekly", refill=True))
    v.hits.append(hit("消耗晶体", 633, 403))
    with pytest.raises(Manual):
        rewards.weekly_result(runner, row, settings)
    assert not taps


def test_weekly_defeat_only_offers_exit():
    v = page(
        ("战斗失败", 639, 159),
        ("提示", 640, 209),
        ("角色阅历", 450, 493),
        ("动机", 576, 493),
        ("演绎", 704, 493),
        ("手法", 830, 493),
        ("重试", 809, 657),
        ("消耗：60", 809, 621),
        ("退出历练", 469, 658),
        ("100/240", 1119, 40),
    )
    assert screens.weekly_exit(v).point == (469, 658)
    assert not screens.defeat(v)
    v.hits.append(hit("付费复活", 640, 509))
    assert not screens.weekly_exit(v)
    assert pc_hud.weekly_goal(v, "永恒与瞬息", "击败“生与死”")
    assert not pc_hud.weekly_goal(v, "告别与焚毁", "击败“生与死”")


def test_pc_double_indicator_refuses_both_selected():
    image = Image.new("RGB", (1280, 720))
    image.paste((240, 215, 106), (870, 402, 882, 414))
    assert rewards.selected(image, pc=True) == "double"
    assert rewards.selected(image) is None
    image.paste((240, 215, 106), (870, 312, 882, 324))
    assert rewards.selected(image, pc=True) is None


@pytest.mark.parametrize(
    "weekly,left,after,valid",
    [
        (True, 2, 60, True),
        (True, 3, 60, False),
        (True, 2, 90, False),
        (False, 0, 60, True),
        (False, 0, 61, True),
        (False, 0, 90, False),
        (False, 0, 180, False),
    ],
)
@pytest.mark.parametrize("outlier", [False, True])
def test_receipt_checks_both_counters_without_resubmitting(
    tmp_path, weekly, left, after, valid, outlier
):
    v = stage(after, weekly=weekly, left=left)
    # Initial stale reading, one high OCR outlier, then fresh evidence.
    prefix = [stage(120, weekly=weekly), stage(180, weekly=weekly)] if outlier else []
    runner, taps = replay(*prefix, *[v] * 8)
    runner.task = "battle_balance"
    runner.battle_name = "永恒与瞬息" if weekly else "实战锻炼"
    book = Ledger(runner.serial, runner.emit, tmp_path)
    row = {
        "kind": "battle",
        "id": "run",
        "claim": "weekly" if weekly else "double",
        "at": datetime.now().isoformat(timespec="seconds"),
        "receipt": True,
        "task": {"name": runner.battle_name + "·三阶"},
        "before": {"cost": 60, "have": "120/240"},
    }
    if weekly:
        row["before"]["weekly"] = 3
    if valid:
        assert combat.reconcile(runner, book, row) == f"{after}/240"
    else:
        with pytest.raises(Manual):
            combat.reconcile(runner, book, row)
    assert book.latest("battle")["matched"] is valid
    assert not taps


@pytest.mark.parametrize("case", [
    "jitter", "tick", "missing", "arc", "conflict", "motion", "extra", "changed", "price", "row",
    "bad_balance", "bad_price", "bad_choice", "buttons", "buttons_price", "buttons_balance", "buttons_stale",
])
def test_pc_reward_confirmation_revalidates_after_gap(tmp_path, case):
    def frame(x, have=95):
        view = pc_offer()
        view.hits[4] = hit("领取奖励", x, 507)
        view.hits.append(hit(f"{have}/240+", 1193, 38))
        return view

    have = 96 if case in ("tick", "missing", "arc") else 95
    frames = [frame(753), page(), frame(755, have), frame(758, have)]
    if case in ("jitter", "price"):
        # PC OCR can lose the decorative title or merge it with the blue ornament.
        frames[1] = frame(754)
        frames[1].hits.pop(4)
        del frames[2].hits[:2]
        frames[3].hits[0] = vision.Hit("领取奖励pSUH", (314, 173, 215, 46), .8026)
        if case == "price":
            frames[3].hits[2] = hit("消耗x60获取奖励", 534, 318)
            frames.extend([frames[3]] * 2)
    elif case == "row":
        frames[1] = frame(754)
        frames[1].hits.pop(5)
    elif case.startswith("buttons"):
        frames[1] = frame(754)
        del frames[1].hits[3:5]
        if case == "buttons_price":
            frames[1].hits[2] = hit("消耗x80获取奖励", 534, 318)
        elif case == "buttons_balance":
            frames[1].hits.append(hit("92/240+", 1150, 38))
        elif case == "buttons_stale":
            frames[1:] = [frames[1]] * 5
    elif case in ("missing", "arc", "conflict"):
        frames[1] = frame(754)
        if case == "missing":
            frames[1].hits.pop()
        elif case == "arc":
            frames[1].hits[-1] = hit("95/240(", 1193, 38)
        else:
            frames[1].hits.append(hit("92/240+", 1150, 38))
    elif case == "motion":
        frames = [frame(742 if n % 2 else 765) for n in range(6)]
    elif case == "extra":
        frames[2].hits.append(hit("消耗晶体10", 530, 367))
    elif case == "changed":
        frames[2:] = [frame(755, 92), frame(758, 92)]
    elif case == "bad_balance":
        frames[1] = frame(754, 92)
    elif case == "bad_price":
        frames[1] = frame(754)
        frames[1].hits[2] = hit("消耗x80获取奖励", 534, 318)
    image = Image.new("RGB", screens.BASE)
    image.paste((240, 215, 106), (870, 312, 882, 324))
    images = [image] * len(frames)
    if case == "bad_choice":
        frames[1] = frame(754)
        images[1] = Image.new("RGB", screens.BASE)
        images[1].paste((240, 215, 106), (870, 402, 882, 414))
    runner, taps = replay(*images)
    runner.vision.read = lambda _: frames.pop(0)
    book = Ledger(runner.serial, runner.emit, tmp_path)
    row = book.save({
        "kind": "battle", "id": "pc", "task": screens.BATTLE, "progress": "1/1",
        "before": {"cost": 30, "have": "95/240"}, "options": {},
    }, "verified", "胜利")
    if case in ("jitter", "tick", "missing", "arc", "row", "bad_balance", "bad_price", "bad_choice", "buttons"):
        result = rewards.submit(runner, book, row, Practice(reward="single"))
        assert result["before"]["have"] == f"{have}/240"
        assert taps == [(758, 507)] and not frames
    else:
        with pytest.raises(Manual):
            rewards.submit(runner, book, row, Practice(reward="single"))
        assert not taps and book.latest("battle") == row
