"""Gift by visible position or preferred purple item. Never buy or switch recipients."""

from __future__ import annotations

import re

from . import gift_profile, pc_gift, screens
from .gifting_view import (
    DAILY_MAX,
    PERSON_MAX,
    NoGiftsLeft,
    _bag_choices,
    _batch_plan,
    _check_gift_readings,
    _selection_state,
    add_fields,
    candidate,
    config,
    daily,
    detail,
    gift_count,
    gift_rarity,
    icon,
    person,
    scene,
    selected,
    talk_controls,
    visit_blocked,
    visit_cancel,
    visitor,
    visitor_prompt,
)
from .pc_ultrawide import tap_left
from .ui_stability import near, stable_pair


def _gift_blocked(view):
    return screens.overlay(view) or screens.free_claim_blocked(view)


def _remember_bag(known, key, value):
    from .flow import Manual

    # Zero can be the placeholder while the visitor panel loads. A positive
    # allowance, once visible, must never be replaced (even by a zero).
    if key in ("今日余量", "个人限额") and key not in known and value in ("0", "00"):
        return
    if value and known.setdefault(key, value) != value:
        raise Manual(f"赠礼{key}读数冲突，未选择")


def _stable_bag(runner, first, read, **kwargs):
    from .jobs import stable

    def observe(view):
        try:
            return read(view)
        except NoGiftsLeft:
            # A no-action sample must agree on both counters and the recipient.
            return (visitor(view), daily(view), icon(view, "gift_limit")), ()

    observe(first)  # Preserve visible identity and terms before taking a fresh pair.
    value, point = stable(runner, observe, same=lambda a, b: a == b, blocked=_gift_blocked, **kwargs)
    if not point:
        raise NoGiftsLeft(f"{value[0]} · 今日赠礼次数已用完")
    return value, point


def _wait_batch_selection(runner, plan, expected_counts, total, previous_gain):
    from .flow import Manual
    from .jobs import stable

    confirmed = None

    def identity(info):
        return (
            info["item"], info["trust"], info["gain"],
            tuple((p["card"], p["have"]) for p in info["picks"]),
        )

    def read(view):
        nonlocal confirmed
        info = _selection_state(view)
        if info is None:
            return None
        if info["person"] != plan["person"]:
            raise Manual("赠礼对象已变化")
        if info["today"] != plan["today"] or info["limit"] != plan["limit"]:
            raise Manual("赠礼余量已变化，未送出")
        if plan["trust"] and info["trust"] != plan["trust"]:
            raise Manual("赠礼对象的默契读数已变化，未送出")
        if info["total"] > total:
            raise Manual("已选礼物数量超出预期，未送出")
        if info["total"] < total:
            return None
        if {p["card"]: p["count"] for p in info["picks"]} != expected_counts:
            raise Manual("已选礼物数量与预期不符，未送出")
        if info["gain"] <= previous_gain:
            return None  # The trust animation can finish after the badges appear.
        if not near((view.gift_origin,), (plan["origin"],), 4):
            return None
        current = identity(info)
        if confirmed is not None and confirmed != current:
            raise Manual("礼物、库存或加成读数冲突，未送出")
        confirmed = current
        return info, (view.gift_origin, *info["send"])

    info, (origin, *_) = stable(
        runner, read, attempts=16, same=lambda a, b: identity(a) == identity(b),
        timeout_message="未连续确认已选礼物，未送出", blocked=_gift_blocked,
    )
    return origin, info


def _select_batch(runner, target, slot, rarity="", count=PERSON_MAX):
    from .flow import Manual

    first, name = _open_bag(runner, target)
    expected = name or target
    known = {}

    def read_plan(view):
        _check_gift_readings(view)
        if view.pc or screens.overlay(view) or view.scene != "gift_bag":
            raise Manual("已离开安卓礼物库存，未选择")
        who, today, limit = visitor(view), daily(view), icon(view, "gift_limit")
        if expected and who and who != expected:
            raise Manual("当前赠礼对象与指定收礼人不符，未赠礼" if target else "访客已变化")
        for key, value in (
            ("收礼人", who), ("今日余量", today),
            ("个人限额", limit), ("默契", icon(view, "trust")),
        ):
            _remember_bag(known, key, value)
        if not (who and today and limit):
            return None
        result = _batch_plan(view, slot, rarity, count, allow_empty=True)
        if result is None:
            return None
        plan, point = result
        if known.setdefault("order", plan["order"]) != plan["order"]:
            raise Manual("可选礼物顺序发生变化，未选择")
        # Keep positions out of the spending terms, including on a fresh pair
        # after an unreadable frame. Both positions come from the latest frame.
        return {k: v for k, v in plan.items() if k not in {"origin", "point", "trust"}}, (
            view.gift_origin, *point
        )

    plan, (origin, x, y) = _stable_bag(runner, first, read_plan, attempts=10)
    plan["origin"] = origin
    plan["trust"] = known.get("默契", "")
    want = plan["want"]
    picked = {}
    total = 0
    gain = 0
    order = list(plan["order"])
    idx = 0
    info = None
    while total < want:
        if idx >= len(order):
            raise Manual("礼物库存不足或低于预留数量，未送出")
        card = order[idx]
        existing = picked.get(card)
        if existing and existing["count"] >= existing["have"]:
            idx += 1
            continue
        point = (x, y) if not picked else (origin + 79 * (card - 1), 583)
        expected = {c: value["count"] for c, value in picked.items()}
        expected[card] = existing["count"] + 1 if existing else 1
        runner.wait(0)
        runner.device.tap(*point)
        origin, info = _wait_batch_selection(
            runner, plan, expected, total + 1, gain
        )
        by_card = {p["card"]: p for p in info["picks"]}
        if any(by_card[c]["have"] != p["have"] for c, p in picked.items()):
            raise Manual("礼物库存读数已变化，未送出")
        if existing:
            if info["item"] != existing["item"]:
                raise Manual("聚焦礼物与已选礼物不一致，未送出")
            existing["count"] = expected[card]
        else:
            picked[card] = {
                "slot": point[0],
                "item": info["item"],
                "count": 1,
                "have": by_card[card]["have"],
            }
        total += 1
        gain = info["gain"]
    if info is None:
        raise Manual("未确认已选礼物，未送出")
    # The focused item is the last one tapped, even when a preferred card
    # on the right runs out and the next choice is to its left.
    return _batch_snapshot(info, list(picked.values()))


def _batch_snapshot(info, items):
    from .flow import Manual

    # Only the last selected card's name remains visible. Recheck every
    # card's position, count and stock before using the recorded names.
    visible = [(p["slot"], p["count"], p["have"]) for p in info["picks"]]
    expected = sorted((p["slot"], p["count"], p["have"]) for p in items)
    if (not items or len(visible) != len(expected) or info["item"] != items[-1]["item"]
            or any(a[1:] != b[1:] or not near(a[:1], b[:1], 4)
                   for a, b in zip(visible, expected, strict=True))):
        raise Manual("已选礼物与预览不符，请重新预览")
    return {
        "person": info["person"],
        "item": " + ".join(f"{p['item']} × {p['count']}" for p in items),
        "items": items,
        "have": items[0]["have"],
        "cost": info["total"],
        "slot": items[0]["slot"],
        "today": info["today"],
        "limit": info["limit"],
        "trust": info["trust"],
        "gain": f"+{info['gain']}",
    }, info["send"]


def _open_bag(runner, target):
    from .flow import Manual
    from .jobs import button, stable

    first = runner.observe()
    if first.scene in {"unknown", "world_loading", "black"}:
        from .flow import TASK_PAGES

        first = runner.until(
            {"home", *TASK_PAGES["gift"], "gift_locked"}, 15, "请打开角色或赠礼页"
        )
    first, target = gift_profile.open_profile_recipient(runner, first, target)
    first = gift_profile.choose(runner, first, target)
    if first.scene == "profile_gift" and not target:
        target = gift_profile.name(first)
        if not target:
            raise Manual("未识别当前角色姓名")
    name = target or None
    if first.scene == "profile_gift":

        def profile(f):
            # A single animated frame can drop the page labels even though the
            # same profile remains on screen. Wait for legible frames instead.
            if f.pc != first.pc or screens.overlay(f) or f.size != first.size:
                raise Manual("侧写界面发生变化，未打开赠礼")
            if f.scene != "profile_gift":
                if f.pc and f.scene not in {"unknown", "black"}:
                    raise Manual("已离开侧写，未打开赠礼")
                return None
            if f.pc:
                return gift_profile.pc_gift_entry(f, target)
            who = gift_profile.name(f)
            if who and who != target:
                raise Manual("侧写与指定收礼人不符，未打开赠礼")
            body = gift_profile.android_body(f)
            if body and body.text != target:
                raise Manual("侧写标题和角色名未同时确认，未打开赠礼")
            if not who or not body:
                return None
            # The portrait animation can obscure the label after the other
            # profile fields appear. An absent or ambiguous label isn't a tap.
            control = screens.at(f, "赠礼", 732, 96, 42, 16, .92)
            return (who, control.point) if control else None

        name, pt = stable(runner, profile, attempts=10, tolerance=8, blocked=_gift_blocked,
                          left_panel=True)
        tap_left(runner.device, pt)
        first = runner.until(
            {"gift_visit", "gift_talk", "gift_bag"}, 12, "请进入事务所的赠礼页"
        )
    if first.scene == "gift_visit":

        def visit(f):
            target = visitor_prompt(f)
            if (
                f.scene != "gift_visit"
                or not target
                or (name and name != target)
                or not visit_cancel(f)
                or sum(h.text == "确认" and h.score >= 0.6 for h in f.hits) != 1
            ):
                raise Manual("返回事务所的角色与预览不符")
            doorstep = any("事务所门口" in h.text for h in f.hits)
            point = (754, 426) if f.pc else (782, 442)
            return (target, doorstep), button(f, "确认", *point)

        (name, doorstep), pt = stable(runner, visit, blocked=visit_blocked)
        place = "事务所门口" if doorstep else "事务所"
        runner.log(f"赠礼 · 前往{place}，收礼人 {name}")
        runner.device.tap(*pt)

        def office_option(f):
            if (f.pc or f.scene != "home" or f.in_menu or screens.overlay(f)
                    or screens.free_claim_blocked(f)):
                raise Manual("访客附近的页面已变化，未点击对话")
            hits = [
                h
                for h in f.hits
                if not h.icon
                and h.score >= .78
                and re.fullmatch(r"[|｜丨│回囬]?对话", h.text)
                and abs(h.point[0] - 741) <= 42
                and abs(h.point[1] - 410) <= 16
            ]
            return ("对话", hits[0].point) if len(hits) == 1 else None

        def office_ready(f):
            # The home HUD can appear before the visitor's actions.
            if f.scene != "home":
                return True
            return bool(pc_gift.office_action(f) if f.pc else office_option(f))

        first = runner.until(
            {"gift_talk", "gift_bag", "home"},
            55,
            "未确认访客，请走到对应访客旁，打开「对话」",
            check=office_ready,
        )
        if first.scene == "home":
            if first.pc:
                pc_gift.open_dialogue(runner)
            else:
                _, pt = stable(runner, office_option, tolerance=8, blocked=_gift_blocked,
                               timeout_message="未连续识别访客的「对话」选项")
                runner.device.tap(*pt)
            first = runner.until({"gift_talk", "gift_bag"}, 18, "未确认访客赠礼菜单")
    if first.scene == "gift_talk":

        def option(f):
            controls = pc_gift.talk_options(f) if f.pc else talk_controls(f)
            who = person(f)
            if screens.overlay(f) or (name and who and who != name):
                raise Manual("访客身份未确认，停止赠礼")
            if f.scene != "gift_talk" or not who or not controls:
                return None  # The menu and visitor title fade in separately.
            return who, controls[0].point

        visitor, pt = stable(runner, option, tolerance=8, blocked=_gift_blocked)
        name = visitor
        runner.device.tap(*pt)
        first = runner.until({"gift_bag"}, 12, "未确认礼物库存")
    if first.scene in {"gift_bag", "gift_selected"} and _gift_blocked(first):
        raise Manual("赠礼页有其他弹窗或费用，未赠送")
    return first, name


def _bag_target(runner, first, name, slot, rarity):
    """The visitor panel can be legible before the card bases finish fading in."""
    from .flow import Manual
    from .jobs import ensure

    # Gaps discard coordinates, not the previously verified spending limits.
    known = {"收礼人": name} if name else {}
    wanted = f"第 {slot} 格" if slot else "紫色或金色" if rarity else "带爱心的紫色"
    reason = "礼物库存仍在变化，未选择"

    def remember(key, value):
        _remember_bag(known, key, value)

    def read(view):
        nonlocal reason
        ensure(view)
        observed = _check_gift_readings(view)
        if view.pc != first.pc or view.scene != "gift_bag" or screens.overlay(view):
            raise Manual("已离开礼物库存，未选择")
        who, today, limit = visitor(view), daily(view), icon(view, "gift_limit")
        remember("收礼人", observed)
        remember("今日余量", today)
        for h in view.hits:
            if h.icon == "gift_mark":
                raise Manual("礼物页已有已选礼物，请先清空选择")
            if h.icon == "gift_limit":
                remember("个人限额", h.text)
        if not (who and today and limit) or (view.pc and not pc_gift.recipient(view)):
            reason = "未连续确认收礼人、今日余量或个人限额，未选择"
            return None
        _, choices, today, limit = _bag_choices(view, slot, rarity, allow_empty=True)
        if not choices:
            reason = f"未确认可用的{wanted}礼物，未选择"
            return None
        point = choices[0]
        if not view.pc:
            remember("礼物位置", 1 + round((point[0] - view.gift_origin) / 79))
        for h in view.hits:
            if h.point == point and h.icon in ("gift_purple", "gift_gold", "gift_slot"):
                remember("礼物位置" if h.icon == "gift_slot" else "品质或偏好", (h.icon, h.text))
        reason = "礼物位置尚未稳定，未选择"
        terms = {"person": who, "today": today, "limit": limit}
        if quality := known.get("品质或偏好"):
            terms["quality"] = quality[0]
        return terms, point

    return _stable_bag(runner, first, read, left_panel=True, timeout_message=lambda: (
        reason if runner.last_state.mode == "ready" else "赠礼页面仍在切换，未选择"
    ))


def prepare(runner, target="", slot=0, *, select=True, rarity="", known=None):
    from .flow import Manual

    first, name = _open_bag(runner, target)
    if first.scene == "gift_bag":
        terms, pt = _bag_target(runner, first, name, slot, rarity)
        if name and name != terms["person"]:
            raise Manual("当前赠礼对象与指定收礼人不符，未赠礼" if target else "访客已变化")
        name = terms["person"]
        if select:
            runner.wait(0)
            tap_left(runner.device, pt)
            first = runner.until({"gift_selected"}, 8, "未确认礼物选择，只选取一次")
            if known is not None:
                known.update(terms, slot=pt[0])
    if known is not None and first.scene == "gift_selected":
        if name:
            known["person"] = name
        # The arrival frame may already show a different card or allowance.
        selected(first, slot, rarity, known=known)
    return name


def _single_selection(runner, slot, rarity, expected, preview, *, known=None):
    from .jobs import stable

    known = dict(preview or known or {})
    if expected:
        known["person"] = expected
    before, point = stable(
        runner, lambda view: selected(view, slot, rarity, known=known),
        blocked=_gift_blocked, timeout_message=lambda: (
            "未连续确认收礼人、礼物与剩余额度，未赠送" if runner.last_state.mode == "ready"
            else "赠礼页面仍在加载，未赠送"
        ),
    )
    if preview is not None and "gain" not in preview:  # Legacy Android previews.
        before.pop("gain")
    return before, point


def run(runner, book, task, mode, options, row):
    from .flow import Manual
    from .jobs import stable, validate

    target, reserve = config(options)
    slot = options.get("slot", 0)
    count = gift_count(options)
    rarity = gift_rarity(options)
    batch = (
        options.get("fillDaily") is True
        and reserve == 0
        and getattr(runner.device, "is_pc", False) is not True
    )
    if batch:
        if mode in ("run", "preview"):
            before, point = _select_batch(runner, target, slot, rarity, count)
        elif mode == "execute" and row and row["before"].get("items"):
            # Execution is read-only until the original preview is confirmed.
            def recheck(view):
                info = _selection_state(view)
                return _batch_snapshot(info, row["before"]["items"]) if info else None

            before, point = stable(runner, recheck, blocked=_gift_blocked)
        else:
            raise Manual("未找到批量赠礼记录，请重新预览")
        detail = f"{before['item']} · 本次 {before['cost']} 件"
    else:
        known = {}
        if mode in ("run", "preview"):
            expected = prepare(runner, target, slot, rarity=rarity, known=known)
        elif row and row["options"] == options:
            # The preview may have verified an identity title against a real name.
            # Recheck that recorded recipient along with the full unchanged preview.
            expected = row["before"]["person"]
        else:
            expected = target
        preview = row["before"] if mode == "execute" and row else None
        before, point = _single_selection(runner, slot, rarity, expected, preview, known=known)
        validate(before, {"reserve": reserve})
        detail = f"{before['item']} × 1 · 库存 {before['have']} → {before['have'] - 1}"
    if mode in ("run", "preview"):
        row = book.preview(
            "gift",
            task,
            before,
            f"{before['person']} · {detail} · 今日可送 {before['today']} 次",
            options,
            replay=task["tab"] == "gift",
        )
        if mode == "preview":
            return
    if (
        mode not in ("run", "execute")
        or not row
        or row["before"] != before
        or row["options"] != options
    ):
        raise Manual("礼物、角色或每日余量已变化，请重新预览")
    runner.wait(0)
    pending = book.boundary(row, runner, point, f"正在赠送 {before['cost']} 件礼物")
    runner.wait(2)
    verify(runner, book, pending)


def verify(runner, book, row):
    from .flow import Manual

    before = row["before"]
    pc = getattr(runner.device, "is_pc", False) is True
    sent = before.get("cost", 1)
    pages = {"gift_talk", "gift_bag"}
    hint = "未识别到赠礼结果，不会再次赠送"
    f = runner.until(pages | {"item_received"}, 30 if pc else 25, hint)
    if f.scene == "item_received":
        # A fading popup belongs to this gift. Only a new ledger action can
        # have a new receipt, even when the two awards look identical.
        runner.dismiss_award(f, "赠礼后获得物品", "gift", book=book, action_id=row["id"])
        f = runner.until(pages, 18, hint)
    previous = before["today"], before["limit"]
    expected = before["today"] - sent, before["limit"] - sent

    def settled(view):
        if view.dark or view.transition or view.scene == "unknown":
            return None
        if view.pc != f.pc or view.scene not in pages or screens.overlay(view):
            raise Manual(hint)
        name = _check_gift_readings(view) if view.scene == "gift_bag" else visitor(view)
        if name and name != before["person"]:
            raise Manual("角色已变化，未再次赠送")
        if view.scene != "gift_bag":
            return None
        # The two counters can update in either order. Only wait on old or missing values.
        remaining = daily(view), icon(view, "gift_limit")
        if any(value and int(value) not in (old, new)
               for value, old, new in zip(remaining, previous, expected)):
            raise Manual(hint)
        if (not name or not all(remaining) or tuple(map(int, remaining)) != expected
                or (view.pc and not pc_gift.recipient(view))):
            return None
        return view

    # Give a trust animation its normal arrival window. Once the counters
    # change, require the new pair again without ever resubmitting the gift.
    if not settled(f):
        f = runner.until(pages, 18 if pc else 15, hint, check=settled)
    pair = stable_pair(runner.wait, lambda i: settled(runner.observe() if i else f),
                       lambda a, b: True, interval=.3)
    if not pair:
        raise Manual(hint)
    f = pair[1]
    count = f"已送 {sent} 件 · " if sent > 1 else ""
    book.save(
        row,
        "verified",
        f"赠礼完成 · {count}剩余次数 {before['today']} → {daily(f)}",
        after={
            "today": int(daily(f)),
            "limit": int(icon(f, "gift_limit")),
            "trust": icon(f, "trust"),
        },
    )
    runner.claim_started = False


__all__ = [
    "DAILY_MAX",
    "PERSON_MAX",
    "NoGiftsLeft",
    "_batch_plan",
    "_selection_state",
    "add_fields",
    "candidate",
    "config",
    "daily",
    "detail",
    "gift_count",
    "gift_rarity",
    "icon",
    "person",
    "scene",
    "selected",
    "talk_controls",
    "visit_cancel",
    "visitor",
    "visitor_prompt",
]
