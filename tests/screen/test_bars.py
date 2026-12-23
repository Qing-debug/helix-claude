"""The bars, their numbers and the level as one picture and the ones before it say them (B1a spec 2.4)."""
from __future__ import annotations

from dataclasses import replace

import cv2
import hud_pictures as hud
import numpy as np
import pytest

from src.screen.bars import ReadMemory, read_bar, read_hud
from src.screen.glyphs import lit
from src.screen.layout import DEFAULT_LAYOUT, load_layout

LAYOUT = load_layout(DEFAULT_LAYOUT).unwrap()
HP_X0, HP_X1 = LAYOUT.hp.bar_x
# With these limits the bright end of the fill (200 to 244 grey) counts as text and a pale flash as an empty bar: they
# make the pictures for rules b and c, which the layout's own limits read without them.
DIM = replace(LAYOUT, white_min=200, hp=replace(LAYOUT.hp, fill=100))


def read(game, layout=LAYOUT, **memory):
    return read_hud(game, layout, ReadMemory(**memory))[0]


def with_hp():
    return [e["file"][:-4] for e in hud.TRUTH if e["hp"] is not None]


@pytest.mark.parametrize("name", with_hp())
def test_every_picture_reads_hp_mp_and_exp(name):
    """With the maximum of an earlier picture known: by the number, or by the bar where the fill's end hides it."""
    entry = hud.truth(name)
    hp_max, mp_max = (int(entry[k].split("/")[1]) for k in ("hp", "mp"))
    readings = read(hud.picture(name), hp_max=hp_max, mp_max=mp_max)
    slack = 0.012 if entry.get("hp_number_hidden_by_fill_end") else 1e-9
    assert readings.hp == pytest.approx(hud.share(entry["hp"]), abs=slack)
    assert readings.mp == pytest.approx(hud.share(entry["mp"]), abs=1e-9)
    points, percent = entry["exp"].rstrip("%]").split("[")
    assert readings.exp == pytest.approx(float(percent) / 100, abs=1e-9)
    behind = entry.get("exp_bar_runs_behind")            # the bar is still filling: the points are not believed yet
    assert readings.exp_points == (None if behind else int(points.replace(",", "")))
    assert readings.dead is False


@pytest.mark.parametrize("name", with_hp())
def test_bar_is_near_the_number(name):
    entry = hud.truth(name)
    if entry.get("hp_bar_reads_short"):
        return
    game = hud.picture(name)
    assert read_bar(game, LAYOUT.hp).fraction == pytest.approx(hud.share(entry["hp"]), abs=0.012)
    assert read_bar(game, LAYOUT.mp).fraction == pytest.approx(hud.share(entry["mp"]), abs=0.011)
    percent = float(entry["exp"].rstrip("%]").split("[")[1]) / 100
    exp = read_bar(game, LAYOUT.exp)
    if entry.get("exp_bar_runs_behind"):
        assert percent - exp.fraction > 0.005
    else:
        assert exp.low - 0.001 <= percent <= exp.fraction + 0.001


def test_no_hud_reads_nothing():
    """The whole screen dimmed: no number, no bar, no level."""
    readings = read(hud.picture("wb-00327"), hp_max=2243, mp_max=8073)
    assert (readings.hp, readings.mp, readings.exp, readings.level, readings.exp_points, readings.dead) == (None,) * 6


def test_covered_bar_is_none_not_zero():
    """A window over a bar has no coloured columns: it would read as 0, so a bar alone never says 0."""
    for fill in (20, 120, 240):
        game = hud.picture("wb-00430")
        game[710:756, 589:790] = fill
        game[757:768] = fill
        readings = read(game, hp_max=2268, mp_max=8225)
        assert (readings.hp, readings.mp, readings.exp, readings.exp_points, readings.dead) == (None,) * 5, fill
    assert read_bar(game, LAYOUT.hp).filled == 0 and read_bar(game, LAYOUT.hp).misfit == 0


def test_half_covered_bars_are_none():
    """Picture 00255: a window from x 660 on leaves one digit of each number and a shorter bar."""
    game = hud.picture("wb-00255")
    bar = read_bar(game, LAYOUT.hp)
    assert bar.fraction == pytest.approx(0.381, abs=0.002) and bar.misfit == 0
    readings = read(game, hp_max=2243, mp_max=8073)
    assert (readings.hp, readings.mp, readings.exp, readings.exp_points, readings.dead) == (None,) * 5


def covered_right_parts(count, seed):
    """Windows over the right part of the HP bar and number, on pictures whose HP is known."""
    rng = np.random.default_rng(seed)
    known = [n for n in with_hp() if not hud.truth(n).get("hp_bar_reads_short")]
    for i in range(count):
        name = known[int(rng.integers(len(known)))]
        kind = ("light", "dark", "copied")[i % 3]
        x0 = int(rng.integers(HP_X0, HP_X1))
        x1 = 790 if i % 2 else 900
        yield name, kind, x0, hud.cover(hud.picture(name), x0, x1, kind, rng)


def test_random_covers_of_hp_give_no_wrong_number():
    wrong, told = [], 0
    for name, kind, x0, game in covered_right_parts(600, seed=1):
        entry = hud.truth(name)
        hp = read(game, hp_max=int(entry["hp"].split("/")[1])).hp
        if hp is None:
            continue
        told += 1
        if abs(hp - hud.share(entry["hp"])) > 0.05:
            wrong.append((name, kind, x0, hp, hud.share(entry["hp"])))
    assert not wrong
    assert told > 40                    # a window right of the number leaves it readable: the test sees both answers


def test_a_dark_window_over_the_last_digit_gives_no_number():
    """The case the maximum alone does not catch: a full bar, a window from inside the last digit on. With one glyph
    left out, the number would pass with the bar at two thirds."""
    name = "wb-00430"                                    # 2268/2268
    for x0 in range(712, 722):
        game = hud.picture(name)
        game[714:730, x0:786] = 20
        hp = read(game, hp_max=2268).hp
        assert hp is None or hp == pytest.approx(1.0, abs=0.05), (x0, hp)


def paint_hp(text, filled):
    """A real picture whose HP number and bar say something else."""
    game = hud.picture("wb-00430")
    hud.blank_box(game, LAYOUT.hp.number_box, LAYOUT.hp.bar_rows[0])
    hud.set_bar(game, (*LAYOUT.hp.bar_rows, *range(717, 725)), HP_X0, HP_X1, filled)
    hud.write_text(game, LAYOUT.hp.number_box, text, LAYOUT.fonts["hpmp"], x=70)
    return game


def test_printed_zero_is_dead_with_an_empty_bar():
    readings = read(paint_hp("0/2268", 0.0))
    assert (readings.hp, readings.dead) == (0.0, True)


def test_printed_zero_with_a_filled_bar_is_not_dead():
    """A window that leaves only the 0/2268 of 100/2268."""
    far = read(paint_hp("0/2268", 0.3), hp_max=2268)
    assert (far.hp, far.dead) == (None, None)
    near = read(paint_hp("0/2268", 0.044), hp_max=2268)     # rule b gives the number, the bar says not empty
    assert (near.hp, near.dead) == (0.0, None)


def test_a_number_with_a_leading_zero_is_not_believed():
    """What a window leaves of 1068/2268 when it hides the 1 and the start of the bar."""
    assert read(paint_hp("68/2268", 0.03), hp_max=2268).hp == pytest.approx(68 / 2268)
    assert read(paint_hp("068/2268", 0.03), hp_max=2268).hp is None


def test_a_window_over_the_start_of_a_full_bar_is_not_dead():
    """A window up to the last digit of 1300/2268: "0/2268" is left, and the bar's end shows that it is not empty."""
    game = paint_hp("", 0.573)
    game[700:768, 585:680] = 30
    hud.write_text(game, LAYOUT.hp.number_box, "0/2268", LAYOUT.fonts["hpmp"], x=78)
    bar = read_bar(game, LAYOUT.hp)
    assert bar.filled == 0 and bar.misfit > 4
    assert read(game, hp_max=2268).dead is not True


def test_bar_lags_behind_number():
    game = hud.picture("wb-00864")                          # 1073/2268 with the bar, pale for a moment, at 0.381
    assert read_bar(game, DIM.hp).fraction == pytest.approx(0.381, abs=0.002)
    assert read(game, DIM, hp_max=2268).hp == pytest.approx(1073 / 2268)
    assert read(game, DIM, hp_max=None).hp is None               # no maximum of an earlier picture: not believed
    assert read(game, DIM, hp_max=2243).hp is None
    assert read(game, DIM).dead is None


def hidden():
    return [n for n in with_hp() if hud.truth(n).get("hp_number_hidden_by_fill_end")]


@pytest.mark.parametrize("name", hidden())
def test_fill_end_through_the_number_gives_the_bar(name):
    entry = hud.truth(name)
    game = hud.picture(name)
    assert read(game).hp == pytest.approx(hud.share(entry["hp"]), abs=1e-9)     # the layout's limits read the number
    bar = read_bar(game, DIM.hp)
    assert read(game, DIM, hp_max=2268).hp == bar.fraction == pytest.approx(hud.share(entry["hp"]), abs=0.012)
    assert read(game, DIM).hp is None                            # rule c needs the maximum of a picture that passed rule a
    assert read(game, DIM, hp_max=2243).hp is None


def test_rule_c_needs_a_bar_that_is_clean():
    """A bar with a hole (a pale flash, a window) may end anywhere: it does not stand in for the number."""
    game = hud.picture("wb-00708")
    for row in LAYOUT.hp.bar_rows:
        game[row, 600:606] = 100
    assert read_bar(game, DIM.hp).misfit == 6
    assert read(game, DIM, hp_max=2268).hp is None


def test_rule_c_needs_a_number_that_agrees_with_the_bar():
    """A window that leaves the whole number but shortens the bar: forgiving its edge would read 2268/2268 beside a bar
    at 80 %, so nothing is told."""
    game = paint_hp("2268/2268", 0.8)
    end = HP_X0 + read_bar(game, LAYOUT.hp).filled
    game[718:723, end] = 255                                # the window's edge, lit in the number box
    assert read(game, hp_max=2268).hp is None


def test_the_maximum_is_remembered_from_a_number_that_agrees_with_its_bar():
    memory = ReadMemory()
    _, memory = read_hud(hud.picture("wb-00708"), DIM, memory)
    assert memory.hp_max is None and memory.mp_max == 8225
    _, memory = read_hud(hud.picture("wb-00430"), DIM, memory)
    assert memory.hp_max == 2268
    readings, memory = read_hud(hud.picture("wb-00708"), DIM, memory)
    assert readings.hp == pytest.approx(1501 / 2268, abs=0.012)
    readings, after = read_hud(hud.picture("wb-00864"), DIM, memory)     # rule b uses it and keeps it
    assert after.hp_max == 2268


def paint_exp(game, text, filled=None):
    hud.blank_box(game, LAYOUT.exp.number_box, LAYOUT.exp.bar_rows[0])
    widths = {g.char: g.rows.shape[1] for g in LAYOUT.fonts["exp"]}
    width = sum(widths[char] + 1 for char in text) - 1
    hud.write_text(game, LAYOUT.exp.number_box, text, LAYOUT.fonts["exp"],
                   x=(sum(LAYOUT.exp.scale) - width) // 2 - LAYOUT.exp.number_box[0])       # centred, as the game does
    if filled is not None:
        hud.set_bar(game, LAYOUT.exp.bar_rows, *LAYOUT.exp.bar_x, (filled * 1366 - 8) / 1350)
    return game


def test_exp_needs_all_three():
    """Number, percentage and the bar's length; a number that does not belong to the percentage gives no points."""
    base = "wb-00430"                                       # 20,900 [16.16%]
    readings, memory = read_hud(hud.picture(base), LAYOUT, ReadMemory())
    assert (readings.exp, readings.exp_points) == (0.1616, 20_900)
    assert memory.exp_quotient == pytest.approx(20_900 / 0.1616)

    other_bar = paint_exp(hud.picture(base), "20,900[16.16%]", filled=0.30)    # the bar says more
    readings = read_hud(other_bar, LAYOUT, ReadMemory())[0]
    assert (readings.exp, readings.exp_points) == (0.1616, None)

    wrong_digit = paint_exp(hud.picture(base), "25,900[16.16%]")
    assert read_hud(wrong_digit, LAYOUT, memory)[0].exp_points is None          # 24 % off the last quotient
    assert read_hud(wrong_digit, LAYOUT, ReadMemory())[0].exp_points == 25_900  # nothing to compare with

    more = paint_exp(hud.picture(base), "21,050[16.27%]", filled=0.1627)
    readings, after = read_hud(more, LAYOUT, memory)
    assert readings.exp_points == 21_050 and after.exp_quotient == pytest.approx(21_050 / 0.1627)

    full = paint_exp(hud.picture(base), "129,000[100.00%]", filled=1.0)
    assert read_hud(full, LAYOUT, ReadMemory())[0].exp_points is None


def test_exp_points_after_a_level_up():
    """The new level is bigger: its quotient counts once the new level is read twice. Under 1 % the two decimals say
    too little, so the quotient is neither compared nor kept."""
    _, memory = read_hud(hud.picture("wb-00430"), LAYOUT, ReadMemory())         # level 52, quotient 129,331
    _, memory = read_hud(hud.picture("wb-00430"), LAYOUT, memory)
    assert (memory.exp_level, memory.level_before) == (52, 52)
    small = hud.picture("wb-00408")                                             # 726 [0.56%], level 52
    readings, after = read_hud(small, LAYOUT, memory)
    assert readings.exp_points == 726 and after.exp_quotient == memory.exp_quotient

    next_level = paint_exp(hud.picture("screen-105538-1"), "7,294[5.64%]", filled=0.0564)    # level 53, quotient 129,326
    bigger = paint_exp(hud.picture("screen-105538-1"), "10,000[5.00%]", filled=0.05)        # quotient 200,000
    assert read_hud(next_level, LAYOUT, memory)[0].exp_points == 7294
    readings, memory = read_hud(bigger, LAYOUT, memory)                         # level 53 read once: not yet
    assert (readings.level, readings.exp_points) == (None, None)
    readings, memory = read_hud(bigger, LAYOUT, memory)
    assert (readings.level, readings.exp_points, memory.exp_level) == (53, 10_000, 53)


def test_a_window_over_the_first_digit_is_not_believed():
    """The first digit hidden, "98,602" reads "8,602": believed once, it would refuse every right number after it. A
    window over the number lies over the bar too, so the bar is not clean."""
    game = hud.picture("wb-00000")                          # 98,602 [82.35%]
    first = int(np.flatnonzero(lit(game[759:766, 600:766], LAYOUT.white_min).any(axis=0))[0]) + 600
    game[757:768, first - 1:first + 6] = 20
    readings, memory = read_hud(game, LAYOUT, ReadMemory())
    assert readings.exp_points is None and memory.exp_quotient is None
    assert readings.exp == pytest.approx(0.8235)            # the percentage itself is whole


def test_a_hidden_first_digit_where_the_bar_is_empty_is_not_believed():
    """Below about 45 % the number stands over the empty part of the bar, so a window there leaves the bar clean:
    "87,259" read "7,259", and that size refused every right number until the next level."""
    whole = paint_exp(hud.picture("wb-00430"), "87,259[30.00%]", filled=0.30)
    first = int(np.flatnonzero(lit(whole[759:766, 600:766], LAYOUT.white_min).any(axis=0))[0]) + 600
    covered = whole.copy()
    covered[757:768, first - 1:first + 5] = 30
    readings, memory = read_hud(covered, LAYOUT, ReadMemory())
    assert (readings.exp, readings.exp_points, memory.exp_quotient) == (0.30, None, None)
    assert read_hud(whole, LAYOUT, memory)[0].exp_points == 87_259


@pytest.mark.parametrize("printed", ["0,900[16.16%]", "20,90[16.16%]", "20900,[16.16%]", "0[16.16%]"])
def test_a_number_the_game_would_not_print_is_not_believed(printed):
    game = paint_exp(hud.picture("wb-00430"), printed)
    assert read(game).exp_points is None


def test_the_exp_bar_does_not_stand_in_for_the_number():
    """A dark window over the EXP row from inside the bar on: the bar ends at the window, clean, at 0.48 of 0.8235."""
    game = hud.picture("wb-00000")
    game[757:768, 660:] = 30
    bar = read_bar(game, LAYOUT.exp)
    assert bar.misfit == 0 and bar.fraction == pytest.approx(0.483, abs=0.001)
    readings = read(game)
    assert (readings.exp, readings.exp_points) == (None, None)


def test_level_needs_two_pictures():
    memory = ReadMemory()
    readings, memory = read_hud(hud.picture("wb-00000"), LAYOUT, memory)
    assert readings.level is None
    readings, memory = read_hud(hud.picture("wb-00000"), LAYOUT, memory)
    assert readings.level == 51
    readings, memory = read_hud(hud.picture("screen-105538-1"), LAYOUT, memory)     # 53 once
    assert readings.level is None
    readings, memory = read_hud(hud.picture("wb-00000"), LAYOUT, memory)            # 51 again, but not twice in a row
    assert readings.level is None
    readings, memory = read_hud(hud.picture("wb-00327"), LAYOUT, memory)            # unreadable resets it
    assert (readings.level, memory.level_before) == (None, None)


def test_a_picture_of_another_size_is_refused():
    with pytest.raises(ValueError):
        read_hud(np.zeros((799, 1366, 3), np.uint8), LAYOUT, ReadMemory())


def test_the_same_text_is_not_read_again(monkeypatch):
    import src.screen.bars as bars

    calls = []
    real = bars.read_text
    monkeypatch.setattr(bars, "read_text", lambda on, font, **k: calls.append(1) or real(on, font, **k))
    game = hud.picture("wb-00430")
    first, memory = read_hud(game, LAYOUT, ReadMemory())
    assert len(calls) == 3
    second, memory = read_hud(game, LAYOUT, memory)
    assert len(calls) == 3
    assert (second.hp, second.mp, second.exp, second.exp_points) == (first.hp, first.mp, first.exp, first.exp_points)


@pytest.mark.parametrize("name", [e["file"][:-4] for e in hud.TRUTH])
def test_jpeg_with_exact_parts_reads_the_same(name):
    """The recorder keeps the picture as JPEG 70 and the exact boxes as PNG, pasted back on loading."""
    game = hud.picture(name)
    ok, encoded = cv2.imencode(".jpg", game, [cv2.IMWRITE_JPEG_QUALITY, 70])
    assert ok
    loaded = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
    for x1, y1, x2, y2 in LAYOUT.exact_boxes:
        loaded[y1:y2, x1:x2] = game[y1:y2, x1:x2]
    memory = ReadMemory(hp_max=2268, mp_max=8225)
    assert read_hud(loaded, LAYOUT, memory) == read_hud(game, LAYOUT, memory)
    assert LAYOUT.landmark_score(loaded) == LAYOUT.landmark_score(game)
