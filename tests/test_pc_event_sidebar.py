"""PC event sidebar after the two sign-in cards have rotated out."""

from dataclasses import replace

import pytest
from PIL import Image, ImageDraw, ImageFilter

from msa import pc_events, pc_ui, screens
from msa.vision import Hit, View


def sidebar(*, shift=0, pc=True, gap=None, cut=None, enrich=True):
    frame = Image.new("RGB", screens.BASE, (24, 24, 32))
    draw = ImageDraw.Draw(frame)
    hits = [Hit("城中大事", (49, 30, 74, 26), .997)]
    for i, title in enumerate(("成长叙事", "拾星入夜", "课题搭档", "搭档首演", "街头探路指南", "假想实验")):
        y = 141 + 71 * i + shift
        if i != gap:
            # Both edges are still visible when the OCR for a row goes missing.
            gold = (112, 103, 74)
            draw.line((46 + shift, y - 37, 46 + shift, y + 11), fill=gold)
            if i != cut:
                draw.line((46 + shift, y + 11, 215 if i == 0 else 204, y + 11), fill=gold)
        hits.append(Hit(title, (52 + shift, y - 9, 60, 18), .97))
    page = View(screens.BASE, hits, pc=pc)
    if not enrich:
        return page, frame
    pc_ui.enrich(page, frame)
    return page


@pytest.mark.parametrize("shift", [-2, 0, 2])
def test_card_edges_and_labels_agree_without_a_daily_event(shift):
    page = sidebar(shift=shift)
    assert page.scene == "event_list"
    assert len(pc_ui.event_rows(page)) == 6
    assert not page.find("sign") and not page.sign_targets
    assert pc_ui.exit_anchor(page).text == "城中大事"


@pytest.mark.parametrize("change", ["header", "middle", "last", "overlap", "partial", "overlay", "dark", "loading"])
def test_unread_card_is_not_proof_that_the_event_ended(change):
    page = sidebar()
    if change in ("header", "middle", "last"):
        page.hits.pop({"header": 0, "middle": 2, "last": 6}[change])
    elif change == "overlap":
        page.hits.append(replace(page.hits[1], text="其他活动"))
    elif change == "partial":
        page.hits[1] = replace(page.hits[1], text="十四日推")
    elif change == "overlay":
        page.hits.append(Hit("确认", (640, 498, 40, 20)))
    elif change == "dark":
        page.dark = True
    else:
        page.transition = True
    assert not pc_ui.event_rows(page)
    assert page.scene != "event_list"
    assert pc_ui.exit_anchor(page) is None


def test_ordinary_text_and_partial_borders_cannot_replace_a_pc_list():
    for page in (sidebar(pc=False), sidebar(gap=1), sidebar(cut=5)):
        assert not pc_ui.event_rows(page)
        assert page.scene != "event_list"
    page = sidebar()
    page.hits = [h for h in page.hits if not h.icon]
    assert not pc_ui.event_rows(page)
    assert page.scene != "event_list"


@pytest.mark.parametrize("issue", ["", "title", "border", "other_event"])
def test_scaled_sidebar_recovers_decoration_only_with_matching_text_and_cards(issue):
    page, frame = sidebar(enrich=False, cut=2 if issue == "border" else None)
    page.hits[0] = replace(page.hits[0], text="S城中大事", score=.84)
    page.hits.pop(2)
    ImageDraw.Draw(frame).line((46, 152, 204, 152), fill=(116, 109, 99))
    fields = {
        (58, 30, 79, 26): "其他页面" if issue == "title" else "城中大事",
        (52, 202, 81, 19): "开幕签到",
        (54, 198, 72, 27): "十四日推演" if issue == "other_event" else "开幕签到",
    }
    pc_events.enrich(page, frame, lambda box, threshold: fields.get(box, ""))
    if issue:
        assert not page.event_rows and not page.single("opening")
    else:
        assert len(page.event_rows) == 6 and page.event_rows[1].text == "开幕签到"
        assert page.scene == "event_list" and not pc_ui.completed_event(page, "opening")


@pytest.mark.parametrize("label", ["拾星入夜", "开幕签到"])
def test_compact_text_can_fill_an_ordinary_row_but_never_authorize_sign_in(label):
    page, frame = sidebar(enrich=False)
    page.hits.pop(1)
    crops = {(50, 131, 68, 21), (50, 132, 63, 20)}
    pc_events.enrich(page, frame, lambda box, threshold: label if box in crops else "")
    assert bool(page.event_rows) == (label == "拾星入夜")
    assert not page.single("opening")


def test_conflicting_names_in_crops_invalidate_a_weak_full_frame_label():
    page, frame = sidebar(enrich=False)
    page.hits[1] = replace(page.hits[1], text="开幕签到", score=.87)
    draw_check(frame, 141)
    pc_events.enrich(page, frame, lambda box, threshold: "开幕签到" if box[0] == 50 else "十四日推演")
    assert not page.event_rows and not pc_ui.completed_event(page, "opening")


def draw_check(frame, y, *, dy=0, partial=False):
    points = [(155, y - 18 + dy), (165, y - 10 + dy), (186, y - 28 + dy)]
    ImageDraw.Draw(frame).line(points[1:] if partial else points, fill=(249, 220, 159), width=5)


@pytest.mark.parametrize("dy", [-2, 0, 2])
def test_completed_fortnight_is_read_from_its_own_card_even_if_full_ocr_loses_the_name(dy):
    page, frame = sidebar(enrich=False)
    page.hits[0] = Hit("城中大事", (74, 30, 54, 26))
    page.hits[-2] = replace(page.hits[-2], text="悬赏令")
    page.hits[-1] = replace(page.hits[-1], text="四日推范", score=.81)
    draw_check(frame, 496, dy=dy)
    pages = {
        (50, 484, 86, 24): "十四日推演", (51, 485, 89, 22): "十四日推演",
        (51, 415, 71, 21): "悬赏令", (52, 415, 57, 21): "悬赏令",
    }
    pc_events.enrich(page, frame, lambda box, threshold: pages.get(box, ""))
    assert page.scene == "event_list"
    assert pc_ui.completed_event(page, "fortnight")
    assert not pc_ui.completed_event(page, "opening")
    assert [h.text for h in pc_ui.event_rows(page)][-2:] == ["悬赏令", "十四日推演"]
    assert pc_ui.exit_anchor(page)


@pytest.mark.parametrize("risk", ["other", "gold", "half", "blur", "title", "conflict"])
def test_background_neighbouring_tick_and_uncertain_frames_do_not_confirm_completion(risk):
    page, frame = sidebar(enrich=False)
    page.hits[-1] = replace(page.hits[-1], text="十四日推演")
    if risk == "gold":
        ImageDraw.Draw(frame).rectangle((150, 460, 188, 490), fill=(235, 205, 142))
    else:
        draw_check(frame, 425 if risk == "other" else 496, partial=risk == "half")
    if risk == "blur":
        frame = frame.filter(ImageFilter.GaussianBlur(2))
    if risk == "title":
        page.hits[-1] = replace(page.hits[-1], box=(236, 487, 80, 18))
    if risk == "conflict":
        page.hits[-1] = replace(page.hits[-1], text="四日推", score=.83)

    def read(box, threshold):
        return "十四日推演" if box[0] == 50 else "开幕签到"

    pc_events.enrich(page, frame, read if risk == "conflict" else None)
    assert not pc_ui.completed_event(page, "fortnight")
    if risk in ("half", "blur", "title", "conflict"):
        assert not pc_ui.event_rows(page)
