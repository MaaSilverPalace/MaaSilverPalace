"""Replay one whole daily against a deterministic device, with no account assets."""

import json
from datetime import datetime, timedelta

import pytest

from msa import combat, jobs, rewards, screens, warrant_claim
from msa.flow import Manual
from msa.ledger import Ledger
from tests.combat_replay import hit, offer, panel, travel_panel
from tests.msa_replay import Replay, configured, mail_menu
from tests.test_daily import BATTLE, TASKS, page

CITY = ("菜单", 1188, 47, "menu")
CLOSE = ("关闭", 1185, 42, "close")


def difficulty(energy):
    view = panel(
        ("燃烧实验", 163, 42),
        ("敌方情报", 896, 308),
        ("阅历32", 923, 375),
        ("燃烧实验·二阶", 928, 91),
        ("进入历练", 1038, 663),
        ("消耗：30", 1039, 617),
        (f"{energy}/240+", 1055, 40),
        CLOSE,
    )
    view.unlocked_tier = 2
    return view


def directory(energy=90):
    return panel(
        ("待办事项", 155, 31),
        ("历练", 144, 52),
        ("日常筹备", 137, 267, "daily"),
        ("行装整顿", 124, 290, "equipment"),
        ("燃烧实验", 505, 182),
        (f"{energy}/240+", 985, 40),
        CLOSE,
    )


class DailyGame(Replay):
    """Only change screens on the expected inputs. Fail on any other input."""

    templates = frozenset(("battle_exit", "battle_attack", "battle_prize"))

    def __init__(self, energy):
        self.energy = energy
        before = page()
        before.hits.append(hit(*CLOSE))
        super().__init__(before)
        # A planned first round must select its named card even if a gate
        # is visible nearby. Low energy stops the route at the directory.
        listing = directory(energy)
        listing.hits.extend([hit("30", 447, 296), hit("前往", 527, 296)])
        self.steps = [
            ((1185, 42), panel(CITY, ("开启历练", 756, 379))),
            ((1188, 47), mail_menu()),
            ((304, 314), listing),
        ]
        if energy >= 30:
            reward = offer()
            reward.hits[-1] = hit("120/240+", 1151, 39)
            after = page(False)
            after.hits.extend([hit(*CLOSE), hit("一键收取", 818, 664)])
            settled_after = page(False)
            settled_after.hits.append(hit(*CLOSE))
            self.steps.extend(
                [
                    ((527, 296), travel_panel()),
                    ((1002, 663), panel(CITY, ("开启历练", 756, 379))),
                    ((756, 379), difficulty(energy)),
                    ((1038, 663), panel(CITY, ("领取奖励", 757, 379))),
                    ((757, 379), reward),
                    (
                        (782, 544),
                        panel(
                            ("历练成功", 639, 190),
                            ("获得", 639, 226),
                            ("再来一次", 851, 663),
                            ("退出历练", 427, 663),
                        ),
                    ),
                    ((427, 663), directory()),
                ]
            )
        else:
            after = before
        self.steps.extend(
            [
                ((1185, 42), mail_menu(hit("侦探行令", 1060, 314))),
                ((1060, 314), after),
            ]
        )
        if energy >= 30:
            self.steps.append(((818, 664), settled_after))

    def tap(self, x, y):
        target, dest = self.steps.pop(0)
        assert target == (x, y)
        self.inputs.append(target)
        self.frames = [dest]

    def process(self):
        r = configured(self, {"warrant_tabs": ["day"], "claim_warrant": True})
        r.serial = "virtual"
        r.daily_stage = "燃烧实验"
        r.farm_targets = [r.daily_stage]
        return r.run(TASKS, battle=BATTLE, intent="daily_single")


@pytest.mark.parametrize("energy", [120, 29])
def test_automatic_daily_from_preflight_to_postcheck(monkeypatch, tmp_path, energy):
    # Substitute only OCR-dependent pixels. Keep navigation, ledger, single
    # payout, balance check and Chronicle claims on their real code paths.
    monkeypatch.setattr(combat, "scan", lambda *args, **kwargs: combat.Hud(7, total=7))
    monkeypatch.setattr(rewards, "selected", lambda _: "single")
    monkeypatch.setattr("msa.pipeline.runtime.USER", tmp_path)
    monkeypatch.setattr(warrant_claim, "USER", tmp_path)
    game = DailyGame(energy)
    outcome = game.process()
    logs = [e["message"] for k, e in game.events if k in ("log", "task")]
    assert not game.steps, logs
    assert "4/4" in logs[-1] if energy >= 30 else "1/4" in logs[-1]
    path = tmp_path / "actions.jsonl"
    if energy < 30:
        assert outcome == "manual" and not path.exists()
        assert any("不足一局" in msg for msg in logs)
        return
    assert outcome == "done"
    saved = path.read_bytes()
    actions = [json.loads(line) for line in saved.splitlines()]
    settled = [r for r in actions if r["state"] == "complete"]
    assert [r["kind"] for r in settled] == ["battle"]
    assert settled[0]["progress"] == "7/7" and settled[0]["settlement"] == "result" and settled[0]["receipt"]
    assert settled[0]["claim"] == "single" and settled[0]["before"]["cost"] == 30
    assert game.process() == "done" and path.read_bytes() == saved
    assert any(e.get("status") == "satisfied" for _, e in game.events)


def interrupted(tmp_path):
    book = Ledger("virtual", lambda *a, **k: None, tmp_path)
    task = screens.battle_task("二阶", "燃烧实验")
    draft = book.preview(
        "battle", task, {"have": "120/240", "cost": 30}, "", {"reward": "single"}
    )
    row = book.save(draft, "pending", "", progress="7/7", claim="single")
    request = {
        "serial": "virtual",
        "mode": "check",
        "mission": task,
        "token": row["id"],
    }
    return book, row, request


def test_balance_lag_can_be_rechecked_without_executing_anything(tmp_path):
    book, row, request = interrupted(tmp_path)
    verified = book.save(row, "verified", "", receipt=True)
    game = Replay(difficulty(120))
    r = configured(game)
    r.serial = "virtual"
    with pytest.raises(Manual, match="尚未显示"):
        jobs.run(r, request, tmp_path)
    assert verified == book.latest("battle") and not game.inputs
    game.frames = [directory()]
    assert jobs.run(r, request, tmp_path) == "done"
    latest = book.latest("battle")
    assert latest["matched"] and latest["id"] == row["id"] and not game.inputs
    with pytest.raises(Manual, match="没有需要复核"):
        jobs.run(r, request, tmp_path)
    assert not game.inputs


@pytest.mark.parametrize(
    "risk",
    [
        "ok",
        "stale",
        "newer",
        "other",
        "missing",
        "double",
        "lost",
        "late",
        "offer",
        "duplicate",
        "persisted",
        "mismatch",
        "moved",
        "wrong_device",
    ],
)
def test_interrupted_payout_review_never_claims_again(tmp_path, monkeypatch, risk):
    book, row, request = interrupted(tmp_path)
    receipt = panel(
        ("历练成功", 639, 190),
        ("获得", 639, 226),
        ("再来一次", 851, 663),
        ("退出历练", 427, 663),
        ("2300", 632, 467),
        ("150", 756, 466),
        ("消耗：30", 851, 620),
    )
    if risk in ("stale", "newer"):
        timestamp = datetime.now() + timedelta(seconds=-185 if risk == "stale" else 20)
        events = book.path.read_text("utf-8").splitlines()
        events[-1] = json.dumps({**row, "at": timestamp.isoformat()})
        book.path.write_text("\n".join(events) + "\n", encoding="utf-8")
    if risk == "other":
        request["token"] = "another"
    if risk == "missing":
        request.pop("token")
    if risk == "double":
        receipt.hits.append(hit("双倍", 483, 289))
    if risk == "lost":
        receipt.hits.pop()
    if risk == "duplicate":
        book.save(row, "verified", "", receipt=True)
    if risk in ("persisted", "mismatch", "moved"):
        drops = {
            "潜质突破材料 · 燃烧": 1 if risk == "mismatch" else 2,
            "盎司": 2300,
            "声望": 150,
        }
        book.save(row, "verified", "", receipt=True, loot=drops)
    if risk == "offer":
        receipt = offer()
    monkeypatch.setattr(combat, "line", lambda *_: "2")
    last = offer() if risk == "late" else receipt
    if risk == "moved":
        from dataclasses import replace

        hits = list(receipt.hits)
        hits[3] = hit("退出历练", 439, 663)
        last = replace(receipt, hits=hits)
    game = Replay(
        panel(),
        panel(),
        receipt,
        receipt,
        last,
        directory(),
    )
    r = configured(game)
    r.serial = "different" if risk == "wrong_device" else "virtual"
    if risk in ("ok", "persisted"):
        assert jobs.run(r, request, tmp_path) == "done"
        assert game.inputs == [(427, 663)]
        latest = book.latest("battle")
        assert latest["matched"] and latest["loot"]["盎司"] == 2300
        assert latest["id"] == row["id"] and latest["after"]["have"] == "90/240"
        history = [json.loads(s) for s in book.path.read_text("utf-8").splitlines()]
        assert [e["state"] for e in history] == [
            "preview",
            "pending",
            "verified",
            "complete",
        ]
    else:
        with pytest.raises(Manual):
            jobs.run(r, request, tmp_path)
        assert book.latest("battle")["state"] != "complete" and not game.inputs


@pytest.mark.parametrize(
    "case", ["home", "menu", "unknown", "old", "unconfirmed", "no_id", "blocked"]
)
def test_recheck_navigates_only_to_balance_for_a_recent_receipt(tmp_path, case):
    book, row, request = interrupted(tmp_path)
    if case != "unconfirmed":
        row = book.save(row, "verified", "", receipt=True)
    if case == "old":
        old = datetime.now() - timedelta(minutes=4)
        records = book.path.read_text("utf-8").splitlines()
        records[-1] = json.dumps({**row, "at": old.isoformat()})
        book.path.write_text("\n".join(records) + "\n", "utf-8")
    if case == "no_id":
        request.pop("token")
    city = panel(CITY)
    menu = mail_menu()
    game = Replay(*([] if case == "menu" else [city] * 4), menu, menu, directory())
    if case == "menu":
        game.frames = [menu] * 4 + [directory()]
    if case == "unknown":
        game.frames = [panel()]
    if case == "blocked":
        city.hits.append(hit("立即购买", 640, 400))
    runner = configured(game)
    runner.serial = "virtual"
    if case in ("home", "menu"):
        assert jobs.run(runner, request, tmp_path) == "done"
        assert game.inputs == ([(1188, 47)] if case == "home" else []) + [(304, 314)]
        assert book.latest("battle")["matched"]
        assert book.latest("battle")["id"] == row["id"]
    else:
        with pytest.raises(Manual):
            jobs.run(runner, request, tmp_path)
        assert not game.inputs and book.latest("battle")["state"] != "complete"
