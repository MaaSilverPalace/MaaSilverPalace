"""Route from a verified game page. Never use blind back presses to discover a route."""

from . import screens, warrant
from .ui_stability import near, stable_pair

LAYERS = {
    "gift_roles", "gift_identity", "gift_grid", "profile_gift", "gift_locked",
    "gift_bag", "gift_talk", "gift_visit", "gift_selected",
    "city_events", "city_tasks", "coffee_map", "cards_map", "inventory", "inner_page",
}
PC_BACK = {"city_events", "city_tasks", "coffee_map", "cards_map", "profile_gift",
           "gift_locked", "gift_identity", "gift_roles", "gift_grid"}
RETURN_PAGES = LAYERS | {
    "home", "estate", "mailbox", "signin", "event_list", "training", "guide",
    "tutorial", "coffee_menu", "coffee_peak", *warrant.PAGES,
}


def entrances(task, levels, before_warrant, *, pc=False):
    from .flow import TASK_PAGES

    pages = RETURN_PAGES | TASK_PAGES.get(task, set())
    if task:
        pages.add("battle_stage")
        if pc:
            pages.add("battle_map")
    if task in ("mail", "sign"):
        pages.add("item_received")
    if levels and (task == "warrant" or before_warrant):
        pages.update(("reward", "item_detail", "item_received"))
    return pages


def _headings(view):
    return [h.text for h in view.hits if not h.icon and h.score >= .9
            and 75 <= h.point[0] <= 265 and 20 <= h.point[1] <= 60]


def mark_home_button(view, image):
    """Gold house silhouette on Android subpages, distinct from the close star."""
    from .vision import Hit

    if view.pc or view.size != screens.BASE or view.scene not in LAYERS | {"unknown"}:
        return
    if screens.overlay(view) or view.dark or view.transition:
        return
    close = view.single("close")
    headings = _headings(view)
    if not headings or not close or not warrant.inside(close, (1185, 42), 10, 8):
        return
    import numpy as np

    r, g, b = np.asarray(image.crop((1103, 21, 1143, 61)).convert("RGB")).transpose(2, 0, 1)
    mask = (r > 155) & (g > 132) & (b > 80)
    grid = mask.reshape(8, 5, 8, 5).mean((1, 3))
    shape = np.array([int(i) for i in (
        "00000000" "00022000" "00188100" "00422400"
        "03500430" "06522560" "06522550" "00000000"
    )]).reshape(8, 8) / 9
    if np.abs(grid - shape).mean() < .055 and np.abs(grid - shape).max() < .34:
        view.hits.append(Hit(headings[0], (1103, 21, 40, 40), 1, "inner_home"))


def exit_point(view):
    if view.guard or view.transition or view.scene not in LAYERS:
        return None
    if view.scene == "gift_visit":
        from .gifting import visit_cancel

        cancel = visit_cancel(view)
        return cancel.point if cancel else None
    if screens.overlay(view):
        return None
    if view.pc and view.scene in PC_BACK:
        # These page names already require independent, platform-specific anchors.
        return "esc"
    if view.pc and view.scene in {"gift_bag", "gift_selected", "gift_talk"}:
        from . import pc_gift

        if view.scene == "gift_talk":
            options = pc_gift.talk_options(view)
            return options[-1].point if options else None
        if view.scene == "gift_bag" and not any(h.icon == "gift_mark" for h in view.hits):
            return "esc"
        return None
    if view.scene == "gift_roles":
        return (666, 160) if view.single("profile_selected") else None
    if view.scene == "gift_grid":
        back = view.single("profile_back")
        return back.point if back and warrant.inside(back, (1186, 41), 5, 5) else None
    if view.scene == "gift_talk":
        from .gifting import talk_controls

        controls = talk_controls(view)
        return controls[1].point if controls else None
    if button := view.single("inner_home"):
        return button.point
    close = view.single("close")
    if view.scene != "inner_page" and close and warrant.inside(close, (1185, 42), 12, 10):
        return close.point


def _confirmed_exit(runner, view):
    from .flow import Manual

    scene = view.scene
    headings = set(_headings(view)) if view.single("inner_home") else set()

    def current_exit(index):
        fresh = runner.observe() if index else view
        if (fresh.pc != view.pc or fresh.size != view.size or fresh.guard
                or (scene != "gift_visit" and (
                    screens.overlay(fresh) or screens.free_claim_blocked(fresh)
                ))):
            raise Manual("页面或返回按钮已变化，未点击")
        if fresh.dark or fresh.transition:
            return None
        current = fresh.scene
        if current == "unknown":
            return None
        if current == "inner_page" and headings:
            # The home icon and page heading outlast the detail labels.
            # Wait for the original page to recover before trusting its exit.
            labels = _headings(fresh)
            if labels and headings.isdisjoint(labels):
                raise Manual("页面或返回按钮已变化，未点击")
            if scene != current:
                return None
        if current != scene:
            raise Manual("页面或返回按钮已变化，未点击")
        point = exit_point(fresh)
        if point:
            return bool(fresh.single("inner_home")), point

    def same_exit(a, b):
        if a[0] != b[0] or (a[1] == "esc") != (b[1] == "esc"):
            return False
        return a[1] == "esc" or near(a[1], b[1], 6)

    pair = stable_pair(runner.wait, current_exit, same_exit, interval=.3)
    if not pair:
        raise Manual("页面或返回按钮已变化，未点击")
    return pair[1][1]


def unwind(runner, view, destination=()):
    from .flow import Manual

    if (view.pc and view.scene == "battle_map" and destination
            and view.scene not in destination):
        from .combat_nav import close_map

        runner.log(f"日常任务从「{screens.map_name(view)}」地图开始，核对后返回")
        return close_map(runner, view)
    seen = set()
    while view.scene in LAYERS and view.scene not in destination:
        scene = view.scene
        if scene in seen or len(seen) >= 6:
            raise Manual("页面返回路径重复，已停止，不会重复点击")
        seen.add(scene)
        point = _confirmed_exit(runner, view)
        runner.wait(0)
        if point == "esc":
            runner.device.back()
        else:
            runner.device.tap(*point)
        runner.log("已退出 · " + runner.last_state.label)
        runner.wait(.6)
        view = runner.until(
            (RETURN_PAGES | set(destination)) - {scene}, runner.timing.page_seconds,
            "未确认返回后的页面，不重复点击",
        )
    return view
