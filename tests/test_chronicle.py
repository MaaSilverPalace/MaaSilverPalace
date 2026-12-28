"""The Warrant list can move as soon as the game credits one row."""

import json
from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from msa import jobs, warrant, warrant_claim
from msa.flow import Manual, TaskOptions
from msa.ledger import Ledger
from tests.msa_replay import Replay, configured, hit, warrant_frame


def log_page(claimed=(), order=None):
    page = warrant_frame()
    page.hits = page.hits[:11]
    items = [
        ("登录游戏1次", "1/1", "领取"),
        ("消耗任意精力", "1/1", "领取"),
        ("累计获得2000点盎司", "400/2000", "前往"),
        ("任意角色施放技能3次", "3/3", "已领取"),
    ]
    for i, n in enumerate(order or range(4)):
        title, progress, button = items[n]
        y = 253 + i * 95
        page.hits.extend(
            [
                hit(title, 581, y),
                hit(progress, 581, y + 48),
                hit("已领取" if n in claimed else button, 1054, y + 20),
            ]
        )
    page.hits[2] = hit("6" if len(claimed) == 2 else "5", 192, 125)
    page.hits[3] = hit(f"{(600 + 200 * len(claimed)) % 1000}/1000", 268, 134)
    page.hits[4] = hit(f"本周经验上限：{3600 + 200 * len(claimed)}/12000", 930, 134)
    return page


class MovingList(Replay):
    def __init__(self, ack=True):
        super().__init__(log_page())
        self.ack = ack
        self.claimed = []
        self.order = [0, 1, 2, 3]
        self.clicks = []

    def tap(self, x, y):
        assert x == 1054
        idx = self.order[(y - 273) // 95]
        assert idx in (0, 1) and idx not in self.claimed
        self.clicks.append((x, y))
        if self.ack:
            self.claimed.append(idx)
            self.order.remove(idx)
            self.order.append(idx)
            self.frames = [log_page(self.claimed, self.order)]


def runner(device, claim=True):
    r = configured(device, {"warrant_tabs": ["day"], "claim_warrant": claim})
    r.task = "warrant"
    r.serial = "test"
    return r


@pytest.mark.parametrize("keep_missing", [False, True])
def test_scroll_gap_retries_with_short_steps_without_guessing(
    monkeypatch, keep_missing
):
    base = warrant_frame("week")

    def items(names):
        rows = base.hits[:11]
        for i, name in enumerate(names):
            y = 253 + 95 * i
            rows.extend(
                [hit(name, 581, y), hit("1/5", 581, y + 48), hit("前往", 1054, y + 20)]
            )
        return replace(base, hits=rows)

    upper = items(["任务甲", "任务乙", "任务丙"])
    middle = items(["任务丙", "累计采集5个采集物", "任务戊"])
    lower = items(["任务戊", "任务己", "任务庚"])
    calls = []

    def walk(runner, frame, tab, *, compact=False):
        calls.append(compact)
        assert tab == "week"
        yield upper
        if compact and not keep_missing:
            yield middle
        yield lower

    monkeypatch.setattr(warrant, "walk_tab", walk)
    device = Replay(upper)
    r = runner(device)
    if keep_missing:
        with pytest.raises(Manual, match="缺项"):
            warrant.scan_tab(r, upper, "week")
    else:
        rows = warrant.scan_tab(r, upper, "week")
        assert len(rows) == 7
        assert rows[3].name == "累计采集5个采集物" and rows[3].progress == "1/5"
    assert calls == [False, True] and not device.inputs


def test_claimed_list_cannot_silently_drop_an_earlier_card(monkeypatch):
    frame = warrant_frame("week")
    calls = []

    def walk(runner, view, tab, *, compact=False):
        calls.append(compact)
        yield frame

    monkeypatch.setattr(warrant, "walk_tab", walk)
    with pytest.raises(Manual, match="缺项"):
        warrant.scan_tab(
            runner(Replay(frame)), frame, "week", expected={"原先可见任务"}
        )
    assert calls == [False, True]


def test_claim_eligibility_and_reorder(tmp_path):
    device = MovingList()
    r = runner(device)
    rows = warrant.missions(device.frames[0])
    rows, info, count = warrant_claim.collect(
        r, rows, warrant.metadata(device.frames[0]), root=tmp_path
    )
    assert count == 2
    assert device.clicks == [(1054, 273), (1054, 273)]
    assert (info["level"], info["xp"], info["weekly"]) == (
        "6",
        "0/1000",
        "4000/12000",
    )
    assert sum(m.status == "已领取" for m in rows) == 3
    ledger = [
        json.loads(line)
        for line in (tmp_path / "actions.jsonl").read_text("utf8").splitlines()
    ]
    assert [e["state"] for e in ledger] == ["preview", "pending", "complete"] * 2
    assert ledger[-1]["after"]["level"] == "6" and ledger[-1]["before"]["level"] == "5"


@pytest.mark.parametrize("label", ["当日纪事", "当目纪事", ""])
@pytest.mark.parametrize("detail", ["3/3", "2/3", "33", ""])
def test_small_screen_tab_and_last_meter_require_corroboration(label, detail):
    view = log_page()
    view.active_warrant = ""
    idx = next(i for i, h in enumerate(view.hits) if h.text == "当日纪事")
    view.hits[idx] = hit("当目纪事", 286, 289)
    view.hits[21] = hit("313", 570, 585, 0.61)
    img = Image.new("RGB", view.size, "black")
    ImageDraw.Draw(img).rectangle((365, 292, 409, 307), fill="white")
    crops = {
        (244, 277, 86, 28): label,
        (558, 580, 46, 12): "3/3",
        (552, 580, 58, 13): detail,
    }
    warrant.enrich(view, img, lambda box: crops.get(box, ""))
    assert bool(view.active_warrant) == (label == "当日纪事")
    if view.active_warrant:
        assert warrant.missions(view)[-1].progress == ("3/3" if detail == "3/3" else "")
    else:
        assert not warrant.missions(view)


@pytest.mark.parametrize("tab", ["day", "week", "season"])
def test_new_run_checks_current_rows_without_reading_old_chronicle(tmp_path, tab):
    device = MovingList()
    r = runner(device)
    book = Ledger("test", r.emit, tmp_path)
    old = book.save({
        "kind": "warrant", "id": "old", "before": {"tab": tab, "window": "old"},
    }, "pending", "领取纪事")
    rows, _, count = warrant_claim.collect(
        r, warrant.missions(device.frames[0]), warrant.metadata(device.frames[0]), root=tmp_path
    )
    assert count == 2 and len(device.clicks) == 2
    assert book.latest("warrant")["state"] == "complete"
    assert json.loads(book.path.read_text(encoding="utf8").splitlines()[0]) == old
    assert not any(row.status == "可领取" for row in rows)


def test_current_empty_page_does_not_reconcile_a_late_receipt(tmp_path):
    device = MovingList(False)
    r = runner(device)
    with pytest.raises(Manual, match="不重复"):
        warrant_claim.collect(
            r, warrant.missions(device.frames[0]), warrant.metadata(device.frames[0]), root=tmp_path
        )
    book = Ledger("test", None, tmp_path)
    assert book.latest("warrant")["state"] == "pending"
    device.frames = [log_page([0, 1])]
    assert warrant.run_warrant(runner(device, False), tmp_path)[0] == "done"
    assert book.latest("warrant")["state"] == "pending"
    warrant_claim.collect(
        runner(device), warrant.missions(device.frames[0]), warrant.metadata(device.frames[0]), root=tmp_path
    )
    assert book.latest("warrant")["state"] == "pending"
    assert len(device.clicks) == 1


def test_check_only_and_non_boolean_options(tmp_path):
    device = MovingList()
    assert warrant.run_warrant(runner(device, False), tmp_path)[0] == "done"
    assert not (tmp_path / "actions.jsonl").exists() and not device.clicks
    assert not TaskOptions.parse({}).claim_warrant
    for opts in (
        {"claim_warrant": 1},
        {"claim_warrant": True},
        {"claim_warrant": True, "warrant_tabs": []},
    ):
        with pytest.raises((ValueError, TypeError)):
            TaskOptions.parse(opts)


def test_no_credit_prevents_retry_and_allows_read_only_review(tmp_path):
    device = MovingList(False)
    r = runner(device)
    with pytest.raises(Manual, match="不重复"):
        warrant_claim.collect(
            r, warrant.missions(device.frames[0]), warrant.metadata(device.frames[0]), root=tmp_path
        )
    assert len(device.clicks) == 1 and r.claim_started
    book = Ledger("test", r.emit, tmp_path)
    pending = book.latest("warrant")
    assert pending["state"] == "pending"
    with pytest.raises(Manual):
        warrant_claim.collect(
            r, warrant.missions(device.frames[0]), warrant.metadata(device.frames[0]), root=tmp_path
        )
    assert len(device.clicks) == 1
    device.frames = [log_page([0], [1, 2, 3, 0])]
    request = {"mode": "check", "serial": "test", "mission": pending["task"]}
    assert jobs.run(r, request, tmp_path) == "done"
    assert len(device.clicks) == 1 and book.latest("warrant")["state"] == "complete"
    with pytest.raises(Manual):
        jobs.run(r, request, tmp_path)
    with pytest.raises(Manual):
        jobs.run(r, {**request, "mode": "execute"}, tmp_path)


@pytest.mark.parametrize(
    "condition",
    [
        "empty",
        "unknown",
        "unmet",
        "unsafe",
        "weak",
        "duplicate",
        "tab",
        "other",
        "stale",
        "shift",
        "low_level",
        "dark",
        "partial",
        "bought",
        "wobble",
    ],
)
def test_row_must_be_unique_complete_and_stable(condition, tmp_path):
    first = log_page()
    row = warrant.missions(first)[0]
    new = log_page()
    if condition == "empty":
        new.hits.pop(12)
    elif condition == "unknown":
        new.hits[11] = hit("累计领取1次", 581, 253)
    elif condition == "unmet":
        new.hits[12] = hit("0/1", 581, 301)
    elif condition == "unsafe":
        new.hits.append(hit("确认", 640, 420))
    elif condition == "weak":
        new.hits[13] = hit("领取", 1054, 273, 0.85)
    elif condition == "duplicate":
        new.hits.append(hit("已领取", 1055, 273))
    elif condition == "tab":
        new.active_warrant = "week"
    elif condition == "other":
        new.hits[13] = hit("前往", 1054, 273)
    elif condition == "stale":
        new.hits[13] = hit("已领取", 1054, 273)
    elif condition == "shift":
        new.hits[13] = hit("领取", 1054, 315)
    elif condition == "low_level":
        new.hits[2] = hit("4", 192, 125)
    elif condition == "dark":
        new.dark = True
    elif condition == "partial":
        new.hits[13] = hit("可领", 1054, 273)
    elif condition == "bought":
        new.hits[13] = hit("购买", 1054, 273)
    else:
        new.hits[13] = hit("领取", 1068, 273)
    device = Replay(*([first, new] * 3 if condition == "wobble" else [first, new]))
    r = runner(device)
    with pytest.raises(Manual):
        warrant_claim.collect(r, [row], warrant.metadata(first), root=tmp_path)
    assert not device.inputs and not (tmp_path / "actions.jsonl").exists()


def test_authorized_row_tolerates_gap_and_uses_latest_hit():
    first, gap, shifted = log_page(), log_page(), log_page()
    gap.hits.pop(13)
    shifted.hits[13] = hit("领取", 1061, 275)
    device = Replay(first, gap, first, shifted)
    row = warrant.missions(first)[0]
    point = warrant_claim._confirm(runner(device), row, warrant.metadata(first))
    assert point == (1061, 275) and not device.inputs


def test_only_matching_known_task_and_selected_scope(tmp_path):
    view = log_page()
    row = warrant.missions(view)[0]
    assert warrant_claim.known(row)
    assert not warrant_claim.known(replace(row, name="累计登录游戏1天"))
    assert not warrant_claim.known(replace(row, progress="11/11"))
    assert not warrant_claim.known(replace(row, progress="1/2"))
    r = runner(Replay(view))
    r.options = replace(r.options, warrant_tabs=("week",))
    with pytest.raises(Manual):
        warrant_claim.collect(r, [row], warrant.metadata(view), root=tmp_path)


def test_claimed_row_without_confirmed_progress_never_clicked(tmp_path):
    view = log_page()
    view.hits.pop(12)
    r = runner(Replay(view))
    with pytest.raises(Manual):
        warrant.run_warrant(r, tmp_path)
    assert not (tmp_path / "actions.jsonl").exists()


@pytest.mark.parametrize("lag", [1, 2, 4])
def test_claim_waits_for_new_row_and_level_in_same_snapshot(tmp_path, lag):
    class Delayed(MovingList):
        def tap(self, x, y):
            original = self.frames[-1]
            super().tap(x, y)
            settled = self.frames[-1]
            # The list, level and experience need not repaint together.
            updating = replace(settled, hits=[*settled.hits, original.hits[2]])
            self.frames = [original] * lag + [updating, settled]

    device = Delayed()
    r = runner(device)
    _, _, count = warrant_claim.collect(
        r, warrant.missions(device.frames[0]), warrant.metadata(device.frames[0]), root=tmp_path
    )
    assert count == 2 and device.claimed == [0, 1]
    assert device.clicks == [(1054, 273)] * 2
    assert Ledger("test", None, tmp_path).latest("warrant")["after"] == {
        "level": "6",
        "xp": "0/1000",
        "weekly": "4000/12000",
    }


def test_persistent_conflict_does_not_guess_level_or_send_next_claim(tmp_path):
    class Conflict(MovingList):
        def tap(self, x, y):
            super().tap(x, y)
            self.frames[0].hits.append(hit("9", 191, 126))

    device = Conflict()
    r = runner(device)
    with pytest.raises(Manual, match="经验"):
        warrant_claim.collect(
            r, warrant.missions(device.frames[0]), warrant.metadata(device.frames[0]), root=tmp_path
        )
    assert device.clicks == [(1054, 273)]
    assert Ledger("test", None, tmp_path).latest("warrant")["state"] == "pending"
