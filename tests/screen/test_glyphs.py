"""The HUD's texts, read by laying the stored glyphs on the lit pixels (B1a spec 2.4)."""
from __future__ import annotations

import re

import hud_pictures as hud
import numpy as np
import pytest

from src.screen.glyphs import glyph, lit, read_level, read_text, runs, without_fill_ends
from src.screen.layout import DEFAULT_LAYOUT, load_layout

LAYOUT = load_layout(DEFAULT_LAYOUT).unwrap()
FIELDS = {"hp": "hpmp", "mp": "hpmp", "exp": "exp"}
PATTERNS = {"hp": r"\d+/\d+", "mp": r"\d+/\d+", "exp": r"\d[\d,]*\[\d+\.\d\d%\]"}


def box_on(game, box, white_min=LAYOUT.white_min):
    x1, y1, x2, y2 = box
    return lit(game[y1:y2, x1:x2], white_min)


def number_on(name, field):
    return box_on(hud.picture(name), getattr(LAYOUT, field).number_box)


def text_of(name, field):
    return read_text(without_fill_ends(number_on(name, field)), LAYOUT.fonts[FIELDS[field]])


# (picture, field, what it shows) for every number that the glyphs alone read
READABLE = [pytest.param(entry["file"][:-4], field, entry[field], id=f"{entry['file'][:-4]}-{field}")
            for entry in hud.TRUTH for field in FIELDS
            if entry[field] is not None and not (field == "hp" and entry.get("hp_number_hidden_by_fill_end"))]


@pytest.mark.parametrize("name, field, shown", READABLE)
def test_every_known_number_reads(name, field, shown):
    assert text_of(name, field) == shown


def test_every_known_number_is_among_them():
    shown = {(p.values[1], p.values[2]) for p in READABLE}
    assert {("hp", "2294/2294"), ("hp", "1074/2268"), ("hp", "846/2268"), ("exp", "87,259[62.48%]"),
            ("exp", "98,602[82.35%]"), ("exp", "20,900[16.16%]"), ("exp", "726[0.56%]")} <= shown


def test_fill_end_column_is_ignored():
    """The bright end of a bar's fill is a column lit in every row, alone: it is taken out, and the digit 1 (whose
    column is full too) stays."""
    name, shown = "wb-00840", "1074/2268"
    on = number_on(name, "hp")
    used = np.flatnonzero(on.any(axis=0))
    alone = int(used[0]) - 3
    on[:, alone] = True
    assert read_text(on, LAYOUT.fonts["hpmp"]) is None                    # with it the text does not read
    cleaned = without_fill_ends(on)
    assert not cleaned[:, alone].any()
    assert read_text(cleaned, LAYOUT.fonts["hpmp"]) == shown
    one = next(g.rows for g in LAYOUT.fonts["hpmp"] if g.char == "1")
    assert one.all(axis=0).any()                                          # the 1 has a full column ...
    padded = np.pad(one, ((0, 0), (2, 2)))
    assert np.array_equal(without_fill_ends(padded), padded)              # ... and keeps it


def test_slash_touching_a_four():
    """A slash whose first column is the 4's last one: the last two columns of a glyph's box are not held against it.
    (No recorded number has touching glyphs, so this one is painted.)"""
    font = {g.char: g.rows for g in LAYOUT.fonts["hpmp"]}
    on = np.zeros((8, 40), bool)
    x = 2
    for char, overlap in (("1", 0), ("4", 0), ("/", 1), ("2", 0)):
        rows = font[char]
        x -= overlap
        on[:, x:x + rows.shape[1]] |= rows
        x += rows.shape[1] + 1
    widths = [shape.shape[1] for shape in runs(on)]
    assert max(widths) > font["4"].shape[1]                # the 4 and the slash are one run
    assert read_text(on, LAYOUT.fonts["hpmp"]) == "14/2"


def test_a_tie_between_two_characters_is_none():
    """One changed pixel can make a 9 fit an 8 as well as itself: neither is told."""
    font = LAYOUT.fonts["exp"]
    nine, eight = (next(g.rows for g in font if g.char == c) for c in "98")
    differ = np.argwhere(nine != eight)
    assert len(differ) == 2
    half_way = nine.copy()
    y, x = differ[0]
    half_way[y, x] = ~half_way[y, x]
    on = np.zeros((7, 12), bool)
    on[:, 2:7] = half_way
    assert read_text(on, font) is None


def test_unknown_shape_gives_none():
    """A character that no glyph fits makes the whole text unreadable; it is never skipped."""
    on = without_fill_ends(number_on("wb-00840", "hp"))
    used = np.flatnonzero(on.any(axis=0))
    unknown = on.copy()
    unknown[:, used[-1] - 4:used[-1] + 1] = np.eye(8, 5, dtype=bool) | np.eye(8, 5, k=-3, dtype=bool)
    assert read_text(unknown, LAYOUT.fonts["hpmp"]) is None
    assert read_text(np.zeros((8, 162), bool), LAYOUT.fonts["hpmp"]) == ""


@pytest.mark.parametrize("name, field", [("wb-00618", "hp"), ("wb-00840", "hp"), ("ff2-0000.009", "mp"),
                                         ("wb-00413", "exp")])
def test_one_changed_pixel_still_reads(name, field):
    """A pixel of a glyph that went dark is tolerated; no changed pixel anywhere in the box gives a different number:
    the read is the same, nothing, or not of the field's form (a comma that lost a pixel is a point)."""
    font = LAYOUT.fonts[FIELDS[field]]
    on = without_fill_ends(number_on(name, field))
    shown = hud.truth(name)[field]
    assert read_text(on, font) == shown
    dark_tolerated = lit_pixels = 0
    for y, x in np.ndindex(on.shape):
        flipped = on.copy()
        flipped[y, x] = ~flipped[y, x]
        read = read_text(flipped, font)
        assert read in (shown, None) or re.fullmatch(PATTERNS[field], read) is None, (y, x, read)
        if on[y, x]:
            lit_pixels += 1
            dark_tolerated += read == shown
    assert dark_tolerated > lit_pixels // 2, (dark_tolerated, lit_pixels)


def test_fonts_are_what_the_pictures_hold():
    """Cut at the empty columns, a number whose characters do not touch gives one shape per character: each is exactly
    the stored glyph, and every glyph but none is seen."""
    seen: dict[str, set[str]] = {"hpmp": set(), "exp": set()}
    for param in READABLE:
        name, field, shown = param.values
        font = {g.char: g.rows for g in LAYOUT.fonts[FIELDS[field]]}
        shapes = runs(without_fill_ends(number_on(name, field)))
        if len(shapes) != len(shown):
            continue
        for shape, char in zip(shapes, shown):
            trimmed = font[char][:, font[char].any(axis=0)]
            assert np.array_equal(shape, trimmed), (name, field, char)
            seen[FIELDS[field]].add(char)
    assert set("0123456789/") <= seen["hpmp"]
    assert set("0123456789,.[]%") <= seen["exp"]


@pytest.mark.parametrize("entry", [e for e in hud.TRUTH if e["level"] is not None], ids=lambda e: e["file"])
def test_level_reads(entry):
    on = box_on(hud.picture(entry["file"][:-4]), LAYOUT.level_box, LAYOUT.level_white_min)
    assert read_level(on, LAYOUT.fonts["level"]) == entry["level"]


def test_every_stored_level_variant_is_seen():
    seen = set()
    for entry in hud.TRUTH:
        if entry["level"] is None:
            continue
        on = box_on(hud.picture(entry["file"][:-4]), LAYOUT.level_box, LAYOUT.level_white_min)
        for shape in runs(on):
            seen |= {i for i, g in enumerate(LAYOUT.fonts["level"]) if np.array_equal(g.rows, shape)}
    assert seen == set(range(len(LAYOUT.fonts["level"])))


def level_digit(char):
    return next(g.rows for g in LAYOUT.fonts["level"] if g.char == char)


def unseen_digits():
    """8, 0, 9 and 7 as this font would draw them, from the strokes of the 6 and the 2 (their shapes have never been
    seen)."""
    six, two = level_digit("6"), level_digit("2")
    eight = six.copy()
    eight[4:6] = six[9:11]                        # the upper half closed on the right
    eight[6] = six[14]                            # a waist like the bottom
    zero = six.copy()
    zero[4:8] = six[9]                            # no middle stroke at all
    nine = six[::-1, ::-1].copy()                 # the 6 turned round
    seven = np.zeros_like(two)
    seven[0:2] = two[-1]                          # the 2's foot as the top ...
    seven[2:10] = two[4:12]                       # ... its diagonal going down ...
    seven[10:] = two[10]                          # ... and a stem
    return {"8": eight, "0": zero, "9": nine, "7": seven}


@pytest.mark.parametrize("char", ["8", "0", "9", "7"])
def test_unseen_level_digit_is_none(char):
    shape = unseen_digits()[char]
    assert all(np.count_nonzero(shape != g.rows) > 3 for g in LAYOUT.fonts["level"] if g.rows.shape == shape.shape)
    five = level_digit("2")
    on = np.zeros((15, 32), bool)
    on[:, 1:1 + five.shape[1]] = five
    on[:, 12:12 + shape.shape[1]] = shape
    assert read_level(on, LAYOUT.fonts["level"]) is None


def test_level_near_two_digits_is_none():
    a = glyph("1", "##/##/##")
    b = glyph("7", "##/##/#.")
    on = np.zeros((3, 4), bool)
    on[:, 1:3] = b.rows
    assert read_level(on, (a, b)) is None
    assert read_level(on, (b,)) == 7


def test_level_of_nothing_or_of_a_zero_first_is_none():
    assert read_level(np.zeros((15, 32), bool), LAYOUT.fonts["level"]) is None
    zero = glyph("0", "##/##")
    on = np.zeros((2, 6), bool)
    on[:, 1:3] = True
    on[:, 4:6] = True
    assert read_level(on, (zero,)) is None


def test_glyph_refuses_a_broken_picture():
    for picture in ("#./#", "", "#x/##", "##/"):
        with pytest.raises(ValueError):
            glyph("1", picture)


def test_one_extra_pixel_inside_a_digit_still_reads():
    """The pixel is taken out with its digit; left behind, it would be a shape of its own and nothing would read."""
    on = without_fill_ends(number_on("wb-00618", "hp"))                 # 2032/2268
    zero = int(np.flatnonzero(on.any(axis=0))[0]) + 7                   # the second digit starts seven columns on
    assert on[1:7, zero].all() and not on[3, zero + 2]
    on[3, zero + 2] = True
    assert read_text(on, LAYOUT.fonts["hpmp"]) == "2032/2268"


def test_only_the_forgiven_column_is_forgiven():
    font = LAYOUT.fonts["hpmp"]
    on = without_fill_ends(number_on("wb-00618", "hp"))
    zero = int(np.flatnonzero(on.any(axis=0))[0]) + 7
    on[:, zero + 2] = True                                              # a line through the 0
    assert read_text(on, font) is None
    assert read_text(on, font, forgiven=zero + 2) == "2032/2268"
    assert read_text(on, font, forgiven=zero + 1) is None
