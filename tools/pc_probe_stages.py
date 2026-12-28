"""PC catalogue acceptance. Only open a stage card and close its verified panel."""

from msa import combat_nav, screens
from msa.dungeons import GROUP_BY_NAME, GROUPS, energy_cost
from msa.flow import Manual


def check_stages(runner, stages, group):
    if group:
        stages = tuple(GROUP_BY_NAME) if group == "all" else tuple(GROUPS[group]["stages"])
    if (not runner.device.is_pc or not stages or any(s not in GROUP_BY_NAME for s in stages)
            or len(set(stages)) != len(stages)):
        raise ValueError("请指定不重复的 PC 历练目标")

    runner.task = "battle"
    for number, name in enumerate(stages, 1):
        runner.round_number = number
        runner.log(f"目录核验 {number}/{len(stages)} · {name}")
        page = combat_nav.training(runner)
        if not page.pc or page.scene != "training" or screens.overlay(page):
            raise Manual("未核实 PC 历练目录，未选择")
        opened = combat_nav.select_stage(runner, page, name)
        if not opened.pc or screens.overlay(opened):
            raise Manual("副本页面异常，停止核验")
        if opened.scene == "battle_map" and screens.map_target(opened, name):
            action = screens.map_action(opened, name)
            destination = "地图" + (f" · {action.text}" if action else "")
            combat_nav.close_map(runner, opened)
        elif (opened.scene == "battle_stage" and screens.stage_name(opened) == name
              and (tier := screens.tier(opened))):
            destination = f"难度 · {tier}"
            combat_nav.close_difficulty(runner, name, tier)
        else:
            raise Manual(f"未确认「{name}」对应地图或难度，未继续操作")
        runner.log(f"已核验 · {name} · 标价 {energy_cost(name)} · {destination} · 已返回")
    runner.log(f"已核验 {len(stages)} 个历练入口，未传送、未挑战")
