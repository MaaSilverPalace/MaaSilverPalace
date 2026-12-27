import json
from io import BytesIO

import numpy as np
import pytest
from PIL import Image, ImageDraw

from msa import gift_profile, gifting
from msa.flow import Manual
from tests.gift_replay import (
    GUEST,
    OTHER,
    Journey,
    bag,
    client,
    grid,
    identity,
    profile,
    roles,
    talk,
    visit,
)
from tests.msa_replay import hit
from tools import collect_gift_avatars as collector
from tools import probe_gift_avatars as probe


def detail(*skins):
    return "".join(f'''
        <button class="char-skin-pill" data-skin-id="{sid}"></button>
        <img class="char-view-img" data-skin-id="{sid}" data-type="head"
             data-src="/icons/Character/CharacterHead/face_{sid}.webp" alt="角色 · {label}头像">
        <h3 class="skin-dossier__name">{name}</h3>
    ''' for sid, name, label in skins)


def test_collects_all_skins_and_single_default_name(tmp_path, monkeypatch):
    image = BytesIO()
    Image.new("RGB", (256, 256)).save(image, format="WEBP")
    pages = {
        "/characters/": '<a href="/characters/1/"></a><a href="/characters/2/"></a>',
        "/characters/1/": detail(("10", "日常", "")),
        "/characters/2/": detail(("20", "默认", "默认 · "), ("21", "限定", "限定 · ")),
    }
    monkeypatch.setattr(collector, "fetch", lambda path, **kw: pages[path].encode() if path in pages else image.getvalue())
    out = tmp_path / "collection"

    assert collector.collect(out) == (2, 3)
    items = json.loads((out / "manifest.json").read_text(encoding="utf8"))
    assert [(item["character_id"], item["skin"]) for item in items] == [("1", "日常"), ("2", "默认"), ("2", "限定")]
    assert collector.make_templates(out, tmp_path / "templates") == 3
    for path in (tmp_path / "templates").glob("*/*.png"):
        with Image.open(path) as template:
            assert template.size == (58, 58)
    with pytest.raises(FileExistsError):
        collector.collect(out)


def test_collection_does_not_publish_incomplete_skin_list(tmp_path, monkeypatch):
    monkeypatch.setattr(collector, "fetch", lambda path, **kw: (
        '<a href="/characters/1/"></a>' if path == "/characters/" else
        detail(("10", "默认", "")) + '<button class="char-skin-pill" data-skin-id="11"></button>'
    ).encode())
    out = tmp_path / "collection"
    with pytest.raises(ValueError, match="数量不一致"):
        collector.collect(out)
    assert not out.exists()


def test_bundled_templates_cover_recipients_without_a_local_download(locate):
    templates = gift_profile.portrait_templates()
    assert {a.character for a in templates} >= set(gift_profile.PORTRAITS) - {"灰姑娘"}
    assert all(a.image.size == (58, 58) for a in templates)
    skins = [a for a in templates if a.character_id == "1501"]
    assert {a.character for a in skins} == {"厄什栗"}
    assert {"灰姑娘", "魔法一夜", "新任助手"} <= {a.skin for a in skins}
    for skin in skins:
        match, = locate(screenshot([(62, 68, skin)]), templates, "identity")
        assert (match.character, match.skin) == ("厄什栗", skin.skin)


@pytest.fixture
def locate():
    pytest.importorskip("cv2")
    return gift_profile.locate


def avatar(character_id, skin, rng_seed):
    rng = np.random.default_rng(rng_seed)
    pixels = rng.integers(0, 255, (16, 16, 3), dtype=np.uint8)
    return gift_profile.Avatar(character_id, character_id, skin, Image.fromarray(pixels).resize((58, 58)))


def screenshot(cards):
    screen = Image.new("RGB", gift_profile.SIZE, (30, 29, 28))
    for cx, cy, reference in cards:
        tile = reference.image.resize((24, 24), Image.Resampling.LANCZOS)
        screen.paste(tile, (cx - 12, cy - 12))
    return screen


@pytest.mark.parametrize("lay, x", [("profile", 59), ("identity", 62)])
@pytest.mark.parametrize("y", [65, 94, 137, 265])
def test_search_follows_cards_at_nonfixed_row_positions(locate, lay, x, y):
    base = avatar("1", "default", 17)
    variant = avatar("1", "variant", 8)
    other = avatar("2", "default", 27)
    candidates = locate(screenshot([(x, y, variant), (x + 60, y, other)]), [base, variant, other], lay)
    assert [(c.character_id, c.skin, c.center) for c in candidates] == [
        ("1", "variant", (x, y)), ("2", "default", (x + 60, y)),
    ]


def test_cross_character_collision_is_not_reported_but_same_role_alias_is(locate):
    original = avatar("1", "default", 17)
    same_character = avatar("1", "variant", 17)
    other_character = avatar("2", "default", 17)
    image = screenshot([(59, 83, original)])
    assert locate(image, [original, other_character]) == []
    assert len(locate(image, [original, same_character])) == 1


def test_duplicate_target_locations_do_not_pick_one(locate):
    portrait = avatar("1", "default", 17)
    candidates = locate(screenshot([(59, 83, portrait), (179, 152, portrait)]), [portrait])
    result = probe.readout(candidates, (1920, 1080), "1")
    assert [item["center"] for item in result["candidates"]] == [(177, 249), (537, 456)]
    assert result["target_candidate"] is None


def test_rows_anchor_to_scroll_offset_and_reject_a_between_row_peak():
    ids_and_positions = [("1", 59, 83, 0), ("2", 119, 84, 1),
                         ("3", 179, 153, 2), ("4", 119, 129, 1)]
    votes = [gift_profile.Candidate(id_, id_, "default", (x, y), col, .95)
             for id_, x, y, col in ids_and_positions]
    assert [candidate.character_id for candidate in gift_profile.resolve(votes)] == ["1", "2", "3"]


def test_clipped_row_not_reported(locate):
    portrait = avatar("1", "default", 17)
    assert locate(screenshot([(59, 44, portrait)]), [portrait]) == []


def roster(view, cards, *, selected=None):
    view.hits[:] = [h for h in view.hits if h.icon not in {"profile_candidate", "profile_selected"}]
    image = screenshot(cards)
    if selected:
        x, y = selected
        draw = ImageDraw.Draw(image)
        for dx in (-28, 27):
            draw.line((x + dx, y - 21, x + dx, y + 27), fill=(221, 219, 207))
    view.gift_roster = gift_profile.roster_panel(image)
    return view


class ScrollJourney(Journey):
    def __init__(self, first, next_page, routes=()):
        super().__init__(False)
        self.frames = [first]
        self.next_page = next_page
        self.routes = list(routes)

    def gesture(self, *args):
        self.inputs.append(args)
        self.frames = [self.next_page]


@pytest.mark.parametrize("direction", ["down", "up"])
def test_gifting_finds_target_on_scrolled_page_and_checks_preview_name(locate, monkeypatch, direction):
    target, other = avatar(GUEST, "variant", 17), avatar(OTHER, "default", 8)
    monkeypatch.setattr(gift_profile, "templates_for", lambda who: (target, other))
    first = roster(grid(), [(59, 65, other)], selected=(59, 65))
    before = roster(grid(), [(119, 92, target)])
    after = roster(grid(True), [(119, 92, target)], selected=(119, 92))
    device = ScrollJourney(first, before if direction == "down" else first,
                           [((238, 184), after), ((1186, 41), profile(GUEST))])
    down, up = (284, 520, 284, 250, 680), (284, 250, 284, 520, 680)
    if direction == "up":
        forward = device.gesture

        def gesture(*args):
            if args == up:
                device.next_page = before
            forward(*args)

        device.gesture = gesture
    result = gift_profile.choose(client(device), first, GUEST)
    expected_swipes = [down] if direction == "down" else [down, up]
    assert device.inputs == [*expected_swipes, (238, 184), (1186, 41)]
    assert gift_profile.name(result) == GUEST


def test_gifting_wrong_name_stops_after_click_before_leaving_profile_picker(locate, monkeypatch):
    target = avatar(GUEST, "variant", 17)
    monkeypatch.setattr(gift_profile, "templates_for", lambda who: (target,))
    first = roster(grid(), [(119, 92, target)])
    wrong = roster(grid(), [(119, 92, target)], selected=(119, 92))
    device = ScrollJourney(first, first, [((238, 184), wrong)])
    with pytest.raises(Manual, match="未识别选中角色的姓名"):
        gift_profile.choose(client(device), first, GUEST)
    assert device.inputs == [(238, 184)]


def test_gifting_wrong_identity_stops_before_opening_companion(locate, monkeypatch):
    target = avatar(GUEST, "variant", 17)
    monkeypatch.setattr(gift_profile, "templates_for", lambda who: (target,))
    first = roster(roles(False), [(122, 93, target)])
    selected = roster(roles(True), [(122, 93, target)], selected=(122, 93))
    device = ScrollJourney(first, first, [((244, 186), selected), ((666, 160), identity(OTHER))])
    with pytest.raises(Manual, match="未赠礼"):
        gift_profile.open_profile(client(device), first, GUEST)
    assert device.inputs == [(244, 186), (666, 160)]


@pytest.mark.parametrize("skin", ["灰姑娘", "魔法一夜", "新任助手"])
def test_first_card_skin_identifies_character_separately_from_selection(locate, monkeypatch, skin):
    who = "厄什栗"
    skins = [
        gift_profile.Avatar("1501", who, title, avatar("1501", title, seed).image)
        for seed, title in enumerate(("灰姑娘", "魔法一夜", "新任助手"))
    ]
    other = avatar(OTHER, "千金", 8)
    atlas = (*skins, other)
    monkeypatch.setattr(gift_profile, "portrait_templates", lambda: atlas)
    assert gift_profile.identity_hint(skin) == who

    # First-row art and selection borders have slightly different centres.
    worn = next(item for item in skins if item.skin == skin)
    cards = [(64, 68, worn), (122, 68, other)]
    first = roster(roles(False), cards)
    chosen = roster(roles(True), cards, selected=(62, 68))
    hits = gift_profile.locate_panel(first.gift_roster, atlas, "identity")
    assert [(c.character_id, c.skin) for c in hits if c.character == who] == [("1501", skin)]
    assert gift_profile.selection(first.gift_roster, "identity") is None
    assert gift_profile.selection(chosen.gift_roster, "identity") == (62, 71)

    card = identity(who)
    card.hits[1] = hit(f"{who}·{skin}", 165, 54)
    device = ScrollJourney(first, first, [
        ((128, 136), chosen), ((666, 160), card), ((1007, 662), profile(who)),
    ])
    _, verified = gift_profile.open_profile_recipient(client(device), first, who)
    assert verified == who
    assert device.inputs == [(128, 136), (666, 160), (1007, 662)]


@pytest.mark.parametrize("who,title", [("厄什栗", "灰姑娘"), ("尔阁", "月下访客")])
@pytest.mark.parametrize("right_title", [True, False])
def test_identity_title_is_only_a_hint_until_verified_in_game(
    locate, monkeypatch, who, title, right_title
):
    reference = avatar("1501", title, 17)
    other = avatar(OTHER, "default", 8)
    templates = (gift_profile.Avatar("1501", who, title, reference.image), other)
    monkeypatch.setattr(gift_profile, "portrait_templates", lambda: templates)
    assert gift_profile.templates_for(title) == ()
    assert gift_profile.identity_hint(title) == who

    cards = [(62, 93, other), (122, 93, reference)]
    first = roster(roles(False), cards, selected=(62, 93))
    chosen = roster(roles(True), cards, selected=(122, 93))
    card = identity(who)
    card.hits[1] = hit(who + "·" + (title if right_title else "其他身份"), 165, 54)
    device = ScrollJourney(first, first, [
        ((244, 186), chosen), ((666, 160), card), ((1007, 662), profile(who)),
        ((732, 96), visit(who)), ((782, 442), talk(who)), ((886, 383), bag(who)),
    ])
    if right_title:
        assert gifting.prepare(client(device), title, select=False) == who
        assert not device.routes
    else:
        with pytest.raises(Manual, match="未赠礼"):
            gifting.prepare(client(device), title, select=False)
        assert device.inputs == [(244, 186), (666, 160)]


def test_worn_skin_does_not_require_reselecting_an_already_verified_character(locate, monkeypatch):
    who = "厄什栗"
    atlas = tuple(gift_profile.Avatar("1501", who, label, avatar("1501", label, i).image)
                  for i, label in enumerate(("灰姑娘", "魔法一夜", "新任助手")))
    monkeypatch.setattr(gift_profile, "portrait_templates", lambda: atlas)
    first = identity(who)
    first.hits[1] = hit("厄什栗·灰姑娘", 165, 54)
    device = ScrollJourney(first, first, [((1007, 662), profile(who))])
    _, verified = gift_profile.open_profile_recipient(client(device), first, "灰姑娘")
    assert verified == who
    assert device.inputs == [(1007, 662)]


def test_roster_retries_only_unchanged_selection_and_dismissal(locate, monkeypatch):
    target = avatar(GUEST, "variant", 17)
    monkeypatch.setattr(gift_profile, "templates_for", lambda who: (target,))
    first = roster(roles(False), [(122, 93, target)])
    chosen = roster(roles(True), [(122, 93, target)], selected=(122, 93))
    device = ScrollJourney(first, first, [
        ((244, 186), first), ((244, 186), chosen), ((666, 160), chosen),
        ((666, 160), identity(GUEST)), ((1007, 662), profile(GUEST)),
    ])
    _, verified = gift_profile.open_profile_recipient(client(device), first, GUEST)
    assert verified == GUEST
    assert not device.routes


def test_identity_hint_rejects_ambiguous_labels_and_prefers_real_names(monkeypatch):
    label = "月下访客"
    first = avatar("1", label, 1)
    second = avatar("2", label, 2)
    monkeypatch.setattr(gift_profile, "portrait_templates", lambda: (first, second))
    assert gift_profile.identity_hint(label) == ""
    exact = avatar(label, "默认", 3)
    monkeypatch.setattr(gift_profile, "portrait_templates", lambda: (first, exact))
    assert gift_profile.identity_hint(label) == ""
    assert gift_profile.templates_for(label) == (first, exact)


def test_gifting_duplicate_portrait_candidates_do_not_swipe_or_tap(locate, monkeypatch):
    target = avatar(GUEST, "variant", 17)
    monkeypatch.setattr(gift_profile, "templates_for", lambda who: (target,))
    first = roster(grid(), [(59, 65, target), (119, 65, target)])
    device = ScrollJourney(first, first)
    with pytest.raises(Manual, match="多个匹配"):
        gift_profile.choose(client(device), first, GUEST)
    assert not device.inputs


def test_gifting_stops_at_both_edges_without_a_recognized_target(locate, monkeypatch):
    target, other = avatar(GUEST, "variant", 17), avatar(OTHER, "default", 8)
    monkeypatch.setattr(gift_profile, "templates_for", lambda who: (target, other))
    first = roster(grid(), [(59, 65, other)])
    device = ScrollJourney(first, first)
    with pytest.raises(Manual, match="请手动选好角色"):
        gift_profile.choose(client(device), first, GUEST)
    assert device.inputs == [(284, 520, 284, 250, 680), (284, 250, 284, 520, 680)]


def test_no_templates_uses_existing_picker(monkeypatch):
    monkeypatch.setattr(gift_profile, "portrait_templates", lambda: ())
    first = grid()
    first.gift_roster = gift_profile.roster_panel(screenshot([]))
    device = ScrollJourney(first, first, [((238, 274), grid(True)), ((1186, 41), profile(GUEST))])
    assert gift_profile.name(gift_profile.choose(client(device), first, GUEST)) == GUEST
    assert device.inputs == [(238, 274), (1186, 41)]


def test_pc_template_uses_scaled_visible_grid_and_rejects_conflicting_palette(locate, monkeypatch):
    from tests.test_pc_layout import hit as pc_hit
    from tests.test_pc_layout import page

    target = avatar(GUEST, "default", 73)
    monkeypatch.setattr(gift_profile, "portrait_templates", lambda: (target,))
    view = page(("选择角色", 67, 31), ("默契度", 103, 657))
    screen = Image.new("RGB", (1280, 720), (30, 29, 28))
    tile = target.image.resize((38, 38), Image.Resampling.LANCZOS)
    screen.paste(tile, (164 - 19, 228 - 19))
    gift_profile.enrich(view, screen, lambda *_: "")
    assert gift_profile._pc_portrait(view, GUEST) == (164, 228)
    view.hits.append(pc_hit(OTHER, 164, 228, "profile_candidate"))
    assert gift_profile._pc_portrait(view, GUEST) is None
