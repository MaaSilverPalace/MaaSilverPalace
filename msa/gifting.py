"""Gift by visible position or preferred purple item. Never buy or switch recipients."""

import re

from . import gift_profile, pc_gift, screens
from .warrant import inside, unique

DAILY_MAX = 12
PERSON_MAX = 3


class NoGiftsLeft(Exception):
    """The game reports no remaining gifts for today or this recipient."""


def config(options):
    if not isinstance(options, dict) or options.keys() - {"recipient", "reserve", "slot", "fillDaily"}:
        raise ValueError("请检查赠礼对象和预留数量")
    reserve = options.get("reserve", 0)
    who = options.get("recipient", "")
    if type(reserve) is not int or not 0 <= reserve <= 9999:
        raise ValueError("保留数量无效")
    if not isinstance(who, str) or (who and who not in gift_profile.PORTRAITS):
        raise ValueError("不支持该赠礼对象")
    slot = options.get("slot", 0)
    if type(slot) is not int or not 0 <= slot <= 14 or type(options.get("fillDaily", False)) is not bool:
        raise ValueError("请核对礼物位置和每日赠送设置")
    return who, reserve


def scene(view):
    if view.pc:
        if (screens.at(view, "提示", 640, 276, 20, 10, .93)
                and screens.at(view, "确认", 754, 426, 18, 10, .95)
                and visit_cancel(view) and visitor_prompt(view)):
            return "gift_visit"
        return pc_gift.scene(view)

    def has(label, x, y, dx=55):
        return any(
            t.text.endswith(label) and inside(t, (x, y), dx, 16) for t in view.hits
        )

    if has("赠送礼物", 163, 44) and has("默契等级", 1135, 126):
        if has("清空选择", 887, 664) and has("赠送", 1107, 663):
            return "gift_selected"
        if has("请选择要赠送的礼物", 1120, 670):
            return "gift_bag"
    if (
        has("赠送礼物", 888, 383)
        and has("更换访客", 891, 445)
        and has("离开", 865, 507)
    ):
        return "gift_talk"
    if has("确认", 782, 442) and has("取消", 496, 443) and visitor_prompt(view):
        return "gift_visit"
    return ""


def visit_cancel(view):
    point = (525, 426) if view.pc else (496, 443)
    return screens.at(view, "取消", *point, 22, 12, .93)


def visitor_prompt(view):
    if (
        view.size != screens.BASE
        or view.dark
        or any(
            not h.icon
            and h.score >= 0.6
            and re.search("购买|消耗|解锁|揭示|支付|充值|兑换|不足|补充", h.text)
            for h in view.hits
        )
    ):
        return ""
    # The doorstep prompt repeats the name. Both occurrences must be identical.
    matches = []
    for t in view.hits:
        if t.icon or t.score < 0.94 or not inside(t, (635, 350), 65, 16):
            continue
        match = re.fullmatch(
            r"是否返回事务所[，,]向([\u4e00-\u9fff·]{1,10})赠送礼物[?？]", t.text
        ) or re.fullmatch(
            r"([\u4e00-\u9fff·]{1,10})暂未被邀请来访[，,]是否前往事务所门口向\1赠送礼物[?？]",
            t.text,
        )
        if match:
            matches.append(match[1])
    return matches[0] if len(matches) == 1 else ""


def add_fields(view, screen, read):
    from .vision import Hit

    if view.pc:
        return pc_gift.add_fields(view, screen, read)

    def pixel(x, y):
        return screen.getpixel((x, y))[:3]

    def badge(x):
        return (
            all(
                min(pixel(x + dx, y)) > 235
                for dx, y in ((59, 554), (59, 569), (48, 562), (70, 562))
            )
            and max(pixel(x + 59, 562)) < 100
        )

    def heart(x):
        return all(
            r > 220 and 70 < g < 155 and 70 < b < 155
            for r, g, b in (
                pixel(x + dx, y) for dx, y in ((14, 565), (22, 568), (21, 575))
            )
        )

    def basic(x):
        return all(
            b > 200 and b - r > 36 and b - g > 65
            for r, g, b in (pixel(x + dx, y) for dx, y in ((25, 613), (39, 614)))
        )

    selected = []
    for slot in range(14):
        x = 90 + 79 * slot
        if badge(x):
            selected.append(x)
            view.hits.append(Hit("已选", (x, 550, 67, 67), 1, "gift_mark"))
        if heart(x) and basic(x):
            view.hits.append(Hit("偏好礼物", (x, 550, 67, 67), 1, "gift_choice"))
    for name, rect, pattern in [
        ("gift_limit", (1094, 454, 26, 40), r"[0-9]"),
        ("trust", (1110, 218, 51, 28), r"\d{1,4}/\d{1,4}"),
        ("gain", (1068, 219, 43, 28), r"\+\d{1,4}"),
    ]:
        text = read(rect)
        # With a wider trust counter (e.g. 300/500), the gain shifts left
        # and the original crop can read "2003" across the two fields.
        if name == "gain" and len(selected) == 1 and not re.fullmatch(pattern, text):
            rect = (1060, 219, 44, 28)
            text = read(rect)
            if text != read((1059, 220, 45, 26)):
                continue
        if re.fullmatch(pattern, text):
            view.hits.append(Hit(text, rect, 1, name))
    if len(selected) == 1:
        rect = (selected[0] + 28, 590, 41, 25)
        text = read(rect)
        if re.fullmatch(r"1/[1-9]\d{0,2}", text):
            view.hits.append(Hit(text, rect, 1, "gift_amount"))


def icon(view, key):
    return unique(h.text for h in view.hits if h.icon == key)


def person(view):
    if view.pc:
        return pc_gift.person(view)
    return screens.value(view, r"[\u4e00-\u9fff·]{1,10}", 974, 180, 85, 16, 0.92)


def daily(view):
    from .jobs import field

    if view.pc:
        return pc_gift.daily(view)
    return field(view, (1138, 510, 60, 16), r"今日可赠送[:：](\d{1,2})")


def detail(view):
    return " · ".join(
        s
        for s in (
            person(view),
            "今日可赠送 " + daily(view) if daily(view) else "",
            "默契 " + icon(view, "trust") if icon(view, "trust") else "",
        )
        if s
    )


def _slot_point(view, slot):
    if view.pc:
        return pc_gift.slot_point(view, slot)
    return (123 + 79 * (slot - 1), 583)


def candidate(view, slot=0):
    from .flow import Manual
    from .jobs import ensure

    ensure(view)
    if (
        screens.overlay(view)
        or view.scene != "gift_bag"
        or not person(view)
        or (view.pc and not pc_gift.recipient(view))
        or not daily(view)
        or not icon(view, "gift_limit")
        or int(daily(view)) > DAILY_MAX
        or int(icon(view, "gift_limit")) > PERSON_MAX
    ):
        raise Manual("未确认角色、可赠送次数或个人限额")
    if not int(daily(view)) or not int(icon(view, "gift_limit")):
        raise NoGiftsLeft(f"{person(view)} · 今日赠礼次数已用完")
    if slot and not any(h.icon == "gift_mark" for h in view.hits):
        point = _slot_point(view, slot)
        if not point:
            raise Manual(f"没有确认第 {slot} 格礼物的位置，未选择")
        return person(view), point
    choices = [h.point for h in view.hits if h.icon == "gift_choice"]
    if not choices or any(h.icon == "gift_mark" for h in view.hits):
        raise Manual("未确认带爱心的紫色礼物，未选择")
    return person(view), choices[0]


def selected(view, slot=0):
    from .flow import Manual
    from .jobs import button, ensure, field

    ensure(view)
    who = person(view)
    if (
        screens.overlay(view)
        or view.scene != "gift_selected"
        or not who
        or not (pc_gift.recipient(view) if view.pc else
                screens.at(view, re.escape(who) + "今日可接受", 1118, 440, 66, 19, 0.90))
    ):
        raise Manual("请核对角色与赠送界面")
    marks = [h.point for h in view.hits if h.icon == "gift_mark"]
    item = pc_gift.item_name(view) if view.pc else field(
        view, (254, 398, 90, 15), r"([\u4e00-\u9fff·]{2,14})")
    # The same name can alternate between these two glyphs as the visitor moves.
    if item == "自律机械貓咪玩偶":
        item = "自律机械猫咪玩偶"
    amount = icon(view, "gift_amount")
    trust = icon(view, "trust")
    if (
        len(marks) != 1
        or (slot and marks[0] != _slot_point(view, slot))
        or (not slot and marks[0] not in [h.point for h in view.hits if h.icon == "gift_choice"])
        or not re.fullmatch(r"1/[1-9]\d{0,2}", amount or "")
        or not item
        or not trust
        or (not slot and icon(view, "gain") != "+200")
        or (slot and not re.fullmatch(r"\+[1-9]\d{0,3}", icon(view, "gain") or ""))
        or not any("可作为礼物赠送" in h.text for h in view.hits)
    ):
        if slot:
            raise Manual(f"未确认第 {slot} 格的礼物、数量和默契加成，未送出")
        raise Manual("需选中 1 件角色偏好的紫色礼物，请核对礼物名称、图标及数量")
    today, limit = int(daily(view) or 0), int(icon(view, "gift_limit") or 0)
    if not 0 < limit <= PERSON_MAX or not 0 < today <= DAILY_MAX:
        raise Manual("未确认剩余赠送次数")
    return {
        "person": who,
        "item": item,
        "have": int(amount.split("/")[1]),
        "cost": 1,
        "slot": marks[0][0],
        "today": today,
        "limit": limit,
        "trust": trust,
    }, (pc_gift.send_button(view).point if view.pc else button(view, "赠送", 1107, 663))


def prepare(runner, target="", slot=0):
    from .flow import Manual
    from .jobs import button, stable

    first = runner.observe()
    if first.scene in {"unknown", "world_loading", "black"}:
        from .flow import TASK_PAGES

        first = runner.until(
            {"home", *TASK_PAGES["gift"], "gift_locked"}, 15, "请打开角色或赠礼页"
        )
    first = gift_profile.open_profile(runner, first, target)
    first = gift_profile.choose(runner, first, target)
    if first.scene == "profile_gift" and not target:
        target = gift_profile.name(first)
        if not target:
            raise Manual("未识别当前角色姓名")
    name = target or None
    if first.scene == "profile_gift":

        def profile(f):
            who = gift_profile.name(f)
            if who and who != target:
                raise Manual("侧写与指定收礼人不符，未打开赠礼")
            if not f.pc and f.scene == "profile_gift" and not screens.overlay(f):
                body = gift_profile.android_body(f)
                if body and body.text != target:
                    raise Manual("侧写标题和角色名未同时确认，未打开赠礼")
                if not who or not body:
                    return None  # Wait for two fresh, legible frames after the animation.
            elif not who or not gift_profile.matching_body(f, target):
                raise Manual("侧写标题和角色名未同时确认，未打开赠礼")
            if f.pc:
                button(f, "赠礼", 557, 162, 18, 12)
                return who, (547, 191)
            return who, button(f, "赠礼", 732, 96)

        name, pt = stable(runner, profile)
        runner.device.tap(*pt)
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

        (name, doorstep), pt = stable(runner, visit)
        place = "事务所门口" if doorstep else "事务所"
        runner.log(f"赠礼 · 前往{place}，收礼人 {name}")
        runner.device.tap(*pt)

        def office_ready(f):
            # The home HUD can appear before the visitor's actions.
            if f.pc and f.scene == "home":
                return bool(pc_gift.office_action(f))
            return f.scene != "home" or (
                not f.in_menu
                and not screens.overlay(f)
                and screens.at(f, "互动", 741, 347, 60, 22, 0.92)
                and screens.at(f, "对话", 741, 410, 42, 16, 0.92)
            )

        first = runner.until(
            {"gift_talk", "gift_bag", "home"},
            55,
            "未确认访客，请走到对应访客旁，打开「对话」",
            check=office_ready,
        )
        if first.scene == "home":

            def dialogue(f):
                if f.pc or f.scene != "home" or not office_ready(f):
                    raise Manual("请走到对应访客旁，打开「对话」")
                return "对话", button(f, "对话", 741, 410)

            if first.pc:
                pc_gift.open_dialogue(runner)
            else:
                _, pt = stable(runner, dialogue)
                runner.device.tap(*pt)
            first = runner.until({"gift_talk", "gift_bag"}, 18, "未确认访客赠礼菜单")
    if first.scene == "gift_talk":

        def option(f):
            if (
                f.scene != "gift_talk"
                or screens.overlay(f)
                or not person(f)
                or (name and name != person(f))
            ):
                raise Manual("访客身份未确认，停止赠礼")
            return person(f), (pc_gift.talk_options(f)[0].point if f.pc
                               else button(f, "赠送礼物", 886, 383))

        visitor, pt = stable(runner, option)
        name = visitor
        runner.device.tap(*pt)
        first = runner.until({"gift_bag"}, 12, "未确认礼物库存")
    if first.scene == "gift_bag":
        who, pt = stable(runner, lambda view: candidate(view, slot))
        if name and name != who:
            raise Manual("访客已变化")
        name = who
        runner.device.tap(*pt)
        runner.until({"gift_selected"}, 8, "未确认礼物选择，只选取一次")
    return name


def run(runner, book, task, mode, options, row):
    from .flow import Manual
    from .jobs import stable, validate

    target, reserve = config(options)
    slot = options.get("slot", 0)
    expected = prepare(runner, target, slot) if mode in ("run", "preview") else target
    before, point = stable(runner, lambda view: selected(view, slot))
    if expected and before["person"] != expected:
        raise Manual("赠礼对象已变化")
    validate(before, {"reserve": reserve})
    if mode in ("run", "preview"):
        row = book.preview(
            "gift",
            task,
            before,
            f"{before['person']} · {before['item']} × 1 · 库存 {before['have']} → {before['have'] - 1} · 今日可送 {before['today']} 次",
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
    pending = book.boundary(row, runner, point, "正在赠送 1 件礼物")
    runner.wait(2)
    verify(runner, book, pending)


def verify(runner, book, row):
    from .flow import Manual

    before = row["before"]
    pc = getattr(runner.device, "is_pc", False) is True
    pages = {"gift_talk", "gift_bag"}
    hint = "未识别到赠礼结果，不会再次赠送"
    f = runner.until(pages | {"item_received"} if pc else pages, 30 if pc else 15, hint)
    if f.scene == "item_received":
        # A trust level-up can cover the inventory after the voice line.
        # The free popup proves no debit. Still require both updated quotas.
        if not f.pc or row["state"] != "pending" or row["kind"] != "gift":
            raise Manual(hint)
        runner.dismiss_award(f, "赠礼后获得物品", "gift", book=book)
        f = runner.until(pages, 18, hint)
    if person(f) != before["person"]:
        raise Manual("角色已变化，未再次赠送")

    def changed(f):
        return (
            f.scene == "gift_bag"
            and not screens.overlay(f)
            and person(f) == before["person"]
            and (not f.pc or pc_gift.recipient(f))
            and daily(f)
            and int(daily(f)) == before["today"] - 1
            and icon(f, "gift_limit")
            and int(icon(f, "gift_limit")) == before["limit"] - 1
        )

    if changed(f):
        runner.wait(0.35)
        next_page = runner.observe()
        if runner.last_state.mode != "ready" or not changed(next_page):
            raise Manual("赠礼余量还未稳定，不会再次赠送")
        book.save(
            row,
            "verified",
            f"赠礼完成 · 剩余次数 {before['today']} → {daily(f)}",
            after={
                "today": int(daily(f)),
                "limit": int(icon(f, "gift_limit")),
                "trust": icon(f, "trust")
                if icon(f, "trust") == icon(next_page, "trust")
                else "",
            },
        )
        return
    raise Manual("未识别到赠礼结果，不会再次赠送")
