"""Windows known by their look (B1b spec 2.7): the game's own notices end no run, and nothing hides behind them."""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest
import window_pictures as wp

import src.screen.watch as watch
from src.screen.known_windows import DEFAULT_WINDOWS, KnownWindow, KnownWindows, learn, load_windows
from src.screen.layout import DEFAULT_LAYOUT, load_layout
from src.screen.windows import OverlayFinder

S = 1_000_000_000
KNOWN = load_windows(DEFAULT_WINDOWS).unwrap()
DATA = Path(__file__).parent / "data"
AT = (528, 32)                                # where the game shows the banner
CURSE_AT = (336, 144)


def banner(game, at=AT, strength=1.0, name="multikill"):
    entry = next(entry for entry in KNOWN.entries if entry.name == name)
    solid = cv2.morphologyEx(entry.mask.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((41, 41), np.uint8)) > 0
    solid |= "curse" in name                    # the finder seldom lists the real one, which is see-through
    (x, y), (h, w), out = at, solid.shape, game.copy()
    shown = cv2.addWeighted(entry.look, strength, game[y:y + h, x:x + w], 1 - strength, 0)
    out[y:y + h, x:x + w][solid] = shown[solid]
    return out


def seen(pictures, known=KNOWN, finder=None, start=0):
    """The looks of a finder that has seen 8 calm pictures of the made game before."""
    if finder is None:
        finder, start = OverlayFinder(wp.LAYOUT_MASKS, known=known), 8
        for n in range(start):
            finder.look(wp.game_cut(wp.made_game((400, 200)), n * wp.PERIOD_NS), anchored=True)
    return [finder.look(wp.game_cut(game, (start + n) * wp.PERIOD_NS), anchored=True) for n, game in enumerate(pictures)]


def names(look):
    return [(over.kind, over.name) for over in look.overlays]


@pytest.fixture(scope="module")
def empty():
    return wp.made_game((400, 200))


@pytest.mark.parametrize("name, at", [("multikill", AT), ("multikill_red", AT), ("multikill", (301, 277)),
                                      ("rune_curse_stage_1", CURSE_AT), ("rune_curse_stage_4", CURSE_AT)])
def test_known_by_look_not_by_place(empty, name, at):
    assert [names(look) for look in seen([banner(empty, at, name=name)] * 7)[1:]] == [[("known", name)]] * 6


def test_banner_that_fades_out_is_no_unknown_window(empty):
    looks = seen([banner(empty)] * 6 + [banner(empty, strength=share) for share in (0.7, 0.45, 0.2)] + [empty] * 4)
    assert {name for look in looks for name in names(look)} == {("known", "multikill")}


@pytest.mark.parametrize("picture, name", [("multikill-5", "multikill"), ("multikill-6-red", "multikill_red"),
                                           ("rune-curse-1", "rune_curse_stage_1")])
def test_real_banner_that_was_not_learned_from_matches(picture, name):
    game = cv2.imread(str(DATA / f"{picture}.png"))
    assert game is not None
    assert [entry.name for entry in KNOWN.entries if entry.place_in(game)] == [name]


def test_changed_text_still_matches(empty):
    game = banner(empty)
    cv2.putText(game, "88", (658, 145), cv2.FONT_HERSHEY_SIMPLEX, 1.7, (190, 190, 190), 9)
    assert names(seen([game] * 3)[-1]) == [("known", "multikill")]


def test_curse_of_another_stage_with_as_many_digits_matches(empty):
    game = banner(empty, CURSE_AT, name="rune_curse_stage_1")
    game[244:262, 596:644] = 30
    cv2.putText(game, "2: 78%", (596, 259), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (250, 130, 190), 1)
    assert names(seen([game] * 3)[-1]) == [("known", "rune_curse_stage_1")]


@pytest.mark.parametrize("w, h, at", [(200, 150, (600, 30)), (200, 150, (850, 40)), (400, 300, (500, 100))],
                         ids=["over", "beside", "half over"])
def test_window_over_or_beside_a_known_one_is_unknown_with_the_old_age(empty, w, h, at):
    both = wp.paste(banner(empty), wp.solid_window(w, h, "dark"), at)
    looks = seen([banner(empty)] * 4 + [both] * 5)
    middle = at[0] + w // 2, at[1] + h // 2
    unknown = [over for over in looks[-1].overlays if over.kind == "unknown"
               and over.box[0] <= middle[0] < over.box[2] and over.box[1] <= middle[1] < over.box[3]]
    assert unknown and (8 + 8) * wp.PERIOD_NS - unknown[0].first_seen_ns >= 0.8 * S


@pytest.mark.parametrize("w, h, at", [(200, 150, (600, 60)), (400, 300, (500, 20)), (767, 597, (300, 20))])
def test_window_under_a_known_one_is_unknown(empty, w, h, at):
    under = banner(wp.paste(empty, wp.solid_window(w, h, "light"), at))
    assert "unknown" in [kind for kind, _ in names(seen([under] * 6)[-1])]


def test_window_that_takes_the_place_of_a_fading_notice_is_unknown_within_two_pictures(empty):
    window = wp.paste(empty, wp.solid_window(336, 144, "dark"), AT)
    looks = seen([banner(empty)] * 4 + [banner(empty, strength=0.5)] + [window] * 6)
    ages = [[n * wp.PERIOD_NS - over.first_seen_ns for over in look.overlays if over.kind == "unknown"]
            for n, look in enumerate(looks[6:], 8 + 6)]
    assert all(ages) and ages[-1][0] >= S


def test_window_that_came_with_a_notice_does_not_take_its_name_while_both_fade_out(empty):
    both = wp.paste(banner(empty), wp.solid_window(300, 200, "dark"), (800, 350))
    looks = seen([both] * 4 + [cv2.addWeighted(both, share, empty, 1 - share, 0) for share in (0.6, 0.3, 0.1)] + [empty] * 3)
    windows = [over for look in looks for over in look.overlays if over.box[3] > 350]
    assert len(windows) > 3 and {over.kind for over in windows} == {"unknown"}


def test_lie_detector_is_never_known(empty):
    """Not even with an entry that looks like it, and no entry of ours does."""
    window = wp.made_lie_detector("warning")
    entry = learn([window] * 3, (0, 0, 448, 395), name="wrong", kind="known", recording="", added="", known=KnownWindows(),
                  never=()).unwrap()
    shown = wp.paste(empty, window, wp.LIE_DETECTOR_AT["warning"])
    assert ("unknown", "lie_detector") in names(seen([shown] * 3, KnownWindows((entry,)))[-1])
    for kind in ("test", "warning"):
        for picture in (wp.made_lie_detector(kind), wp.real_lie_detector(kind)):
            assert picture is None or [entry.name for entry in KNOWN.entries if entry.place_in(picture)] == []


def test_death_entry_sets_death_window(empty):
    window = wp.noise(304, 208, 7)                # whole blocks of the finder
    entry = KnownWindow("death", "death", window, np.ones((208, 304), bool), (0, 0, 304, 208), "", "")
    shown = [wp.paste(empty, window, (528, 288))] * 3
    look, without = seen(shown, KnownWindows((entry,)))[-1], seen(shown)[-1]
    assert (names(look), look.death_window) == ([("death", "death")], True)
    assert (names(without), without.death_window) == ([("unknown", "")], False)


def test_learn_refuses(empty):
    looks = [wp.noise(300, 200, 7)] * 3
    box = (0, 0, 300, 200)
    known = KnownWindows((KnownWindow("old", "known", looks[0], np.ones((200, 300), bool), box, "", ""),))

    def why(games, known=KnownWindows(), never=()):
        return learn(games, box, name="new", kind="known", recording="", added="", known=known, never=never).failure()

    assert "2 pictures" in why(looks[:2])
    assert "px are the same" in why([wp.noise(300, 200, seed) for seed in range(6)])
    assert "one colour" in why([np.full((200, 300, 3), 90, np.uint8)] * 3)
    assert "Lie Detector" in why(looks, never=[wp.paste(empty, looks[0], (700, 300))])
    assert "entry old" in why(looks, known)


def test_broken_file_names_entry_and_refuses_the_start(tmp_path, monkeypatch):
    data = json.loads(DEFAULT_WINDOWS.read_text(encoding="utf-8"))
    path = tmp_path / "windows.json"              # its pictures are not beside it
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(watch, "DEFAULT_WINDOWS", path)
    hud = watch.HudWatch(None, load_layout(DEFAULT_LAYOUT).unwrap(), on_state=lambda _: None, beat=lambda: None,
                         on_error=lambda _: None)
    why = hud.start().failure()
    assert str(path) in why and "entry multikill" in why
