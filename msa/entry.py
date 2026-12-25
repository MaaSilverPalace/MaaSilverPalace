"""Route from a verified game page. Never use blind back presses to discover a route."""

from . import screens, warrant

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


def mark_home_button(view, image):
    """Gold house silhouette on Android subpages, distinct from the close star."""
    from .vision import Hit

    if view.pc or view.size != screens.BASE or view.scene not in LAYERS | {"unknown"}:
        return
    if screens.overlay(view) or view.dark or view.transition:
        return
    close = view.single("close")
    headings = [h.text for h in view.hits if not h.icon and h.score >= .9
                and 75 <= h.point[0] <= 265 and 20 <= h.point[1] <= 60]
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


def unwind(runner, view, destination=()):
    from .flow import Manual

    if (view.pc and view.scene == "battle_map" and destination
            and view.scene not in destination):
        from .combat_nav import close_pc_map

        runner.log(f"日常任务从「{screens.map_name(view)}」地图开始，核对后返回")
        return close_pc_map(runner, view)
    seen = set()
    while view.scene in LAYERS and view.scene not in destination:
        scene = view.scene
        if scene in seen or len(seen) >= 6:
            raise Manual("页面返回路径重复，已停止，不会重复点击")
        seen.add(scene)
        point = exit_point(view)
        if not point:
            raise Manual("未找到可核实的返回入口，请关闭当前页面")
        # Animated subpages can drop one OCR label for a frame and flip the
        # detected scene between two layered pages. Retry before deciding the
        # exit control changed, while still requiring the same control point.
        for attempt in range(4):
            runner.wait(.3)
            fresh = runner.observe()
            if (
                fresh.scene in LAYERS
                and fresh.scene not in destination
                and fresh.pc == view.pc
                and exit_point(fresh) == point
                and fresh.single("inner_home") == view.single("inner_home")
            ):
                break
            # A dialog or blocking prompt is a real page change, not an OCR flicker.
            if fresh.guard or screens.overlay(fresh) or fresh.dark:
                break
        else:
            raise Manual("页面或返回按钮已变化，未点击")
        if fresh.guard or screens.overlay(fresh) or fresh.dark:
            raise Manual("页面或返回按钮已变化，未点击")
        runner.wait(0)
        if point == "esc":
            runner.device.back()
        else:
            runner.device.tap(*point)
        runner.log("已退出 · " + runner.last_state.label)
        runner.wait(.6)
        leaving = {scene, fresh.scene}
        view = runner.until(
            (RETURN_PAGES | set(destination)) - leaving, runner.timing.page_seconds,
            "未确认返回后的页面，不重复点击",
        )
    return view
