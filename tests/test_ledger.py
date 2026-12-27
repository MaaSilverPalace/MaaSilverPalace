import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from msa.flow import Manual
from msa.ledger import Ledger


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    emitted = []
    book = Ledger("local", lambda event, item: emitted.append(item), tmp_path)
    reads = []
    original = Path.open

    def counted(path, mode="r", *args, **kwargs):
        if path == book.path and "r" in mode:
            reads.append(path)
        return original(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counted)
    return book, reads, emitted


def test_end_interrupted_scans_all_kinds_once(ledger):
    book, reads, emitted = ledger
    book.save({"kind": "battle", "id": "b"}, "verified", "", receipt=True, claim="single")
    book.save({"kind": "refill", "id": "r"}, "pending", "")
    book.save({"kind": "estate", "id": "e"}, "pending", "")
    book.save({"kind": "estate", "id": "e"}, "complete", "")
    other = Ledger("remote", book.emit, book.root)
    other.save({"kind": "refill", "id": "r2"}, "complete", "")
    emitted.clear()

    book.end_interrupted({"estate", "battle", "refill", "warrant", "level"})

    assert len(reads) == 1
    assert [(item["id"], item["state"]) for item in emitted] == [("b", "complete")]
    assert book.latest("refill")["state"] == "pending"
    assert book.latest("battle")["settlement"] == "result"
    assert book.latest("warrant") is None


def test_reconcile_keeps_each_legacy_preview_window_in_one_scan(ledger):
    book, reads, emitted = ledger
    now = datetime.now()
    old = now - timedelta(days=14)
    gift = {"tab": "day", "name": "赠礼", "progress": "0/1"}
    cafe = {"tab": "day", "name": "咖啡", "progress": "0/1"}

    def entry(kind, task, state, at):
        return {"serial": "local", "id": kind, "kind": kind, "task": task, "state": state, "at": at.isoformat()}

    rows = [
        entry("coffee", cafe, "preview", old),
        entry("gift", gift, "preview", now),
        entry("coffee", cafe, "pending", now),
        entry("gift", gift, "pending", now),
    ]
    book.path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    book.reconcile([dict(task, progress="1/1", status="已完成") for task in (gift, cafe)])

    assert len(reads) == 1
    assert [(item["kind"], item["state"]) for item in emitted] == [
        ("gift", "complete"), ("coffee", "expired")
    ]


@pytest.mark.parametrize("bad_tail", [b'{"serial":', b"\xff"])
def test_corrupt_tail_blocks_all_interrupted_updates(ledger, bad_tail):
    book, _, emitted = ledger
    book.save({"kind": "refill", "id": "r"}, "pending", "")
    emitted.clear()
    with book.path.open("ab") as stream:
        stream.write(bad_tail)
    with pytest.raises(Manual, match="操作记录读取失败"):
        book.end_interrupted({"battle", "refill"})
    assert not emitted
