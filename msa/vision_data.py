"""Static recognition data (rules, icons and scene tables) shared by vision modules."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import mission, warrant
from .dungeons import GROUPS

ASSETS = Path(__file__).resolve().parents[1] / "assets"
USER = Path(os.getenv("MSA_DATA", str(ASSETS.parent / "user")))
RULES = json.loads((ASSETS / "rules.json").read_text(encoding="utf-8"))
RULES["match"].update({key: re.escape(g["label"]) for key, g in GROUPS.items()})
RULES["match"]["warrant"] = "侦探行令"
RULES["match"]["estate"] = "地产"
RULES["match"].update({"warrant_" + k: name for k, name in warrant.TABS.items()})
# Each template describes a particular role, not a persistent click coordinate.
ICONS = {
    "home_anchor": "主界面 · 固定标志",
    "close": "内页 · 关闭",
    "bag": "主界面 · 背包标志",
    "menu": "主界面 · 菜单入口",
    "mail": "菜单 · 邮箱入口",
    "events": "菜单 · 活动入口",
    "warrant_log": "侦探行令 · 纪事页签",
    "warrant_book": "侦探行令 · 行录页签",
    "warrant_close": "侦探行令 · 关闭",
    "mail_context": "邮箱页 · 固定标志",
    "sign": "签到页 · 活动标题",
    "sign_take": "签到页 · 今日可领按钮",
    "start": "标题页 · 进入游戏",
    "battle_exit": "场内 · 退出标志",
    "battle_attack": "场内 · 普攻图标",
    "battle_prize": "历练 · 奖励标记",
    "practice_title": "侦探教学 · 普攻标题",
}
EVENT_NAMES = {"fortnight": "十四日推演", "opening": "开幕签到"}


SCENES = {
    "sign_showcase": "十四日推演 · 馨西亚二世",
    "estate": "城市地产",
    "energy_refill": "精力补充",
    "battle_assist": "战斗 · 是否开启辅助化解",
    "battle_defeat": "历练 · 战斗失败",
    "world_loading": "加载游戏场景",
    "battle_map": "历练 · 地图",
    "battle_pin": "前往最近的思维图钉",
    "battle_stage": "历练 · 难度选择",
    "battle_goal": "战斗 · 击败所有敌人",
    **mission.LABELS,
    **{key: "侦探行令 · " + name for key, name in warrant.PAGES.items()},
    "practice": "侦探教学 · 普攻练习",
    "practice_hold": "角色教学 · 蓄力攻击",
    "practice_entry": "训练场 · 等待靠近沙漏",
    "practice_unlock": "训练场 · 等待解锁训练",
    "battle_hud": "场内 · 等待确认操作",
    "combat_article": "教程百科 · 战斗",
    "guide": "待办事项 · 城中漫游",
    "tutorial": "作战范式 · 教程关卡",
    "training": "待办事项 · 历练",
    "item_detail": "道具详情",
    "inventory": "背包",
    "title_loading": "标题页 · 等待开始提示",
    "manual": "等待手动处理",
    "black": "画面全黑",
    "portrait": "等待横屏",
    "reward": "奖励弹窗",
    "mailbox": "邮箱",
    "signin": "活动签到",
    "event_list": "活动列表",
    "home": "主界面或菜单",
    "monthly_card": "月卡每日奖励",
    "monthly_card_reward": "月卡奖励结果",
    "title": "游戏标题页",
    "unknown": "未识别页面",
}


SCENE_TEMPLATES: dict[str, frozenset[str]] = {
    "manual": frozenset(),
    "black": frozenset(),
    "world_loading": frozenset(),
    "portrait": frozenset(),
    "combat_article": frozenset(),
    "sign_showcase": frozenset(),
    "reward": frozenset(),
    "monthly_card": frozenset(),
    "monthly_card_reward": frozenset(),
    "item_received": frozenset(),
    "item_detail": frozenset(),
    "coffee_result": frozenset(),
    "coffee_clear": frozenset(),
    "coffee_item": frozenset(),
    "coffee_exit": frozenset(),
    "coffee_heat": frozenset(),
    "coffee_foam": frozenset(),
    "coffee_score": frozenset(),
    "coffee_failed": frozenset(),
    "coffee_beans": frozenset(),
    "coffee_mix": frozenset(),
    "coffee_map": frozenset({"close"}),
    "cards_map": frozenset({"close"}),
    "battle_defeat": frozenset(),
    "battle_assist": frozenset(),
    "battle_pin": frozenset(),
    "battle_map": frozenset(),
    "energy_refill": frozenset(),
    "battle_stage": frozenset({"close"}),
    "battle_goal": frozenset({"battle_exit", "battle_attack"}),
    "warrant_book": frozenset(
        {"close", "warrant_close", "warrant_log", "warrant_book"}
    ),
    "warrant_log": frozenset({"close", "warrant_close", "warrant_log", "warrant_book"}),
    "warrant_preview": frozenset(
        {"close", "warrant_close", "warrant_log", "warrant_book"}
    ),
    "gift_roles": frozenset(),
    "gift_identity": frozenset({"close"}),
    "profile_gift": frozenset({"close"}),
    "gift_grid": frozenset(),
    "gift_visit": frozenset(),
    "gift_talk": frozenset(),
    "gift_locked": frozenset({"close"}),
    "gift_bag": frozenset({"close"}),
    "gift_selected": frozenset({"close"}),
    "estate": frozenset({"close"}),
    "coffee_menu": frozenset({"close"}),
    "coffee_peak": frozenset({"close"}),
    "city_events": frozenset({"close"}),
    "city_tasks": frozenset({"close"}),
    "inventory": frozenset({"close"}),
    "training": frozenset({"close"}),
    "tutorial": frozenset({"close"}),
    "guide": frozenset({"close"}),
    "mailbox": frozenset({"close", "mail_context"}),
    "signin": frozenset({"close", "sign", "sign_take"}),
    "event_list": frozenset({"close", "sign", "sign_take"}),
    "title": frozenset({"start"}),
    "title_loading": frozenset({"start"}),
}
