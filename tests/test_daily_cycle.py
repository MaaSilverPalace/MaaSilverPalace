"""Every action advances a simulated game. No device or private captures needed."""

import json

import pytest

from msa import combat, daily, free_rewards, rewards, warrant_claim
from msa.ledger import Ledger
from tests.test_chronicle import log_page
from tests.test_combat import board, earning, hit, panel
from tests.test_daily import BATTLE
from tests.test_daily_e2e import CLOSE, DailyGame
from tests.test_msa import activity, configured, mail_menu
from tests.test_msa import page as inbox

QUEUE = ["enter", "mail", "sign", "estate", "battle", "warrant"]


def card(title, x, y, ready):
    screen = activity(title, "已领取", "明日可领")
    screen.hits.extend([hit("待领取" if ready else "已领取", x, y), hit(*CLOSE)])
    return screen


def item(count):
    return panel(
        ("已获得", 640, 194),
        (str(count), 640, 463),
        ("点击空白区域关闭", 640, 664),
    )


def earned(count):
    # Already credited items move to the bottom. The next reward is at
    # the same pixel as the previous one, but belongs to another task.
    order = [*range(count, 4), *range(count)]
    screen = log_page(range(count), order)
    screen.hits[2] = hit(str(5 + (600 + count * 200) // 1000), 192, 125)
    for i, index in enumerate(order):
        if index == 2:
            screen.hits[12 + 3 * i] = hit("2000/2000", 581, 301 + i * 95)
        label = "已领取" if index < count else "领取"
        screen.hits[13 + 3 * i] = hit(label, 1054, 273 + i * 95)
    screen.hits.append(hit(*CLOSE))
    return screen


class Schedule(DailyGame):
    menu = mail_menu(
        hit("邮箱", 1019, 187, "mail"),
        hit("地产", 970, 414),
        hit("侦探行令", 1060, 314),
    )

    def __init__(self, *, collect, repeat):
        super().__init__(120)
        preflight = self.frames[0]
        preflight.hits[13] = hit("领取", 1054, 273)
        self.free_steps(repeat)
        if repeat:
            state = earned(4 if collect else 0)
            self.frames = [state]
            self.steps = [((1185, 42), self.menu), *self.free, ((1060, 314), state)]
        else:
            self.frames = [self.menu]
            self.steps = [
                *self.free,
                ((1060, 314), preflight),
                *self.steps[:-2],  # Reuse the stage and single-payout sequence.
                ((1060, 314), earned(0)),
            ]
            if collect:
                self.steps += [((1054, 273), earned(i)) for i in range(1, 5)]

    def free_steps(self, repeat):
        empty = inbox("邮件", "暂无可领取附件", "删除已读")
        take = inbox("邮件", "一键领取", "删除已读")
        first = card("十四日推演", 1065, 385, not repeat)
        second = card("开幕签到", 696, 629, not repeat)
        self.free = [((1019, 187), empty if repeat else take)]
        if not repeat:
            # The button dims before the result appears.
            self.free += [((610, 531), [empty, empty, item(10)]), ((640, 664), empty)]
        self.free += [("back", self.menu), ((125, 295), first)]
        if not repeat:
            self.free += [
                ((1065, 385), item(3)),
                ((640, 664), card("十四日推演", 1065, 385, False)),
            ]
        self.free.append(((134, 256), second))
        if not repeat:
            self.free += [
                ((696, 629), item(1)),
                ((640, 664), card("开幕签到", 696, 629, False)),
            ]
        self.free += [
            ((1185, 42), self.menu),
            ((970, 414), board(False) if repeat else earning()),
        ]
        if not repeat:
            self.free.append(((301, 119), board(False)))
        self.free.append(((1185, 42), self.menu))

    def tap(self, x, y):
        super().tap(x, y)
        if isinstance(self.frames[0], list):
            self.frames = self.frames[0]

    def back(self):
        action, target = self.steps.pop(0)
        assert action == "back"
        self.frames = [target]

    def execute(self, path, collect):
        runner = configured(
            self,
            {"claim_estate": True, "claim_warrant": collect, "warrant_tabs": ["day"]},
        )
        runner.serial = "virtual"
        runner.daily_stage = "燃烧实验"
        runner.farm_targets = [runner.daily_stage]
        publish = runner.emit

        def emit(kind, **data):
            if kind == "free_receipt":
                free_rewards.record(Ledger("virtual", publish, path), **data)
            else:
                publish(kind, **data)

        runner.emit = emit
        result = runner.run(QUEUE, battle=BATTLE, intent="daily_single")
        outcomes = [
            e for k, e in self.events if k == "task" and e["status"] != "running"
        ]
        assert result == "done" and not self.steps, outcomes
        assert [e["task"] for e in outcomes] == QUEUE
        return [e["status"] for e in outcomes]


@pytest.mark.parametrize("collect", [True, False])
def test_full_daily_then_restart_has_no_duplicate_claims(
    monkeypatch, tmp_path, collect
):
    monkeypatch.setattr(combat, "scan", lambda *a, **kw: combat.Hud(7, total=7))
    monkeypatch.setattr(rewards, "selected", lambda _: "single")
    monkeypatch.setattr("msa.pipeline.runtime.USER", tmp_path)
    monkeypatch.setattr(warrant_claim, "USER", tmp_path)
    initial = Schedule(collect=collect, repeat=False)
    assert initial.execute(tmp_path, collect) == [
        *["done"] * 5,
        "claimed" if collect else "available",
    ]
    path = tmp_path / "actions.jsonl"
    saved = path.read_bytes()
    rows = [json.loads(line) for line in saved.splitlines()]
    done = [row for row in rows if row["state"] == "complete"]
    assert [r["kind"] for r in done] == [
        "free",
        "free",
        "free",
        "estate",
        "battle",
        *(["warrant"] * 4 if collect else []),
    ]
    assert [r["drops"] for r in done[:3]] == [[10], [3], [1]]
    assert done[4]["settlement"] == "result" and done[4]["receipt"] and done[4]["claim"] == "single"
    assert done[4]["before"]["cost"] == 30
    if collect:
        assert [r["task"]["name"] for r in done[5:]] == list(daily.GOALS)
    repeat = Schedule(collect=collect, repeat=True)
    assert repeat.execute(tmp_path, collect) == [
        "done",
        "empty",
        "empty",
        "empty",
        "satisfied",
        "empty" if collect else "available",
    ]
    assert path.read_bytes() == saved


def test_reordered_free_tasks_resume_from_warrant_and_return_to_inbox(monkeypatch, tmp_path):
    monkeypatch.setattr("msa.pipeline.runtime.USER", tmp_path)
    game = Schedule(collect=False, repeat=True)
    game.frames = [game.menu]
    # Check warrant first, then sign-in, estate and mail on their actual pages.
    game.steps = [
        ((1060, 314), earned(4)), ((1185, 42), game.menu),
        *game.free[2:], game.free[0],
    ]
    runner = configured(game, {"claim_estate": False, "warrant_tabs": ["day"]})
    runner.serial = "virtual"
    queue = ["enter", "warrant", "sign", "estate", "mail"]
    assert runner.run(queue) == "done"
    assert not game.steps
    assert [e["task"] for k, e in game.events if k == "task" and e["status"] != "running"] == queue
