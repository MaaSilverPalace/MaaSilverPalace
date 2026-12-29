"""Plan a stage visit and coordinate navigation from the catalogue to its reward."""

from __future__ import annotations

import re

from . import combat_cards
from . import screens as s
from .combat import line, read
from .combat_cards import _scroll_direction, card
from .combat_nav_controls import (
    _gate_settling,
    _menu_close,
    open_gate,
    stable_tap,
    world_motion,
)
from .combat_reward_route import (
    REWARD_POLL,
    RewardTurn,
    _open_reward,
    _same_waypoint,
    _stop_follow,
    confirm_field_reward,
)
from .combat_reward_route import follow_to_reward as _follow_to_reward
from .combat_reward_view import (
    _background_changed,
    _minimap_shift,
    _pc_pin_on_bright_background,
    _pc_prize_core,
    _reward_minimap,
    _turn_background,
    field_reward_button,
    prize_edges,
    reward_field,
)
from .combat_stage import check_stage_labels, settle_difficulty
from .dungeons import GROUP_BY_NAME, GROUPS, energy_cost
from .flow import GUIDE_PAGES, Manual
from .pc_ultrawide import field_image
from .states import State, identify
from .ui_stability import near, stable_pair
from .vision import as_bgr

# Keep the entry points used by the battle pipeline and offline replays.
__all__ = [
    "REPEAT_GATE_SECONDS",
    "REWARD_POLL",
    "RewardSearch",
    "RewardTurn",
    "_background_changed",
    "_minimap_shift",
    "_reward_minimap",
    "_scroll_direction",
    "_turn_background",
    "approach",
    "card",
    "close_difficulty",
    "close_map",
    "confirm_field_reward",
    "field_reward_button",
    "follow",
    "follow_to_reward",
    "gate_step",
    "local_stage",
    "locate",
    "locate_training",
    "marker",
    "navigation_start",
    "open_gate",
    "open_local_gate",
    "open_refill_preview",
    "other_stage",
    "pc_reopen_in_place",
    "preview_refill_option",
    "prize_edges",
    "refill",
    "repeat_at_gate",
    "reward_field",
    "select_stage",
    "select_tier",
    "stable_tap",
    "training",
    "travel_to",
    "wait_for",
    "wait_refill_closed",
    "waypoint",
    "world_motion",
]

REPEAT_GATE_SECONDS = 5


def training(runner):
    page = runner.open_page("guide", "待办事项", GUIDE_PAGES)
    if page.scene != "training" and not page.single("training"):
        page = runner.until(
            GUIDE_PAGES,
            runner.timing.page_seconds,
            "等待历练入口超时",
            check=lambda v: v.scene == "training" or v.single("training"),
            transition="待办事项",
        )
    if page.scene != "training":
        runner.press(page, "training", "历练")
        page = runner.until(
            {"training"},
            runner.timing.page_seconds,
            "未进入历练目录",
            check=lambda v: bool(
                s.energy(v) and sum(bool(v.single(key)) for key in GROUPS) >= 4
            ),
            transition="历练目录",
        )
    return page


def wait_for(runner, keys, seconds=15, *, check=None, transient=()):
    end = runner.clock() + seconds
    stop = end + min(2 * seconds, 120)
    progress = 0
    while runner.clock() < end:
        runner.wait(0.35)
        view = read(runner)
        state = runner.last_state
        if state.key in keys and (not check or check(view)):
            return view
        if state.key == "world_loading" and state.progress and seconds >= 25:
            percent = float(state.progress.rstrip("%"))
            if progress < percent <= 100:
                progress = percent
                end = min(stop, runner.clock() + seconds)
        if state.mode == "manual" and state.key not in ("battle_stage", "battle_map", *transient):
            raise Manual(state.summary + "，已停止")
    raise Manual(f"未核实目标页面，已停止 · {runner.last_state.summary}")


def _find_card(runner, page, name):
    return combat_cards.find_card(runner, page, name, wait_for=wait_for)


def select_stage(runner, page, name):
    return combat_cards.select_stage(runner, page, name, wait_for=wait_for)


def _map_action(view, name):
    # map_target validates the price under the title. A second price over
    # the map may belong to a confirmation even when both amounts agree.
    prices = [h for h in view.hits if not h.icon and h.score >= .78
              and re.fullmatch(r"消耗精力[:：×xX]?\d+", h.text)]
    if len(prices) > 1 or s.unexpected_charge(view):
        raise Manual("副本地图出现额外消耗或确认提示，没有点击")
    if prices and int(re.search(r"\d+$", prices[0].text)[0]) != energy_cost(name):
        raise Manual("副本地图标价变化，没有点击")
    title_x, radius = (984, 44) if view.pc else (877, 45)
    if any(not h.icon and h.score >= .78 and h.text in GROUP_BY_NAME and h.text != name
           and abs(h.point[0] - title_x) <= radius and abs(h.point[1] - 42) <= 13
           for h in view.hits):
        raise Manual("副本地图目标变化，没有点击")
    return s.map_action(view, name)


def travel_to(runner, view, name):
    def settling(v):
        # Missing title, amount or reward heading invalidates this observation.
        # _map_action has already rejected conflicting readings.
        return v.scene in ("battle_map", "unknown") and not any(
            h.text in ("追踪", "取消追踪", "前往") for h in v.hits
        )

    action = _map_action(view, name)
    if not action and not (s.map_target(view, name) and settling(view)):
        raise Manual(f"地图未匹配「{name}」及标价，未移动")
    if action and action.text != "快速移动":
        raise Manual(f"「{name}」没有快速移动，请靠近目标沙漏或在该副本难度页重新运行")

    def same(v):
        hit = _map_action(v, name)
        return hit if hit and hit.text == "快速移动" and settling(v) else None

    stable_tap(runner, view, same, name + " · 快速移动", settling=settling)
    runner.report(State("battle_travel", "等待到达" + name, "wait"))
    wait_for(runner, {"home"}, 55)
    from .route import seek_gate

    return seek_gate(runner, name, after_travel=True)


def gate_step(runner, image, view):
    if (identify(view).key != "home" or s.overlay(view) or not view.single("menu")
            or s.unexpected_charge(view)):
        return None
    if open_gate(view):
        return "gate"
    for name, box1, box2 in (
        ("far", (522, 229, 590, 249), (523, 250, 589, 270)),
        ("near", (491, 193, 571, 216), (490, 217, 570, 240)),
    ):
        if (
            line(runner.vision, image, box1) == "实战锻炼"
            and line(runner.vision, image, box2) == "日常筹备"
        ):
            return name
    return None


def approach(runner):
    # Only the two calibrated camera positions immediately after fast travel.
    # Never replay a movement if the next landmark is missing.
    steps = {"far": (225, 460, 400), "near": (218, 460, 465)}
    allowed = set(steps)

    def observe(_):
        img = runner.device.screenshot()
        view = runner.vision.read(img)
        key = gate_step(runner, img, view)
        return (key, view) if key else None

    for _ in range(3):
        runner.wait(.38)
        pair = stable_pair(runner.wait, observe, lambda a, b: a[0] == b[0],
                           attempts=5, interval=.38)
        if not pair:
            raise Manual("未定位到实战锻炼沙漏，请手动靠近")
        key, view = pair[1]
        if key == "gate":
            stable_tap(runner, view, open_gate, "开启历练")
            return wait_for(runner, {"battle_stage"})
        if key not in allowed:
            break
        runner.report(State("battle_gate", "正在靠近实战锻炼沙漏", "wait"))
        runner.wait(0)
        world_motion(runner.device, 225, 570, *steps[key])
        allowed = {"near"} if key == "far" else set()
        runner.wait(0.7)
    raise Manual("沙漏位置未按预期变化，已停止移动")


def _after_exit(runner, view):
    if identify(view).key in ("unknown", "black", "world_loading", "battle_success"):
        # The previous round already submitted its one exit tap.
        return wait_for(
            runner, {"home", "menu", "battle_stage", *GUIDE_PAGES, "growth", *GROUPS}, 25,
            transient=("battle_success",),
        )
    return view


def pc_reopen_in_place(runner, view, target):
    """After a verified exit, try the same local gate without walking or turning."""
    if (getattr(runner.device, "is_pc", False) is not True or not view.pc
            or target != runner.battle_name or getattr(runner, "expected_name", target) != target
            or target not in GROUP_BY_NAME or energy_cost(target) != 30):
        raise Manual("原地续战目标不符，未按 F")
    if view.guard or s.overlay(view):
        raise Manual("返回原地时出现弹窗，未继续挑战")
    if identify(view).key != "home":
        return view

    def observe(index):
        nonlocal view
        if index:
            view = read(runner)
        if s.overlay(view) or s.unexpected_charge(view) or view.in_menu or view.size != s.BASE:
            raise Manual("原地入口页面已变化，未按 F")
        if view.dark or view.transition or view.scene == "unknown":
            return None
        if not view.pc or identify(view).key != "home":
            raise Manual("已离开原地入口，未按 F")
        if any(not h.icon and h.score >= .82 and h.text in GROUP_BY_NAME
               and h.text != target and 300 <= h.point[0] < 1040 and 55 <= h.point[1] < 395
               for h in view.hits):
            raise Manual("附近显示其他副本名称，未按 F")
        if not any(h.text == "解锁训练" for h in view.hits) and (gate := open_gate(view)):
            return gate.point

    pair = stable_pair(runner.wait, observe, lambda a, b: near(a, b, 8), interval=.22)
    if not pair:
        runner.log(f"原地未确认稳定的「开启历练」，从目录前往「{target}」")
        return _after_exit(runner, view)

    def ready(page):
        if (not page.pc or page.guard or s.overlay(page)
                or s.stage_name(page) not in ("", target)):
            raise Manual(f"原地入口与「{target}」不符，未进入历练")
        return bool(page.unlocked_tier and s.energy(page) and s.entrance(page, s.tier(page), target))

    runner.wait(0)
    runner.device.interact()
    runner.log(f"同关连刷 · 已按 F 原地开启历练，核对「{target}」难度页")
    return wait_for(runner, {"battle_stage"}, 22, check=ready)


def navigation_start(runner, target):
    """Only a verified same-stage return may bypass planned catalogue navigation."""
    returned = getattr(runner, "pc_returned_stage", "")
    if returned:
        runner.pc_returned_stage = ""
    view = read(runner)
    planned = getattr(runner, "expected_name", None) == target
    # A loading frame has no usable route. Wait before dispatching either
    # platform, preserving a pending same-stage return through the transition.
    pc = getattr(runner.device, "is_pc", False) is True
    if view.transition or (
        planned and pc and identify(view).key in ("unknown", "black", "world_loading")
    ):
        view = wait_for(runner, {"home", "menu", "battle_map", "battle_stage",
                                 *GUIDE_PAGES, "growth", *GROUPS}, 10)
    if returned and planned and returned == target and view.pc:
        view = pc_reopen_in_place(runner, view, target)
    if planned and not view.pc and runner.round_number > 1 and not runner.repeat_stage:
        view = _after_exit(runner, view)
    exited = other_stage(runner, view, target)
    if exited:
        return exited, False
    if planned and not runner.repeat_stage and view.scene == "home":
        runner.log(f"按计划从历练目录前往「{target}」")
    return view, not planned


def repeat_at_gate(runner, view):
    """Keep the local gate unless the PC post-battle check opened the catalogue."""
    if not getattr(runner, "repeat_stage", False):
        return False
    if (
        view.pc and getattr(runner.device, "is_pc", False) is True
        and runner.round_number > 1 and runner.task == "battle"
        and getattr(runner, "expected_name", None) == runner.battle_name
        and view.scene == "training" and not view.guard and not view.transition
        and not s.overlay(view) and s.energy(view)
    ):
        # The gate can be behind the camera after a win. Reuse the directory
        # we just read instead of leaving it to walk towards an invisible gate.
        # The normal route checks the named card, cost, travel action and tier.
        runner.log(f"同关连刷 · 从核账后的历练目录重新定位「{runner.battle_name}」")
        return False
    return True


def _reopen_in_place(runner, view):
    """Return from the Android result screen without moving the character."""
    # A late or flickering prompt shares one deadline, starting on the world HUD.
    def settling(page):
        return not page.pc and not page.transition and _gate_settling(page)

    if not settling(view):
        raise Manual("未确认原地历练入口，未移动")
    runner.log(f"同关连刷 · 原地等待「开启历练」最多 {REPEAT_GATE_SECONDS} 秒")
    opened = stable_tap(
        runner, view, open_gate, "开启历练", settling=settling,
        settle_until=runner.clock() + REPEAT_GATE_SECONDS,
    )
    if not opened:
        fresh = read(runner)
        if (fresh.scene == "home" and fresh.single("menu")
                and settling(fresh) and not s.overlay(fresh)):
            return fresh
        raise Manual("未确认原地历练入口，未移动")
    return wait_for(runner, {"battle_stage"}, 22)


def local_stage(runner, view, target, *, pc=None):
    """Reuse the last cleared gate or return to the catalogue for a verified plan."""
    from .route import seek_gate

    view = _after_exit(runner, view)
    use_pc = view.pc if pc is None else pc
    can_redirect = not use_pc and getattr(runner, "expected_name", None) == target
    if view.scene in GUIDE_PAGES:
        if can_redirect:
            return view
        runner.return_home(view)
        view = wait_for(runner, {"home", "menu"}, 8)
    if view.scene == "home" and view.in_menu and use_pc:
        def menu(index):
            page = read(runner) if index else view
            if not page.pc or page.size != s.BASE or s.overlay(page) or s.unexpected_charge(page):
                raise Manual("PC 菜单已变化，未按 Esc")
            if page.dark or page.transition or page.scene == "unknown":
                return None
            if not page.in_menu:
                raise Manual("PC 菜单已变化，未按 Esc")
            return identify(page).key

        if not stable_pair(runner.wait, menu, lambda a, b: a == b == "menu"):
            raise Manual("PC 菜单已变化，未按 Esc")
        runner.wait(0)
        runner.device.back()
        view = wait_for(runner, {"home"}, 10)
    elif view.scene == "home" and view.in_menu:
        if not _menu_close(view):
            view = wait_for(runner, {"menu"}, 6, check=_menu_close)
        stable_tap(runner, view, _menu_close, "关闭游戏菜单")
        view = wait_for(runner, {"home"}, 10)
    if view.scene == "home":
        view = seek_gate(runner, target) if use_pc else _reopen_in_place(runner, view)
    if can_redirect:
        if view.scene == "home":
            runner.log(f"未等到稳定的「开启历练」，从目录重新前往「{target}」")
            return view
        if exited := other_stage(runner, view, target, from_repeat=True):
            return exited
    if view.scene != "battle_stage" or s.stage_name(view) != target:
        raise Manual(f"未核实原地「{target}」入口，未重新传送")
    runner.log(f"同关连刷 · 沿用「{target}」入口")
    return view


def other_stage(runner, view, target, *, from_repeat=False):
    """A previous run may leave a difficulty page or a map open across queues."""
    if (view.transition or s.overlay(view)
            or getattr(runner, "expected_name", None) != target
            or (getattr(runner, "repeat_stage", False) and not from_repeat)
            or target not in GROUP_BY_NAME):
        return None
    if view.scene == "battle_stage" and (name := s.stage_name(view)) and name != target:
        level = s.tier(view)
        if not view.pc and not s.stage_price(view):
            # A title may precede the price. close_difficulty still requires
            # two complete, matching views of this exact stage and tier.
            runner.wait(.35)
        elif not s.entrance(view, level, name):
            if view.pc and level:
                return close_difficulty(runner, first=view)
            return None
        runner.log(f"从「{name}」难度页退出，按计划定位「{target}」")
        return close_difficulty(runner, name, level)
    if view.scene == "battle_map" and (name := s.map_name(view)) and name != target:
        runner.log(f"从「{name}」地图退出，按计划定位「{target}」")
        return close_map(runner, view)
    return None


def close_map(runner, view):
    """Return to the catalogue without selecting travel or tracking."""
    name = s.map_name(view)
    if not name or not s.map_target(view, name):
        raise Manual("未核实当前副本地图，未退出")
    kind = None

    def observe(index):
        nonlocal kind
        page = read(runner) if index else view
        if page.pc != view.pc or page.size != s.BASE or s.overlay(page):
            raise Manual("副本地图已变化，未退出")
        action = _map_action(page, name)
        if page.dark or page.transition or not page.hits:
            return None
        if page.scene not in ("battle_map", "unknown"):
            raise Manual("副本地图已变化，未退出")
        if action:
            if kind and kind != action.text:
                raise Manual("副本地图已变化，未退出")
            kind = action.text
            return action.point

    if not stable_pair(runner.wait, observe, lambda a, b: near(a, b, 6)):
        raise Manual("副本地图已变化，未退出")
    runner.wait(0)
    runner.device.back()
    runner.wait(.8)
    return wait_for(runner, {"home", "menu", "training", "growth", *GROUPS}, 15)


def open_local_gate(runner, view, target):
    """Tap the nearby gate prompt and leave another stage's difficulty page if shown."""
    stable_tap(runner, view, open_gate, "开启历练")
    view = wait_for(runner, {"battle_stage"})
    if s.stage_name(view) and s.stage_name(view) != target:
        runner.log(
            "附近入口为「"
            + s.stage_name(view)
            + "」，返回目录查找「"
            + target
            + "」"
        )
        view = close_difficulty(runner, s.stage_name(view), s.tier(view))
    return view


def locate_training(runner, target, settings=None):
    """Open the training catalogue, check the budget and select the target card."""
    page = training(runner)
    if settings and s.energy(page) and not s.overlay(page):
        from . import energy

        have = s.energy(page)
        remaining = getattr(runner, "battle_budget", energy.budget(settings))
        current = energy.balance(have)
        if not energy.choose(
            settings, current, remaining, energy_cost(target) == 60
        ) and not energy.may_restore(runner, settings, current, remaining):
            # Avoid travelling when we already know there's no playable round.
            def sample(index):
                fresh = read(runner) if index else page
                if (fresh.pc != page.pc or fresh.size != page.size or s.overlay(fresh)
                        or s.unexpected_charge(fresh)):
                    raise Manual("历练页面已变化，尚未前往历练")
                if fresh.transition or fresh.dark or not fresh.hits:
                    return None
                if fresh.scene != "training":
                    raise Manual("历练页面已变化，尚未前往历练")
                value = energy.checked_balance(fresh)
                if value is not None and value != current:
                    raise Manual("精力读数变化，尚未前往历练")
                return value

            if not stable_pair(runner.wait, sample, lambda a, b: a == b):
                raise Manual("精力读数变化，尚未前往历练")
            raise energy.Insufficient(
                f"精力 {have} · 预留 {settings.reserve} · 不足一局，未前往"
            )
    return select_stage(runner, page, target)


def select_tier(runner, view, target, tier):
    """Verify the target stage's tier and switch to it when permitted."""
    if type(tier) is not int or tier not in range(7):
        raise Manual("阶数无效，未进入历练")

    # The price can already be readable while the entry and locks are moving.
    if (not view.unlocked_tier and not s.overlay(view)
            and (view.dark or view.transition or not view.hits
                 or (view.scene == "battle_stage" and s.stage_name(view) == target))):
        view = settle_difficulty(runner, view, target)

    def level_of(page):
        if s.stage_name(page) != target:
            raise Manual(
                f"计划为「{target}」，当前副本「{s.stage_name(page) or '未识别'}」，未进入"
            )
        if page.scene != "battle_stage" or not page.unlocked_tier:
            raise Manual("难度页未稳定，未确认最高已解锁阶数")
        check_stage_labels(page, target, s.tier(page), energy_cost(target))
        if tier > page.unlocked_tier:
            raise Manual(f"{s.TIERS[tier]}尚未解锁，未进入其他难度")
        return tier or page.unlocked_tier

    level = level_of(view)
    name = s.TIERS[level]
    if s.tier(view) != name:
        original = s.tier(view)

        def choice(page):
            check_stage_labels(page, target, original, energy_cost(target))
            if page.unlocked_tier and page.unlocked_tier != view.unlocked_tier:
                raise Manual("最高已解锁阶数读数冲突，未选择难度")
            if (page.scene != "battle_stage" or not page.unlocked_tier
                    or not s.entrance(page, original, target)):
                return None
            return s.at(
                page, re.escape(target) + r"·?" + name, 107 if page.pc else 173,
                s.tier_row(target, level, pc=page.pc), 38, 14, .81,
            )

        stable_tap(runner, view, choice, name, settling=lambda page: (
            page.scene in ("battle_stage", "unknown") and s.stage_name(page) in ("", target)
        ))

        # The game may render the old difficulty for multiple frames after
        # accepting the change. Never re-tap or accept a different target.
        def switched(page):
            if s.stage_name(page) != target or s.overlay(page):
                raise Manual("切换阶数时副本或页面发生变化，未进本")
            return (
                s.tier(page) == name
                and page.unlocked_tier
                and s.entrance(page, name, target)
            )

        view = wait_for(runner, {"battle_stage"}, check=switched)
    if level_of(view) != level or not s.entrance(view, name, target):
        raise Manual(f"未确认{target}{name}，未进入历练")
    runner.battle_tier = name
    runner.log(f"{target} · 最高已解锁{s.TIERS[view.unlocked_tier]} · 选择{name}")
    return view, name


def locate(runner, tier=0, *, settings=None):
    if getattr(runner, "pipeline_navigation", None) is not None:
        from .pipeline.handlers_battle import _run_nav_locate

        return _run_nav_locate(*runner.pipeline_navigation, tier=tier, settings=settings)

    from .route import landmark, seek_gate

    target = runner.battle_name
    view, allow_nearby = navigation_start(runner, target)
    if repeat_at_gate(runner, view):
        view = local_stage(runner, view, target)
    elif (
        view.scene == "home"
        and allow_nearby
        and not open_gate(view)
        and view.single("menu")
        and not s.overlay(view)
        and landmark(view, target)
    ):
        runner.log("已在历练入口附近，靠近后打开难度页核对副本")
        view = seek_gate(runner, target)
    elif allow_nearby and view.scene == "home" and open_gate(view):
        view = open_local_gate(runner, view, target)
    if view.scene in GUIDE_PAGES or view.scene == "home":
        view = locate_training(runner, target, settings)
    if view.scene == "battle_map":
        view = travel_to(runner, view, target)
    view, name = select_tier(runner, view, target, tier)
    return f"已定位{target}{name} · {s.energy(view)} · 尚未进入"


def close_difficulty(runner, stage=None, tier=None, *, first=None):
    if first is not None:
        # A landing frame can identify the stage before the entrance fades in.
        # Keep that identity and validate even the partial frame below.
        stage, tier = s.stage_name(first), s.tier(first)
        if not stage or not tier:
            raise Manual("未核实当前副本难度页，请手动返回主界面")
        runner.log(f"正在核对「{stage}·{tier}」，确认后关闭难度页")
    else:
        first = read(runner)
    name = stage or runner.battle_name
    selected = tier or runner.battle_tier

    def exit_control(index):
        page = read(runner) if index else first
        if page.pc != first.pc or page.size != s.BASE or s.overlay(page):
            raise Manual("副本页面发生变化，未退出")
        if page.dark or page.transition:
            return None
        if page.scene not in ("battle_stage", "unknown"):
            raise Manual("副本页面发生变化，未退出")
        check_stage_labels(page, name, selected, energy_cost(name), "未退出")
        control = s.entrance(page, selected, name)
        if page.scene != "battle_stage" or not control:
            return None
        if page.pc:
            return control.point
        close = page.single("close")
        if close:
            if abs(close.point[0] - 1185) > 12 or abs(close.point[1] - 42) > 10:
                raise Manual("难度页关闭图标位置不符，未退出")
            return close.point

    # PC checks the entrance label as a page anchor, then exits with Esc.
    pair = stable_pair(runner.wait, exit_control, lambda a, b: near(a, b, 8 if first.pc else 6))
    if not pair:
        raise Manual("未能再次确认副本和难度，未退出")
    runner.wait(0)
    if first.pc:
        # Escape does not depend on the user's close-button template.
        runner.device.back()
        runner.wait(.8)
    else:
        runner.device.tap(*pair[1])
        runner.log("已点击关闭" + name + "难度页")
        runner.wait(1.45)
    return wait_for(runner, {"home", "menu", "training", "growth", *GROUPS}, 25)


def open_refill_preview(runner):
    from .energy import gained_one

    baseline = None

    def observe(_):
        nonlocal baseline
        page = read(runner)
        if (s.overlay(page) or s.unexpected_charge(page) or page.size != s.BASE
                or getattr(page, "pc", False) != (getattr(runner.device, "is_pc", False) is True)):
            raise Manual("请从历练目录预览补充方式")
        if page.dark or getattr(page, "transition", False) or page.scene == "unknown":
            return None
        if page.scene != "training":
            raise Manual("请从历练目录预览补充方式")
        have = s.energy(page)
        if not have:
            return None
        if baseline and have != baseline and not gained_one(baseline, have):
            raise Manual("精力读数变化，未打开补充预览")
        baseline = have
        point = s.refill_icon(page)
        return (point, have) if point else None

    pair = stable_pair(runner.wait, observe, lambda a, b: a[1] == b[1] and near(a[0], b[0], 5),
                       interval=.15)
    if not pair:
        raise Manual("未稳定确认精力加号，未打开补充预览")
    runner.wait(0)
    runner.device.tap(*pair[1][0])
    runner.wait(0.95)


def preview_refill_option(runner, option):
    """Inspect one offer, then switch to crystal preview or cancel. Never confirm."""
    from .energy import checked_balance, preview_valid

    patterns = {
        "stabilizer": "消耗1稳定剂补充60精力",
        "crystal": "消耗60反应釜晶体补充60精力",
    }
    error = "补充方式未核实，已停止，不会点击确认"
    if option not in patterns:
        raise Manual(error)
    expected = patterns[option]
    pc = getattr(runner.device, "is_pc", False) is True
    initial = previous = None

    def preview(_):
        nonlocal initial, previous
        view = read(runner)
        if view.pc != pc or view.size != s.BASE or view.guard or any(
            not h.icon and ("消耗" in h.text and h.text != expected
                            or re.search("购买|支付|兑换|充值|花费|付费", h.text))
            for h in view.hits
        ):
            raise Manual(error)
        if view.dark or view.transition or not view.hits:
            return None
        if view.scene != "energy_refill":
            raise Manual(error)
        have = checked_balance(view)
        if have is None:
            return None
        if initial is None:
            initial = have
        elif not previous <= have <= initial + 1:
            raise Manual("精力读数变化，已停止，不会点击确认")
        previous = have
        if preview_valid(view, expected):
            point = (s.refill_layout(view).preview if option == "stabilizer"
                     else s.refill_cancel(view).point)
            return point, s.refill_detail(view), have

    pair = stable_pair(runner.wait, preview,
                       lambda a, b: a[1:] == b[1:] and near(a[0], b[0], 5), interval=.15)
    if not pair:
        raise Manual(error)
    point, detail, _ = pair[1]
    runner.wait(0)
    runner.device.tap(*point)
    runner.wait(0.85)
    return detail


def wait_refill_closed(runner):
    page = wait_for(runner, {"training", "growth", *GROUPS}, 7, transient=("energy_refill",))
    if (page.scene != "training" or page.pc != (getattr(runner.device, "is_pc", False) is True)
            or s.overlay(page) or s.unexpected_charge(page)):
        raise Manual("未确认返回历练目录，未点补充")


def refill(runner):
    open_refill_preview(runner)
    info = [preview_refill_option(runner, option) for option in ("stabilizer", "crystal")]
    wait_refill_closed(runner)
    return "仅预览，已取消 · " + " / ".join(info)


def marker(vision, image):
    if (image.size != s.BASE or "battle_prize" not in vision.templates
            or not hasattr(image, "crop")):
        return None
    field = field_image(image)
    if center := _field_marker(vision, field):
        return center[0] - (field.width - s.BASE[0]) // 2, center[1]


def _field_marker(vision, image):
    from maa.pipeline import JRecognitionType, JTemplateMatch
    from PIL import ImageChops, ImageFilter

    params = JTemplateMatch(
        template=["battle_prize.png"],
        threshold=[0.46],
        roi=(95, 65, image.width - 190, 525),
        order_by="Score",
    )
    matches = vision.recognize(JRecognitionType.TemplateMatch, params, as_bgr(image))
    viable = [
        m for m in matches[:12] if m.score >= 0.80 or prize_edges(vision, image, *m.box)
        or (m.score >= 0.70 and _pc_prize_core(vision, image, *m.box))
    ]
    if not viable and getattr(vision, "pc", False) is True and (
        pins := _pc_pin_on_bright_background(vision, image, params)
    ):
        return pins[0] if len(pins) == 1 else None
    if not viable:
        # The reward's glow can hide the pin before it even reaches the
        # candidate list. Remove diffuse light only for locating candidates.
        # Always verify the outline against the original, unfiltered frame.
        gray = image.convert("L")
        detail = ImageChops.subtract(gray, gray.filter(ImageFilter.GaussianBlur(2)), offset=128)
        matches = vision.recognize(JRecognitionType.TemplateMatch, params, as_bgr(detail))
        viable = [m for m in matches[:12] if prize_edges(vision, image, *m.box)]
    if len(viable) == 1:
        x, y, w, h = viable[0].box
        return x + w // 2, y + h // 2


def waypoint(vision, img, view):
    if not reward_field(view):
        from . import pc_hud

        # When the outdoor strip is washed out, require a real marker
        # plus the return of Alt and disappearance of all combat indicators.
        if (not view.pc or identify(view).key != "unknown" or s.unexpected_charge(view)
                or any(h.text in ("开启历练", "领取奖励", "对话", "咖啡工坊", "F")
                       for h in view.hits)
                or not pc_hud.arena_ended(vision, img, view)):
            return None
    button = s.reward_button(view) if view.pc else s.world_reward_label(view)
    if button:
        return ("arrived", *button.point)
    center = marker(vision, img)
    if not center:
        return None
    x, y = center
    # Only the calibrated pin steers the character. Its text can disappear in
    # the glow or lose a digit. The bottom edge arrow means the pin is behind us.
    if 505 <= y <= 574 and abs(x - 640) <= 330:
        return ("behind", x, y)
    if y < 505:
        return ("pin", x, y)
    return None


class RewardSearch:
    """One camera sweep per round, shared by combat exit and approach."""

    def __init__(self):
        self.turns = 0
        self.verified_win = False
        self.reset_pair()

    def reset_pair(self):
        self.last = None
        self.misses = 0

    def observe(self, runner, image, view, deadline, *, allow_turn=True):
        goal = waypoint(runner.vision, image, view)
        if goal:
            self.misses = 0
            if _same_waypoint(self.last, goal):
                self.last = None
                return goal
            self.last = goal
            return None

        self.last = None
        if not allow_turn or view.pc or not reward_field(view):
            self.misses = 0
            return None

        # The controls return before the icon spawns. Allow three clear
        # reads initially and two after each turn. Never steer on a miss.
        self.misses += 1
        if self.misses < (2 if self.turns else 3):
            return None
        if self.turns >= 8:
            _stop_follow("原地转动视角搜索一轮，仍未找到历练奖励")
        runner.wait(0)
        if runner.clock() >= deadline:
            return None
        # Recorded Android camera response is about 0.44–0.49 degrees/px
        # at 1280x720. Keep each swipe in the clear camera-control area.
        self.turns += 1
        self.misses = 0
        runner.log(f"未见奖励标记 · 原地转动视角搜索 {self.turns}/8")
        world_motion(runner.device, 735, 309, 837, 309, 402)
        runner.wait(0.65)
        return None


def follow(runner):
    goal = follow_to_reward(runner)
    return _open_reward(runner, goal)


def follow_to_reward(runner):
    """Reuse the search started at combat exit, without opening the offer."""
    search = getattr(runner, "reward_search", None) or RewardSearch()
    return _follow_to_reward(runner, search)
