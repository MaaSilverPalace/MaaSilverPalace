from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from msa import coffee, gifting, jobs, orders
from msa.adb import DeviceError
from msa.flow import Manual
from msa.ledger import Ledger, exclusive
from msa.viewport import BASE, ScreenDevice, Viewport, upscaled_from
from msa.vision import Hit, View

TASK = {"tab": "week", "name": "累计合成5次道具", "progress": "0/5"}


def test_once_including_lost_adb_reply(tmp_path):
    book = Ledger("local", lambda *a, **kw: None, tmp_path)
    with exclusive(tmp_path):
        with pytest.raises(Manual), exclusive(tmp_path):
            pytest.fail("double lock")
        plan = book.preview("craft", TASK, {"have": 6}, "preview", {})
        assert book.authorize("craft", TASK, plan["id"]) == plan
        with pytest.raises(Manual):
            book.authorize("craft", {**TASK, "progress": "1/5"}, plan["id"])

        def tap(*args):
            assert book.latest("craft")["state"] == "pending"
            raise OSError("device disconnected")

        runner = SimpleNamespace(device=SimpleNamespace(tap=tap))
        with pytest.raises(OSError):
            book.boundary(plan, runner, (873, 663), "sent")
    with exclusive(tmp_path):
        recovered = Ledger("local", lambda *a, **kw: None, tmp_path)
        with pytest.raises(Manual):
            recovered.authorize("craft", TASK, plan["id"])
        with pytest.raises(Manual):
            recovered.preview("craft", TASK, {}, "new", {})
        assert Ledger("remote", print, tmp_path).latest("craft") is None
        for changed in (
            {"tab": "day", "progress": "1/5"},
            {"progress": "1/6"},
            {"progress": "0/5"},
        ):
            recovered.reconcile([{**TASK, **changed, "status": "进行中"}])
            assert recovered.latest("craft")["state"] == "pending"
        recovered.reconcile([{**TASK, "progress": "1/5", "status": "进行中"}])
        assert recovered.latest("craft")["state"] == "complete"
        assert "after" not in recovered.latest("craft")


def test_stale_or_corrupt_ledger(tmp_path):
    book = Ledger("local", lambda *a, **kw: None, tmp_path)
    row = book.preview("craft", TASK, {}, "preview", {})
    book.path.write_text(
        book.path.read_text(encoding="utf8").replace(
            row["at"], (datetime.now() - timedelta(minutes=4)).isoformat()
        ),
        encoding="utf8",
    )
    with pytest.raises(Manual, match="过期"):
        book.authorize("craft", TASK, row["id"])
    book.path.write_text('{"serial":', encoding="utf8")
    with pytest.raises(Manual):
        book.latest("craft")


def h(text, x, y, icon=""):
    return Hit(text, (x - 10, y - 8, 20, 16), 1, icon)


def recipe(stock=6, owned=0, label="英雄的心得"):
    return View(
        BASE,
        [
            h("材料合成", 164, 43),
            h("所需材料", 885, 399),
            h("合成", 887, 663),
            h(label, 885, 115),
            h("合成数量：1", 885, 549),
            h(f"拥有数量：{owned}", 885, 147),
            h(f"{stock}/3", 909, 501, "stock"),
            h(str(stock // 3), 1099, 581, "maximum"),
            h("882170", 1029, 40),
        ],
    )


def test_recipe_guard_and_inventory(tmp_path):
    before, point = jobs.craft_info(recipe())
    assert point == (887, 663) and jobs.validate(before, {"reserve": 3}) == 3
    with pytest.raises(Manual):
        jobs.validate(before, {"reserve": 4})
    with pytest.raises(ValueError):
        jobs.validate(before, {"reserve": False})
    f = recipe()
    f.hits.append(h("购买", 421, 513))
    with pytest.raises(Manual):
        jobs.craft_info(f)
    book = Ledger("local", lambda *a, **kw: None, tmp_path)
    row = book.preview("craft", TASK, before, "preview", {})
    sent = []
    runner = SimpleNamespace(
        wait=lambda _: None,
        last_state=SimpleNamespace(mode="ready"),
        observe=lambda: recipe(label="其他配方"),
        device=SimpleNamespace(tap=lambda *xy: sent.append(xy)),
    )
    with pytest.raises(Manual):
        jobs.craft(runner, book, TASK, "execute", {}, row)
    assert not sent
    runner.observe = lambda: recipe(3, 1) if sent else recipe()
    runner.until = lambda *a: runner.observe()
    jobs.craft(runner, book, TASK, "execute", {}, row)
    assert sent == [(887, 663)]
    assert book.latest("craft")["after"]["owned"] == 1
    assert book.latest("craft")["after"]["have"] == 3


def test_gift_strict_one_role_and_quantity():
    view = View(
        BASE,
        [
            h("赠送礼物", 163, 44),
            h("默契等级", 1135, 126),
            h("清空选择", 887, 664),
            h("赠送", 1107, 663),
            h("馨西亚二世", 974, 180),
            h("馨西亚二世今日可接受", 1118, 440),
            h("今日可赠送：11", 1138, 510),
            h("大耳兔奶糖", 254, 398),
            h("可作为礼物赠送", 254, 436),
            h("0/500", 1135, 232, "trust"),
            h("+200", 1090, 232, "gain"),
            h("2", 1107, 474, "gift_limit"),
            h("已选", 123, 583, "gift_mark"),
            h("偏好礼物", 123, 583, "gift_choice"),
            h("1/1", 138, 602, "gift_amount"),
        ],
    )
    before, pt = gifting.selected(view)
    assert pt == (1107, 663) and before["have"] == 1
    view.hits.append(h("已选", 202, 583, "gift_mark"))
    with pytest.raises(Manual):
        gifting.selected(view)
    assert not gifting.visitor_prompt(View(BASE, [h("是否购买礼物？", 635, 350)]))


def test_cafe_price_is_only_a_reward_cost():
    view = View(
        BASE,
        [
            h("咖啡工坊", 163, 44),
            h("日常营业", 181, 92),
            h("营业目标", 542, 334),
            h("营业奖励", 541, 482),
            h("入门指南", 143, 181),
            h("入门指南", 569, 202),
            h("历史最高营收额", 571, 254),
            h("达到250营收", 575, 377),
            h("开始制作", 1036, 616),
        ],
    )
    coffee.add_fields(
        view,
        lambda rect: {1002: "300/300", 694: "4", 848: "854.PT", 994: "开始制作"}[
            rect[0]
        ],
    )
    before, pt = coffee.info(view)
    assert pt == (1036, 616) and before["score"] == 854
    view.hits = [x for x in view.hits if x.point != (569, 202)]
    with pytest.raises(Manual):
        coffee.info(view)
    results = View(
        BASE,
        [
            h("营业完成", 640, 156),
            h("经营评分", 556, 197),
            h("跳过并退出", 357, 663),
            h("重新挑战", 639, 663),
            h("领取奖励", 922, 663),
            h("有营业奖励需要耗费空闲行程领取，可能获得", 639, 449),
        ],
    )
    coffee.add_fields(results, lambda rect: "4" if rect[0] == 954 else "300/300")
    after, pt = coffee.settlement(results)
    assert (
        pt == (357, 663)
        and after["have"] == before["have"]
        and after["rewardCost"] == 4
    )
    results.hits = results.hits[3:]
    with pytest.raises(Manual):
        coffee.settlement(results)


@pytest.mark.parametrize(
    "w,h,left,top",
    [
        (854, 480, 0, 0),
        (960, 540, 0, 0),
        (960, 600, 0, 30),
        (1280, 720, 0, 0),
        (1366, 768, 0, 0),
        (1600, 900, 0, 0),
        (1920, 1080, 0, 0),
        (2560, 1440, 0, 0),
        (1920, 1200, 0, 60),
        (2400, 1080, 240, 0),
    ],
)
def test_screen_geometry_is_reversible(w, h, left, top):
    f = Image.new("RGB", (w, h))
    f.paste("grey", (left, top, w - left, h - top))
    vp = Viewport.detect(f)
    assert vp and (vp.left, vp.top) == (left, top)
    seen = []
    device = ScreenDevice(
        SimpleNamespace(
            screenshot=lambda: f,
            tap=lambda *p: seen.append(p),
            gesture=lambda *p: seen.append(p),
            short_press=lambda *p: seen.append(p),
        )
    )
    with pytest.raises(DeviceError):
        device.tap(640, 360)
    normalized = device.screenshot()
    assert normalized.size == BASE
    assert upscaled_from(normalized) == (vp.height if vp.height < 720 else None)
    device.tap(640, 360)
    device.scroll_warrant(True)
    device.scroll_growth(False)
    device.short_press(1014, 612, 65)
    assert seen == [
        (w // 2, h // 2),
        (*vp.point(756, 526), *vp.point(756, 335), 680),
        (*vp.point(697, 265), *vp.point(697, 546), 730),
        (*vp.point(1014, 612), 65),
    ]
    assert vp.rect([w // 2, h // 2, 50, 50])[:2] == [640, 360]
    with pytest.raises(ValueError):
        device.tap(1280, 720)


def test_unknown_screen_and_rotation_block_input():
    for size in ((720, 1280), (1920, 1200), (2400, 1080)):
        for color in ("black", "grey"):
            f = Image.new("RGB", size, color)
            d = ScreenDevice(
                SimpleNamespace(
                    screenshot=lambda f=f: f,
                    tap=lambda *a: pytest.fail("unexpected tap"),
                )
            )
            assert d.screenshot() == f
            with pytest.raises(DeviceError):
                d.tap(200, 300)
    src = iter((Image.new("RGB", BASE), Image.new("RGB", (1920, 1080))))
    d = ScreenDevice(
        SimpleNamespace(
            screenshot=lambda: next(src), tap=lambda *a: pytest.fail("unexpected tap")
        )
    )
    d.screenshot()
    with pytest.raises(DeviceError):
        d.screenshot()
    with pytest.raises(DeviceError):
        d.tap(753, 629)


def test_live_template_ticket_matching_and_reject_blank():
    frame = Image.new("RGB", BASE)
    assert orders.panel(frame) == "" and orders.ticket(frame) is None
    rng = np.random.default_rng(12)
    for y in (222, 411):
        for x in orders.COLUMNS:
            # Arbitrary synthetic patterns, no stored screenshots or private UI.
            sample = Image.fromarray(
                rng.integers(0, 255, (9, 8, 3), dtype=np.uint8)
            ).resize((64, 72))
            frame.paste(sample, (x - 32, y - 36))
            if x == orders.COLUMNS[1]:
                frame.paste(sample.resize((48, 54)), (175 if y == 222 else 260, 194))
    y, bean = orders.ticket(frame)
    assert abs(y - 221) <= 1 and bean == 1
    assert orders.ingredients(frame, y, False) == [1]


def test_capture_uses_android_override_not_physical_resolution(monkeypatch):
    from msa.adb import Android

    monkeypatch.setattr("msa.adb.adb_path", lambda: "fake")
    device = Android("serial")
    monkeypatch.setattr(device, "foreground", lambda: True)
    monkeypatch.setattr(
        device,
        "shell",
        lambda *a, **k: (
            "Physical size: 2560x1440\nOverride size: 1920x1080"
            if a == ("wm", "size")
            else ""
        ),
    )
    assert device.info()["size"] == "1920x1080"
    device._capture = lambda: Image.new("RGB", (1280, 720))
    monkeypatch.setattr(
        device, "_adb_screenshot", lambda: Image.new("RGB", (1920, 1080))
    )
    assert device.screenshot().size == (1920, 1080) and device._capture is None


def test_wait_for_cafe_does_not_lose_goal_state():
    from msa.flow import Runner
    from msa.states import State

    hud = View(BASE, [h("咖啡豆", 912, 138), h("杯型", 902, 326)])
    states = []
    runner = Runner(
        SimpleNamespace(screenshot=lambda: None),
        SimpleNamespace(read=lambda _: hud),
        print,
        on_state=states.append,
    )
    runner.task = "activity"
    waiting = State(
        "coffee_wait", "咖啡工坊 · 达标，等待结算", "wait", amount="营收 258 PT"
    )
    runner.report(waiting)
    runner.observe()
    assert states == [waiting, waiting]
    hud.hits.append(h("是否购买", 542, 211))
    with pytest.raises(Manual):
        runner.observe()


def test_execute_craft_returns_to_its_own_weekly_row(tmp_path):
    """Exercise the shared dispatch, including the post-debit review and resume path."""
    from tests.test_msa import Replay, configured, warrant_frame

    weekly = warrant_frame("week")
    weekly.hits[14:17] = [
        h(TASK["name"], 586, 369),
        h("1/5", 581, 417),
        h("前往", 1054, 389),
    ]
    after = recipe(3, 1)
    after.hits.append(h("关闭", 1185, 42, "close"))

    class CraftDevice(Replay):
        def tap(self, x, y):
            assert (x, y) in [(887, 663), (1185, 42)]
            self.inputs.append((x, y))
            self.frames = [after if x == 887 else weekly]

    d = CraftDevice(recipe())
    r = configured(d)
    r.serial = "local"
    book = Ledger("local", r.emit, tmp_path)
    query = {"serial": "local", "mission": TASK, "mode": "preview"}
    assert jobs.run(r, query, tmp_path) == "done"
    key = book.latest("craft")["id"]
    assert jobs.run(r, dict(query, mode="execute", token=key), tmp_path) == "done"
    assert book.latest("craft")["progress"] == "1/5"
    assert [a for a in d.inputs if a[0] != "swipe"] == [(887, 663), (1185, 42)]


def test_review_independent_cafe_without_reopening_or_redeeming(tmp_path):
    from tests.test_msa import Replay, configured

    page = View(
        BASE,
        [
            h("咖啡工坊", 163, 44),
            h("日常营业", 181, 92),
            h("营业目标", 542, 334),
            h("营业奖励", 541, 482),
            h("300/300", 1002, 41, "schedule"),
        ],
    )
    dev = Replay(page)
    r = configured(dev)
    r.serial = "local"
    book = Ledger("local", r.emit, tmp_path)
    old = book.preview(
        "coffee",
        coffee.REPLAY,
        {"item": "入门指南", "have": 300},
        "预览",
        {},
        replay=True,
    )
    row = book.save(old, "verified", "已跳过领奖", after={"have": 300})
    query = {"mode": "check", "serial": "local", "mission": coffee.REPLAY}
    with pytest.raises(Manual):
        jobs.run(r, dict(query, token="wrong"), tmp_path)
    assert jobs.run(r, dict(query, token=row["id"]), tmp_path) == "done"
    assert book.latest("coffee")["state"] == "complete"
    assert not dev.inputs
