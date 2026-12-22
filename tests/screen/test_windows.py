"""The window finder (B1b). Here: the Lie Detector by its title (2.7 of the spec, last part)."""
from __future__ import annotations

import os
import time

import numpy as np
import pytest
import window_pictures as wp

import src.screen.windows as windows
from src.screen.types import Overlay
from src.screen.windows import OverlayFinder

S = 1_000_000_000
KINDS = ("test", "warning")
SOURCES = ("made", "screenshot")
CAUSE_NS = S                                  # B6a: an unknown overlay of this age ends the run


def lie_detector(source, kind, picture=0):
    if source == "made":
        return wp.made_lie_detector(kind, picture), wp.MADE_TITLE_IN_WINDOW
    window = wp.real_lie_detector(kind, picture)
    if window is None:
        pytest.skip("the third-party screenshots are not on this PC")
    return window, wp.REAL_TITLE_IN_WINDOW[kind]


def title_box(at, inside, origin=(0, 0)):
    x, y = origin[0] + at[0] + inside[0], origin[1] + at[1] + inside[1]
    return x, y, x + wp.TITLE_SIZE[0], y + wp.TITLE_SIZE[1]


def looks(finder, games, start=0, **cut):
    """The overlays of each picture, one every 0.2 s from picture number `start` on."""
    return [finder.look(wp.game_cut(game, (start + n) * wp.PERIOD_NS, **cut), anchored=True).overlays
            for n, game in enumerate(games)]


@pytest.fixture(scope="module")
def empty():
    return wp.made_game((400, 200))


@pytest.fixture(scope="module")
def shown(empty):
    return wp.paste(empty, wp.made_lie_detector("test"), wp.LIE_DETECTOR_AT["test"])


SHOWN_BOX = title_box(wp.LIE_DETECTOR_AT["test"], wp.MADE_TITLE_IN_WINDOW)


@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("camera", ["standing", "walking", "jumping"])
def test_lie_detector_title_while_scrolling_and_in_a_jump(camera, kind, source):
    before, after, at = 3, 4, wp.LIE_DETECTOR_AT[kind]
    finder = OverlayFinder(wp.LAYOUT_MASKS)
    for n, place in enumerate(wp.camera_path(camera, before + after)):
        game, inside = wp.made_game(place), None
        if n >= before:
            window, inside = lie_detector(source, kind, n - before)
            game = wp.paste(game, window, at)
        look = finder.look(wp.game_cut(game, n * wp.PERIOD_NS), anchored=True)
        assert (look.title_active, look.death_window) == (None, False)
        if n <= before:
            assert look.overlays == ()
        else:
            assert look.overlays == (Overlay(title_box(at, inside), before * wp.PERIOD_NS, "unknown", "lie_detector"),)


@pytest.mark.parametrize("dy", [0, 1])
@pytest.mark.parametrize("dx", [0, 1])
@pytest.mark.parametrize("title_rows", [0, 30, 31])
def test_lie_detector_title_at_every_odd_and_even_place(empty, title_rows, dx, dy):
    x, y = wp.LIE_DETECTOR_AT["test"]
    game, origin = wp.paste(empty, wp.made_lie_detector("test"), (x + dx, y + dy)), (443, 197)
    (first, second) = looks(OverlayFinder(), [game, game], origin=origin, title_rows=title_rows)
    assert first == ()
    assert [o.box for o in second] == [title_box((x + dx, y + dy + title_rows), wp.MADE_TITLE_IN_WINDOW, origin)]


@pytest.mark.slow
@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("fade_s", [0.5, 1.0])
def test_lie_detector_title_fading_in(fade_s, kind, source):
    """A cause (an age of 1.0 s) at most 1.5 s after the first picture that shows a change."""
    waits = []
    for phase in (0.02, 0.1, 0.18):           # how long before its first picture the window began to come in
        finder = OverlayFinder()
        for n, place in enumerate(wp.camera_path("walking", 12)):
            game, opened = wp.made_game(place), n - 2
            if opened >= 0:
                game = wp.paste(game, lie_detector(source, kind, opened)[0], wp.LIE_DETECTOR_AT[kind],
                                wp.fade(phase + 0.2 * opened, fade_s))
            now = n * wp.PERIOD_NS
            overlays = finder.look(wp.game_cut(game, now), anchored=True).overlays
            if any(now - o.first_seen_ns >= CAUSE_NS for o in overlays):
                waits.append(round(opened * 0.2, 1))
                break
        else:
            waits.append(float("inf"))
    assert min(waits) >= 0.8                  # 1.0 s after a picture that really shows it, give or take one picture
    assert max(waits) <= 1.5, waits


def test_title_that_faded_in_is_listed_at_once_with_its_older_picture(empty):
    window, at = wp.made_lie_detector("test"), wp.LIE_DETECTOR_AT["test"]
    faint = wp.paste(empty, window, at, 0.25)
    finder = OverlayFinder()
    long = [empty] * (windows.RING + 2)       # the ring's arrays are in use for the second time
    assert set(looks(finder, [*long, faint])) == {()}
    (overlays,) = looks(finder, [wp.paste(empty, window, at)], start=len(long) + 1)
    assert overlays == (Overlay(SHOWN_BOX, len(long) * wp.PERIOD_NS, "unknown", "lie_detector"),)


def test_title_missing_in_one_picture_keeps_its_age(empty, shown):
    seen = looks(OverlayFinder(), [shown, shown, empty, shown, empty, shown])
    title = (Overlay(SHOWN_BOX, 0, "unknown", "lie_detector"),)
    assert seen == [(), title, title, title, title, title]


def test_title_missing_in_its_second_picture_is_listed_in_the_third(empty, shown):
    assert [[o.first_seen_ns for o in s] for s in looks(OverlayFinder(), [shown, empty, shown])] == [[], [], [0]]


def test_two_pictures_without_the_title_end_it(empty, shown):
    seen = looks(OverlayFinder(), [shown, shown, empty, empty, shown, shown])
    assert [[o.first_seen_ns for o in s] for s in seen] == [[], [0], [0], [], [], [4 * wp.PERIOD_NS]]


def test_title_that_moves_is_one_window_with_one_age(empty):
    """The warning gives way to the test, or a window slides in: a new age at each place would delay the cause."""
    window = wp.made_lie_detector("test")
    games = [wp.paste(empty, window, (300, 84 + 37 * n)) for n in range(4)]
    assert [[(o.box[1], o.first_seen_ns) for o in s] for s in looks(OverlayFinder(), games)] == [
        [], [(129, 0)], [(166, 0)], [(203, 0)]]


def test_title_under_a_mask_and_while_not_anchored(empty):
    x1, y1, _, _ = wp.CHAT
    game = wp.paste(empty, wp.made_lie_detector("warning"), (x1, y1))
    finder = OverlayFinder(wp.LAYOUT_MASKS)
    for n in range(2):
        look = finder.look(wp.game_cut(game, n, anchored=False), anchored=False)
    assert [o.box for o in look.overlays] == [title_box((x1, y1), wp.MADE_TITLE_IN_WINDOW)]


def test_no_picture_changes_nothing(empty, shown):
    finder = OverlayFinder()
    looks(finder, [shown, shown])
    for _ in range(3):
        assert finder.look(None, anchored=False) == windows.WindowLook((), None, False)
    # The first picture afterwards is the one without the title that is passed over: only the kept state lists it.
    assert [[o.first_seen_ns for o in s] for s in looks(finder, [empty, shown], start=5)] == [[0], [0]]


def test_flat_pictures_have_no_title():
    """A black or white screen (a change of map) has no contrast; the match must not turn its rounding into a score."""
    title = windows.TitlePicture(windows.LIE_DETECTOR_TITLE)
    rng = np.random.default_rng(1)
    for level in (0, 1, 17, 128, 200, 254):
        flat = np.full((384, 680), level, np.uint8)
        assert title.best(flat).score < 0.6
        assert title.best(flat + rng.integers(0, 2, flat.shape, np.uint8)).score < 0.6


def test_title_with_something_on_it(empty):
    """8 px of it (one letter) under something light, at every place: at a limit of 0.8 half of them were missed."""
    x, y = wp.MADE_TITLE_IN_WINDOW
    for left in range(0, wp.TITLE_SIZE[0] - 7, 2):
        window = wp.made_lie_detector("test")
        window[y:y + wp.TITLE_SIZE[1], x + left:x + left + 8] = 230
        game = wp.paste(empty, window, wp.LIE_DETECTOR_AT["test"])
        assert [o.box for o in looks(OverlayFinder(), [game, game])[1]] == [SHOWN_BOX], left


@pytest.mark.parametrize("cut", [np.s_[:700], np.s_[:, :1200], np.s_[:0]])
def test_picture_of_another_size_raises(shown, cut):
    """Never "no window": HudWatch turns the exception into WATCH_DEAD."""
    with pytest.raises(ValueError, match="1366"):
        OverlayFinder().look(wp.game_cut(shown[cut], 0), anchored=True)


def test_expect_is_only_kept(shown):
    finder = OverlayFinder()
    finder.expect("rune_panel", SHOWN_BOX, 10 * S)
    assert [[o.kind for o in s] for s in looks(finder, [shown, shown])] == [[], ["unknown"]]


@pytest.mark.parametrize("content", [None, b"", b"no picture"])
def test_missing_title_picture_raises_with_its_name(tmp_path, monkeypatch, content):
    path = tmp_path / "lie_detector_title.png"
    if content is not None:
        path.write_bytes(content)
    monkeypatch.setattr(windows, "LIE_DETECTOR_TITLE", path)
    with pytest.raises(ValueError, match="lie_detector_title.png"):
        OverlayFinder()


def test_no_np_ints_in_overlay(shown):
    (overlay,) = looks(OverlayFinder(), [shown, shown])[1]
    assert {type(v) for v in (*overlay.box, overlay.first_seen_ns)} == {int}


@pytest.mark.slow
def test_title_in_the_saved_recordings():
    """Every 50th saved picture; HELIX_ALL_PICTURES=1 takes all 1,507 (minutes; run with -s, it prints the figures).
    None holds the title; both windows are found in each, live and as a recording keeps them."""
    everything = os.environ.get("HELIX_ALL_PICTURES") == "1"
    title = windows.TitlePicture(windows.LIE_DETECTOR_TITLE)
    without, pasted, ms = [], {}, []
    for recording in wp.RECORDINGS:
        for file in wp.saved_files(recording)[::1 if everything else 50]:
            game = wp.saved_game(recording, file)
            if game is None:
                continue
            started = time.perf_counter()
            hit = title.best(windows.half_grey(game))
            ms.append(1000 * (time.perf_counter() - started))
            without.append((hit.score, f"{recording}/{file.name}"))
            for kind in KINDS:
                window, inside = lie_detector("screenshot", kind)
                x, y = wp.LIE_DETECTOR_AT[kind]
                at = (x + len(without) % 2, y + len(without) // 2 % 2)
                live = wp.paste(game, window, at)
                for how, picture in (("live", live), ("jpeg70", wp.jpeg70(live))):
                    hit = title.best(windows.half_grey(picture))
                    assert title.place(hit) == title_box(at, inside)[:2], (file, kind, how)
                    pasted.setdefault((kind, how), []).append(hit.score)
    if not without:
        pytest.skip("the saved recordings are not on this PC")
    print(f"\nwithout the title: {len(without)} pictures, highest {sorted(without, reverse=True)[:4]}")
    print("with it, count and lowest:", {k: (len(v), round(min(v), 3)) for k, v in pasted.items()})
    print(f"grey, half size and four crops: median {np.median(ms):.1f} ms, 95 % {np.percentile(ms, 95):.1f} ms")
    assert max(without)[0] < windows.TITLE_FOUND
    assert min(min(v) for v in pasted.values()) >= windows.TITLE_FOUND
