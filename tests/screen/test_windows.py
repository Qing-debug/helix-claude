"""The window finder (B1b): the Lie Detector by its title (2.7 of the spec, last part), and windows of any look by what
the world does around them (2.2 to 2.5)."""
from __future__ import annotations

import os
import time

import cv2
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


def titles(overlays):
    return tuple(o for o in overlays if o.name == "lie_detector")


def looks(finder, games, start=0, **cut):
    """The titles found in each picture, one every 0.2 s from picture number `start` on."""
    return [titles(finder.look(wp.game_cut(game, (start + n) * wp.PERIOD_NS, **cut), anchored=True).overlays)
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
            assert titles(look.overlays) == ()
        else:
            assert titles(look.overlays) == (Overlay(title_box(at, inside), before * wp.PERIOD_NS, "unknown", "lie_detector"),)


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
            overlays = titles(finder.look(wp.game_cut(game, now), anchored=True).overlays)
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
    look = [finder.look(wp.game_cut(game, n, anchored=False), anchored=False) for n in range(2)][-1]
    assert [o.box for o in titles(look.overlays)] == [title_box((x1, y1), wp.MADE_TITLE_IN_WINDOW)]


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


@pytest.mark.slow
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


def test_title_overlay_is_never_the_rune_panel(shown):
    """Also not when it lies in the panel's area and stood there at the call."""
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


# --- windows of any look (2.2 to 2.5) ---------------------------------------------------------------------------------

SMALL, MIDDLE, BIG = (200, 150), (400, 300), (767, 597)
AT = {SMALL: (640, 330), MIDDLE: (480, 210), BIG: (300, 84)}


def box_of(size, at=None):
    x, y = at or AT[size]
    return x, y, x + size[0], y + size[1]


def film(cameras, window=None, at=None, opens=0, closes=None, fade_s=0.0, **world):
    """The made pictures along `cameras`, with the window in those from number `opens` up to `closes`."""
    for n, camera in enumerate(cameras):
        game = wp.made_game(camera, **world)
        if window is not None and n >= opens and (closes is None or n < closes):
            game = wp.paste(game, window, at or AT[window.shape[1::-1]], wp.fade(0.2 * (n - opens) + 0.1, fade_s))
        yield game


def windows_seen(finder, games, start=0):
    """The overlays without a name in each picture, one every 0.2 s."""
    return [[o for o in finder.look(wp.game_cut(game, (start + n) * wp.PERIOD_NS), anchored=True).overlays if not o.name]
            for n, game in enumerate(games)]


def is_window(overlay, box, beyond=48):
    """It lies on the window and has about its size: a core that is 80 % full can reach three blocks beyond it, where a
    scroll uncovers something beside the window."""
    return all(abs(a - b) <= beyond for a, b in zip(overlay.box, box))


def ages(seen, box, start=0):
    """Per picture how old the window at `box` is, in pictures; None = not listed."""
    out = []
    for n, overlays in enumerate(seen, start):
        found = [o for o in overlays if is_window(o, box)]
        assert len(found) == len(overlays) <= 1, (n, box, overlays)
        out.append((n * wp.PERIOD_NS - found[0].first_seen_ns) // wp.PERIOD_NS if found else None)
    return out


def cause_after(seen, box, opens):
    """Seconds from the opening to the first picture in which the window is 1.0 s old."""
    for n in range(opens, len(seen)):
        if any(is_window(o, box) and n * wp.PERIOD_NS - o.first_seen_ns >= CAUSE_NS for o in seen[n]):
            return round(0.2 * (n - opens), 1)
    return float("inf")


@pytest.mark.slow
@pytest.mark.parametrize("size", [SMALL, MIDDLE])
def test_window_opened_in_a_jump_is_found_at_next_scroll(size):
    """Rule 2 of 2.4: nothing known lies under it, but it stands while the world moves. Its age is that of its blocks."""
    cameras = wp.route(("stand", 4), ("jump", 1), ("stand", 8), ("right", 4))
    seen = windows_seen(OverlayFinder(), film(cameras, wp.noise(size[0], size[1], 1), opens=4))
    assert ages(seen, box_of(size)) == [None] * 13 + [9, 10, 11, 12]


@pytest.mark.slow
@pytest.mark.parametrize("size", [SMALL, MIDDLE])
def test_window_opened_in_a_jump_is_found_when_the_camera_moves_slowly(size):
    """No step is as long as 16 px, as in most of Hong's farming, and the camera stops again before the window itself is
    taken for the world: what counts is the way since it came."""
    cameras = wp.route(("stand", 3), ("jump", 1))
    x, y = cameras[-1]
    cameras += [(x + way, y) for way in (10, 18, 28, 38, 38, 38, 38)]
    seen = windows_seen(OverlayFinder(), film(cameras, wp.noise(size[0], size[1], 1), opens=3))
    assert cause_after(seen, box_of(size), 3) <= 1.5


@pytest.mark.parametrize("look", ["light", "dark"])
@pytest.mark.parametrize("size", [SMALL, MIDDLE, BIG])
def test_window_listed_in_second_picture_with_first_pictures_time(size, look):
    seen = windows_seen(OverlayFinder(), film(wp.route(("stand", 9)), wp.solid_window(size[0], size[1], look), opens=3))
    assert ages(seen, box_of(size)) == [None] * 4 + [1, 2, 3, 4, 5]


@pytest.mark.parametrize("before_the_hole", [False, True])
def test_guard_pair_after_a_hole(before_the_hole):
    """A rune burst takes seconds without a picture. The window is as old as the first picture that shows it."""
    empty, shown = film([(400, 200)] * 2, wp.solid_window(*MIDDLE, "light"), opens=1)
    finder = OverlayFinder()
    first = windows_seen(finder, [empty, empty, shown if before_the_hole else empty])
    second = windows_seen(finder, [shown, shown], start=20)
    assert first == [[], [], []]
    assert ages(second, box_of(MIDDLE), start=20) == ([18, 19] if before_the_hole else [None, 1])


@pytest.mark.slow
@pytest.mark.parametrize("look", ["light", "dark"])
@pytest.mark.parametrize("size", [SMALL, MIDDLE, BIG])
@pytest.mark.parametrize("fade_s", [0.5, 1.0])
def test_fade_half_and_one_second(fade_s, size, look):
    """With `BIG`: test_big_window_with_a_still_camera of the spec, coming in slowly."""
    seen = windows_seen(OverlayFinder(), film(wp.route(("stand", 12)), wp.solid_window(size[0], size[1], look), opens=3,
                                              fade_s=fade_s))
    assert cause_after(seen, box_of(size), 3) <= 1.5


def test_low_contrast_fade():
    """A pane that darkens the place by 45 levels in 1.0 s: no pair of pictures differs, so nothing is ever new."""
    empty = wp.made_game((400, 200))
    x1, y1, x2, y2 = box_of(MIDDLE)
    pane = np.clip(empty[y1:y2, x1:x2].astype(int) - 45, 0, 255).astype(np.uint8)
    seen = windows_seen(OverlayFinder(), film(wp.route(("stand", 12)), pane, AT[MIDDLE], opens=3, fade_s=1.0))
    assert cause_after(seen, box_of(MIDDLE), 3) <= 1.5


@pytest.mark.slow
@pytest.mark.parametrize("pictures", [3, 6])
def test_jump_after_a_fade_keeps_the_window(pictures):
    """The jump takes the memory of every place but one under an overlay that is listed, and one that fades in is listed
    in its third picture."""
    opens = 4
    jump = opens + pictures
    cameras = wp.route(("stand", jump), ("jump", 1), ("stand", 8))
    window = wp.solid_window(*MIDDLE, "dark")
    without = OverlayFinder()
    windows_seen(without, film(cameras[:jump + 1]))
    assert without.undecided(box_of(MIDDLE))
    seen = windows_seen(OverlayFinder(), film(cameras, window, opens=opens, fade_s=1.0))
    assert cause_after(seen, box_of(MIDDLE), opens) <= 1.5


@pytest.mark.slow
def test_listed_window_keeps_its_size_when_the_place_loses_its_memory():
    """A jump takes the memory of the places around it and a scroll brings those under the window, here one of 30 px and
    back, too short for rule 2 to see that it stands."""
    cameras = wp.route(("stand", 4)) + [(400 + wp.ELSEWHERE + x, 200) for x in (0, 10, 20, 30, 20, 10, 0, 10, 20, 30)]
    seen = windows_seen(OverlayFinder(), film(cameras, wp.solid_window(*MIDDLE, "light"), opens=2))
    assert ages(seen, box_of(MIDDLE)) == [None] * 3 + list(range(1, 12))
    assert all(abs(a - b) <= 16 for overlays in seen[5:] for a, b in zip(overlays[0].box, box_of(MIDDLE)))


@pytest.mark.parametrize("size", [SMALL, MIDDLE])
def test_copy_of_the_same_picture(size):
    cameras = wp.route(("stand", 9))
    window = wp.copied_window(wp.made_game(cameras[0]), box_of(size, (220, 350)))
    seen = windows_seen(OverlayFinder(), film(cameras, window, opens=3))
    assert ages(seen, box_of(size)) == [None] * 4 + [1, 2, 3, 4, 5]


@pytest.mark.slow
@pytest.mark.parametrize("size", [SMALL, MIDDLE, BIG])
@pytest.mark.parametrize("fade_s", [0.0, 0.5, 1.0])
def test_window_while_scrolling(fade_s, size):
    cameras = wp.route(("stand", 3), ("right", 12))
    without = OverlayFinder()
    for n, game in enumerate(film(cameras)):
        windows_seen(without, [game], start=n)
        assert not without.undecided(box_of(size)), n
    seen = windows_seen(OverlayFinder(), film(cameras, wp.solid_window(size[0], size[1], "light"), opens=6, fade_s=fade_s))
    assert cause_after(seen, box_of(size), 6) <= 1.5


@pytest.mark.slow
def test_jump_picture_is_not_remembered():
    """A cloud hangs over the place in the picture of the jump only: what is there afterwards is no window."""
    cameras = wp.route(("stand", 3), ("jump", 1), ("stand", 9), ("right", 6))
    seen = windows_seen(OverlayFinder(), film(cameras, wp.noise(*MIDDLE, 1), opens=3, closes=4))
    assert seen == [[]] * len(cameras)


def test_memory_waits_after_a_poor_scroll():
    finder, unsure = OverlayFinder(), []
    for n, camera in enumerate(wp.route(("stand", 3), ("right", 1), ("stand", 8))):
        game = wp.made_game(camera)
        windows_seen(finder, [wp.scattered(game, 1) if n == 3 else game], start=n)
        unsure.append(finder.undecided(box_of(MIDDLE)))
    assert unsure == [False] * 3 + [True] * 5 + [False] * 4


def test_the_same_patches_with_a_still_camera_take_no_memory():
    """Else a big window would make the finder forget what it covers."""
    empty = wp.made_game((400, 200))
    finder = OverlayFinder()
    for n, game in enumerate([empty, wp.scattered(empty, 1), empty, empty]):
        assert windows_seen(finder, [game], start=n) == [[]]
        assert not finder.undecided(box_of(MIDDLE))


@pytest.mark.parametrize("look", ["light", "dark"])
def test_big_window_with_a_still_camera(look):
    """It fills the shares of the jump rule by itself. What lay under it is still known when it closes."""
    seen = windows_seen(finder := OverlayFinder(), film(wp.route(("stand", 12)), wp.solid_window(*BIG, look), opens=3,
                                                        closes=9))
    assert ages(seen, box_of(BIG)) == [None] * 4 + [1, 2, 3, 4, 5] + [None] * 3
    assert not finder.undecided(box_of(BIG))


@pytest.mark.slow
def test_real_jump_is_not_a_window():
    cameras = wp.route(("stand", 4), ("jump", 1), ("stand", 8), ("right", 6), ("jump", 1), ("right", 8))
    assert windows_seen(OverlayFinder(), film(cameras)) == [[]] * len(cameras)


def test_undecided_after_a_jump_and_without_a_memory():
    finder, box, unsure = OverlayFinder(), box_of(MIDDLE), []
    assert finder.undecided(box)              # no picture yet
    for n, game in enumerate(film(wp.route(("stand", 3), ("jump", 1), ("stand", 7)))):
        finder.look(wp.game_cut(game, n * wp.PERIOD_NS, origin=(3000, 100), title_rows=31), anchored=True)
        unsure.append(finder.undecided((box[0] + 3000, box[1] + 131, box[2] + 3000, box[3] + 131)))
    assert unsure == [False] * 3 + [True] * 5 + [False] * 3
    assert finder.undecided(box)              # beside the game: nothing is known there


def test_undecided_where_a_scroll_brings_in_what_nobody_saw():
    finder = OverlayFinder()
    windows_seen(finder, film(wp.route(("stand", 2), ("right", 1))))
    assert not finder.undecided(box_of(MIDDLE))
    assert finder._search.known[20, 60] and not finder._search.unclear


def test_window_beside_a_moving_monster_is_found():
    """The monster walks along the window's side and partly over it."""
    games = []
    for n, game in enumerate(film(wp.route(("stand", 14)), wp.solid_window(*SMALL, "light"), opens=3)):
        games.append(wp.paste(game, wp.noise(80, 70, n % 2), (AT[SMALL][0] + 180, 200 + 20 * n)))
    seen = windows_seen(OverlayFinder(), games)
    first = [min((o.first_seen_ns for o in overlays), default=None) for overlays in seen]
    assert first[:4] == [None] * 4 and set(first[5:]) == {3 * wp.PERIOD_NS}


def test_moving_inside_still_frame():
    games = []
    for n, game in enumerate(film(wp.route(("stand", 12)), wp.solid_window(*MIDDLE, "light"), opens=3)):
        x, y = AT[MIDDLE]
        games.append(game if n < 3 else wp.paste(game, wp.noise(MIDDLE[0] - 64, MIDDLE[1] - 64, n), (x + 32, y + 32)))
    seen = windows_seen(OverlayFinder(), games)
    assert ages(seen, box_of(MIDDLE)) == [None] * 4 + [1, 2, 3, 4, 5, 6, 7, 8]


def test_frame_is_the_largest_box_by_its_definition():
    """The search leaves out most pairs of columns; the answer is that of a look at every box, the first of equal ones."""
    def by_definition(blocks):
        best, found = 0, None
        for y1, y2, x1, x2 in ((y1, y2, x1, x2) for y1 in range(14) for y2 in range(y1 + windows.FRAME_H, 15)
                               for x1 in range(18) for x2 in range(x1 + windows.FRAME_W, 19)):
            box = blocks[y1:y2, x1:x2]
            sides = (box[0], box[-1], box[:, 0], box[:, -1])
            ring = int(box.sum()) - int(box[1:-1, 1:-1].sum())
            if (all(side.sum() >= windows.FRAME_SIDE * len(side) for side in sides)
                    and ring >= windows.FRAME_FULL * (2 * (y2 - y1 + x2 - x1) - 4) and box.size > best):
                best, found = box.size, (x1, y1, x2, y2)
        return found

    made, found = np.random.default_rng(1), []
    for n in range(60):
        blocks = made.random((14, 18)) < (0.3, 0.6, 0.8)[n % 3]
        found.append(by_definition(blocks))
        assert windows._frame(blocks) == found[-1]
    assert None in found and len(set(found)) > 10


def test_look_changes_age_stays():
    """Every page of a window that is leafed through at 0.4 s."""
    pages = [wp.solid_window(*MIDDLE, "light"), wp.noise(*MIDDLE, 1), wp.solid_window(*MIDDLE, "dark"),
             wp.noise(*MIDDLE, 2), wp.noise(*MIDDLE, 3)]          # the last two come in pictures 6 and 7 after the first
    empty = wp.made_game((400, 200))
    games = [empty] * 3 + [wp.paste(empty, pages[n], AT[MIDDLE]) for n in (0, 0, 1, 1, 2, 2, 3, 4, 4)]
    assert ages(windows_seen(OverlayFinder(), games), box_of(MIDDLE)) == [None] * 4 + [1, 2, 3, 4, 5, 6, 7, 8]


def test_window_that_closes_leaves_at_once_and_one_without_a_region_after_three_pictures():
    empty = wp.made_game((400, 200))
    window = wp.paste(empty, wp.solid_window(*MIDDLE, "light"), AT[MIDDLE])
    flicker = [wp.paste(empty, wp.noise(*MIDDLE, n), AT[MIDDLE]) for n in range(5)]
    assert ages(windows_seen(OverlayFinder(), [empty, window, window, empty, empty]), box_of(MIDDLE)) == [
        None, None, 1, None, None]
    assert ages(windows_seen(OverlayFinder(), [empty, window, window, *flicker]), box_of(MIDDLE)) == [
        None, None, 1, 2, 3, 4, None, None]


@pytest.mark.parametrize("stays", [3, 10])
@pytest.mark.parametrize("opens", [20, 40])
def test_window_that_closes_under_drifting_clouds_leaves_no_window(opens, stays):
    """Where clouds have drifted on since the memory was taken, what the window gives free differs from the memory."""
    empty = wp.made_game((400, 200)) // 2
    window = wp.solid_window(*MIDDLE, "light")
    games = [wp.fog(empty, n, share=0.5) for n in range(opens + stays + 20)]
    games = [wp.paste(game, window, AT[MIDDLE]) if opens <= n < opens + stays else game for n, game in enumerate(games)]
    seen = windows_seen(OverlayFinder(), games)
    assert any(seen[opens:opens + stays])
    assert seen[opens + stays + 4:] == [[]] * 16


@pytest.mark.parametrize("window, share, px, missing", [
    (None, 0.4, 8, 6), (None, 0.4, 10, 10), (wp.solid_window(*MIDDLE, "dark"), 0.2, 8, 6),
    (wp.solid_window(200, 150, "dark"), 0.4, 10, 10)])
def test_clouds_that_drift_on_in_a_hole_are_no_window_and_a_window_that_opens_in_it_is(window, share, px, missing):
    """No picture for 1.4 s, as while a rune is solved, or for 2.2 s."""
    grain = cv2.GaussianBlur(wp.noise(wp.GAME_W, wp.GAME_H, 3), (0, 0), 5)      # a world with a pattern everywhere
    empty = np.clip(90 + 4.0 * (grain - grain.mean()), 0, 255).astype(np.uint8)
    games = [wp.fog(empty, n, px_per_picture=px, share=share) for n in (*range(8), *range(8 + missing, 22 + missing))]
    if window is not None:
        games[8:] = [wp.paste(game, window, AT[MIDDLE]) for game in games[8:]]
    finder, seen = OverlayFinder(), []
    for n, game in enumerate(games):
        at = n if n < 8 else n + missing
        seen.append([o.kind for o in finder.look(wp.game_cut(game, at * wp.PERIOD_NS), anchored=True).overlays])
    assert seen[10:] == ([[]] * 12 if window is None else [["unknown"]] * 12)


@pytest.mark.parametrize("window, clouds, colour, strength", [
    (wp.solid_window(767, 597, "dark"), 0.2, None, 1), (wp.solid_window(400, 300, "dark"), 0, 60, 1),
    (wp.noise(400, 300, 1), 0, 127, 0.4)])
def test_window_that_opens_in_a_hole_is_found(window, clouds, colour, strength):
    """A big one while the clouds drift on beside it: no jump. And one over a place of one colour, which has no pattern,
    solid or see-through and as bright as the place."""
    grain = cv2.GaussianBlur(wp.noise(wp.GAME_W, wp.GAME_H, 3), (0, 0), 5)
    empty = np.clip(90 + 4.0 * (grain - grain.mean()), 0, 255).astype(np.uint8)
    if colour is not None:
        empty[60:700, 200:1300] = colour
    games = [wp.fog(empty, n, px_per_picture=10, share=clouds) for n in (*range(8), *range(14, 22))]
    games[8:] = [wp.paste(game, window, (300, 85), strength) for game in games[8:]]
    finder = OverlayFinder()
    seen = [finder.look(wp.game_cut(game, (n if n < 8 else n + 6) * wp.PERIOD_NS), anchored=True).overlays
            for n, game in enumerate(games)]
    box = (300, 85, 300 + window.shape[1], 85 + window.shape[0])
    # Clouds that touch it can make its box one block wider than `is_window` allows.
    assert all(any(is_window(o, box, 64) for o in overlays) for overlays in seen[10:])


def as_before(game, before, box):
    """One block in 36 of the box looks by chance as the place did, so no square of 8 x 8 blocks is new without a gap."""
    x1, y1, x2, y2 = box
    for top in range(y1 // 16 * 16 + 48, y2 - 16, 96):
        for left in range(x1 // 16 * 16 + 48, x2 - 16, 96):
            game[top:top + 16, left:left + 16] = before[top:top + 16, left:left + 16]


def seen_after_a_hole(before, games):
    """The finder, and the overlays of `games`, which come 1.4 s after `before`."""
    finder = OverlayFinder(wp.LAYOUT_MASKS)
    for n in range(8):
        finder.look(wp.game_cut(before, n * wp.PERIOD_NS), anchored=True)
    for n, game in enumerate(games, 14):
        yield finder, finder.look(wp.game_cut(game, n * wp.PERIOD_NS), anchored=True).overlays


@pytest.mark.parametrize("beside", [False, True])
def test_big_window_with_a_few_blocks_as_before_is_found_after_a_hole(beside):
    """It changes half of the picture by itself: no tatters. Nor is it a jump when something else touches it on both sides
    in the first picture, so that its box does not explain all."""
    grain = cv2.GaussianBlur(wp.noise(wp.GAME_W, wp.GAME_H, 3), (0, 0), 5)
    empty = np.clip(90 + 4.0 * (grain - grain.mean()), 0, 255).astype(np.uint8)
    x, y, x2, y2 = box = (304, 80, 1071, 677)
    opened = wp.paste(empty, wp.solid_window(767, 597, "dark"), (x, y))
    as_before(opened, empty, box)
    games = [opened.copy() for _ in range(8)]
    if beside:
        games[0][450:700, :x] = games[0][y:250, x2:] = 200
    seen = []
    for finder, overlays in seen_after_a_hole(empty, games):
        seen.append(overlays)
        assert finder.undecided(box) == (beside and len(seen) == 1)
    assert all(any(is_window(o, box) for o in overlays) for overlays in seen[2:])


def test_window_that_opens_in_a_hole_while_the_camera_moved_is_found():
    """Beside it much looks new in the first picture, but for a block here and there: the scroll is not poor."""
    grain = cv2.GaussianBlur(wp.noise(wp.GAME_W + 60, wp.GAME_H, 3), (0, 0), 5)
    world = np.clip(90 + 4.0 * (grain - grain.mean()), 0, 255).astype(np.uint8)
    before, after = world[:, 60:], world[:, :-60]
    first = after.copy()
    for box in ((0, 250, 420, 700), (940, 60, 1360, 700)):
        first[box[1]:box[3], box[0]:box[2]] = 200
        as_before(first, after, box)
    games = [wp.paste(game, wp.solid_window(*MIDDLE, "dark"), (480, 200)) for game in (first, *[after] * 7)]
    seen = [overlays for _, overlays in seen_after_a_hole(before, games)]
    assert all(any(is_window(o, (480, 200, 480 + MIDDLE[0], 200 + MIDDLE[1])) for o in overlays) for overlays in seen[2:])


def test_busy_chat_under_something_new_is_no_window():
    """A strip above the chat comes and stays; the chat's lines go on changing. The strip alone is too low for a window."""
    (x1, y1, x2, y2), letters = wp.CHAT, np.random.default_rng(5)
    chats = [cv2.resize(np.where(letters.random(((y2 - y1) // 4, (x2 - x1) // 4, 1)) < 0.5, 200, 40).astype(np.uint8).repeat(3, 2),
                        (x2 - x1, y2 - y1), interpolation=cv2.INTER_NEAREST) for _ in range(7)]
    empty = wp.paste(wp.made_game((400, 200)), chats[-1], (x1, y1))
    strip = wp.paste(empty, wp.solid_window(x2 - x1, 48, "light"), (x1, y1 - 48))
    games = [empty] * 3 + [wp.paste(strip, chats[n // 2], (x1, y1)) for n in range(12)]
    seen = windows_seen(OverlayFinder(wp.LAYOUT_MASKS), games)
    assert all(n - o.first_seen_ns // wp.PERIOD_NS < 5 for n, overlays in enumerate(seen) for o in overlays)


def test_two_windows_that_grow_together_keep_the_older_time():
    empty = wp.made_game((400, 200))
    left = wp.paste(empty, wp.solid_window(*SMALL, "light"), (400, 300))
    both = wp.paste(left, wp.solid_window(*SMALL, "dark"), (700, 300))
    joined = wp.paste(both, wp.solid_window(100, 150, "light"), (600, 300))
    seen = windows_seen(OverlayFinder(), [empty, left, left, both, both, joined, joined])
    assert [sorted(o.first_seen_ns // wp.PERIOD_NS for o in overlays) for overlays in seen] == [
        [], [], [1], [1], [1, 3], [1, 3], [1]]


def test_effect_that_ends_leaves_no_overlay():
    """A skill effect that changes in every picture, and one that shows in a single picture."""
    empty = wp.made_game((400, 200))
    effects = [wp.paste(empty, wp.noise(*MIDDLE, n), AT[MIDDLE]) for n in range(4)]
    assert windows_seen(OverlayFinder(), [empty, *effects, empty, empty, effects[0], empty, empty]) == [[]] * 10


@pytest.mark.slow
def test_effect_ending_during_a_scroll():
    cameras = wp.route(("stand", 3), ("right", 12), ("stand", 4))
    games = [game if not 4 <= n < 8 else wp.paste(game, wp.noise(*MIDDLE, n), AT[MIDDLE])
             for n, game in enumerate(film(cameras))]
    assert windows_seen(OverlayFinder(), games) == [[]] * len(cameras)


def test_effect_above_the_bars_does_not_reach_them():
    """Block rows 36 to 43, nothing in row 44: a core may have one empty row, the box may not (B1a, `HudWatch.step`)."""
    effect = wp.noise(208, 128, 1)
    (overlay,) = windows_seen(OverlayFinder(), film(wp.route(("stand", 4)), effect, (592, 576), opens=2))[3]
    assert overlay.box == (592, 576, 800, 704)


@pytest.mark.slow
def test_camera_stop_is_no_window():
    cameras = wp.route(("stand", 2), ("right", 6), ("stand", 7), ("left", 9), ("stand", 7))
    assert windows_seen(OverlayFinder(), film(cameras)) == [[]] * len(cameras)


@pytest.mark.parametrize("step", (3, 9, 17, 33))
def test_camera_steps_of_odd_px_are_followed(step):
    """The search works at half size, where a step of an odd number of px lies between two of its px. The scenery has
    edges of full strength every 8 px, as the game's has; the made world's small patches are too faint to show it."""
    cells = np.random.default_rng(6).integers(40, 220, (96, 190, 3), np.uint8)
    scenery = cv2.resize(cells, None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST)
    finder = OverlayFinder()
    for n, x in enumerate((0, 0, 0, step, 2 * step, 3 * step)):
        assert windows_seen(finder, [scenery[:, x:x + wp.GAME_W]], start=n) == [[]]
        assert not finder.undecided(box_of(MIDDLE)), n


def test_camera_that_stops_slowly_is_followed_to_the_last_step():
    """A step nobody explained looks like many new things in front of a standing camera (picture 00245 of
    `wild_boar_land`: 4 px)."""
    finder, x = OverlayFinder(), 400
    for n, step in enumerate((0, 0, 32, 32, 16, 8, 4, 2, 0, 0)):
        x += step
        assert windows_seen(finder, film([(x, 200)]), start=n) == [[]]
        assert not finder.undecided(box_of(MIDDLE)), step


@pytest.mark.slow
@pytest.mark.parametrize("way", ["right", "left"])
def test_uncovered_fixed_sky_is_no_window(way):
    """The ground gives the sky free piece by piece, and covers it again."""
    cameras = wp.route(("stand", 3), (way, 12), ("stand", 7), (("left" if way == "right" else "right"), 12), ("stand", 3),
                       start=(700, 200))
    assert windows_seen(OverlayFinder(), film(cameras, cliff=1500)) == [[]] * len(cameras)


def test_fixed_sky_known_for_long_is_no_window_after_a_poor_scroll():
    """Rule 3 of 2.4 (picture 00409 of `wild_boar_land`): the sky stands, but its memory moves with the world."""
    here, away = (700, 200), (wp.ELSEWHERE, 200)
    cameras = [here] * 3 + [away] * 3 + [here] * 9 + [(732, 200)] * 8
    games = [wp.scattered(game, 1, columns=(192, 768)) if n == 15 else game
             for n, game in enumerate(film(cameras, cliff=1500))]
    assert windows_seen(OverlayFinder(), games) == [[]] * len(cameras)


def test_window_opened_just_before_a_poor_scroll_is_found():
    cameras = wp.route(("stand", 4), ("right", 1), ("stand", 7))
    games = [wp.scattered(game, 1, columns=(0, 470)) if n == 4 else game
             for n, game in enumerate(film(cameras, wp.solid_window(*MIDDLE, "light"), opens=3))]
    assert cause_after(windows_seen(OverlayFinder(), games), box_of(MIDDLE), 3) <= 1.5


@pytest.mark.slow
def test_slow_fog():
    empty = wp.made_game((400, 200))
    assert windows_seen(OverlayFinder(), [wp.fog(empty, n) for n in range(40)]) == [[]] * 40


@pytest.mark.slow
def test_thick_clouds_that_drift_are_no_window():
    """Wild Pig Land, where she stands before a dark rock: each block gets brighter as fast as under a window that fades
    in, but the cloud never comes to rest."""
    empty = wp.made_game((400, 200)) // 2
    games = [wp.fog(empty, n, share=0.5) for n in range(60)]
    assert windows_seen(OverlayFinder(), games) == [[]] * 60


@pytest.mark.slow
def test_effect_that_leaves_the_hud_free_again_lists_no_hud():
    """The scroll has carried the world's memory under a part of the HUD that no mask covers, as the minimap is: when a
    skill effect gives it free again, it is something new that stands still and differs from that memory."""
    panel, effect = wp.solid_window(240, 180, "dark"), wp.noise(420, 330, 3)
    games = [wp.paste(game, panel, (400, 100)) for game in film(wp.route(("stand", 4), ("right", 8), ("stand", 12)))]
    games[14] = wp.paste(games[14], effect, (330, 40))
    assert windows_seen(OverlayFinder(), games) == [[]] * len(games)


@pytest.mark.slow
def test_resting_monster():
    """It walks in, rests for 4 s and walks on. After 3 s it belongs to the world: the place is known again."""
    empty, monster = wp.made_game((400, 200)), wp.noise(120, 100, 1)
    places = [1000 - 40 * n for n in range(6)] + [800] * 20 + [800 - 40 * n for n in range(6)]
    games = [empty] * 2 + [wp.paste(empty, monster, (x, 400)) for x in places]
    finder = OverlayFinder()
    assert windows_seen(finder, games[:25]) == [[]] * 25
    here = np.s_[26:30, 51:56]
    assert windows._same(games[24][::2, ::2, 0], games[24][::2, ::2, 0])[here].all()
    assert windows._same(finder._search._memory, windows.half_grey(games[24]))[here].all()
    assert windows_seen(finder, games[25:], start=25) == [[]] * (len(games) - 25)


def test_start_window_is_not_listed():
    """Nothing tells it from the world (2.5, rule 7): the look before the start covers it."""
    cameras = wp.route(("stand", 4), ("right", 6), ("stand", 2))
    seen = windows_seen(OverlayFinder(), film(cameras, wp.solid_window(*MIDDLE, "light"), opens=0))
    assert seen == [[]] * len(cameras)


def test_finder_that_starts_under_a_window_over_the_minimap():
    """The minimap that the closing window gives free stands still while the world moves, as a window does. A window that
    opens later is still found."""
    minimap, inventory, late = wp.noise(224, 160, 3), wp.solid_window(*MIDDLE, "dark"), wp.solid_window(*MIDDLE, "light")
    finder, seen, opens = OverlayFinder(), [], 14
    for n, camera in enumerate(wp.route(("stand", 8), ("right", 4), ("stand", 10))):
        game = wp.paste(wp.made_game(camera), minimap, (0, 32))
        if n < 4:
            game = wp.paste(game, inventory, (0, 16))
        if n >= opens:
            game = wp.paste(game, late, AT[MIDDLE])
        look = finder.look(wp.game_cut(game, n * wp.PERIOD_NS), anchored=n >= 4)
        seen.append([o for o in look.overlays if not o.name])
    assert seen[:opens] == [[]] * opens
    assert cause_after(seen, box_of(MIDDLE), opens) <= 1.2


@pytest.mark.parametrize("at", [(60, 603), (980, 618), (1166, 0), (40, 350), (0, 0)],
                         ids=["chat", "quickslots", "buffs", "gauges", "minimap"])
def test_window_over_each_mask_and_over_the_minimap(at):
    """The camera has moved before: the memory of what lies under a mask has not moved with the world."""
    opens = 8
    cameras = wp.route(("stand", 2), ("right", 4), ("stand", 10))
    seen = windows_seen(OverlayFinder(wp.LAYOUT_MASKS), film(cameras, wp.solid_window(*SMALL, "light"), at, opens=opens))
    assert seen[:opens] == [[]] * opens
    assert cause_after(seen, box_of(SMALL, at), opens) <= 1.2


def test_what_changes_under_a_mask_alone_is_no_window():
    """All gauges change at once: as large as a window, but nothing of it lies outside the mask."""
    x1, y1, x2, y2 = wp.GAUGES
    window = wp.solid_window(x2 - x1, y2 - y1, "light")
    seen = windows_seen(OverlayFinder(wp.LAYOUT_MASKS), film(wp.route(("stand", 8)), window, (x1, y1), opens=3))
    assert seen == [[]] * 8


# --- the rune panel (2.8) ---------------------------------------------------------------------------------------------

ARROWS = (483, 204, 883, 298)                 # the box of the panel model
PANEL_AT, PANEL = (391, 118), wp.solid_window(585, 170, "dark")        # the drawn panel, in the area round it


def kinds_seen(pictures, call_at, until_s=12.0, seconds=None, box=ARROWS):
    """The kinds listed in each picture; the call comes just before picture number `call_at`. `seconds` gives the stamps."""
    finder, out = OverlayFinder(wp.LAYOUT_MASKS), []
    for n, game in enumerate(pictures):
        t_ns = n * wp.PERIOD_NS if seconds is None else round(seconds[n] * S)
        if n == call_at:
            finder.expect("rune_panel", box, t_ns + round(until_s * S))
        out.append([o.kind for o in finder.look(wp.game_cut(game, t_ns), anchored=True).overlays])
    return out


@pytest.mark.parametrize("at, opens, kind", [
    (PANEL_AT, 4, "rune_panel"),              # it stood there when the solver called
    (PANEL_AT, 9, "unknown"),                 # opened 0.8 s after the call
    ((700, 118), 4, "unknown"),               # reaches out of the area
])
def test_expect_in_area_and_too_late(at, opens, kind):
    seen = kinds_seen(film(wp.route(("stand", 14)), PANEL, at, opens=opens), call_at=5)
    assert seen[opens + 1:] == [[kind]] * (13 - opens)


def test_panel_is_unknown_with_its_old_age_when_the_time_is_over():
    seen = kinds_seen(film(wp.route(("stand", 12)), PANEL, PANEL_AT, opens=3), call_at=4, until_s=1.0)
    assert seen[4:] == [["rune_panel"]] * 6 + [["unknown"]] * 2


@pytest.mark.parametrize("before_the_hole, kind", [(0, "rune_panel"), (2, "rune_panel"), (4, "unknown")])
def test_panel_first_seen_after_a_burst(before_the_hole, kind):
    """The call, `before_the_hole` pictures more, then no picture for 1.2 s: the panel is first seen after that."""
    call_at = 4
    opens = call_at + 1 + before_the_hole
    seconds = [0.2 * n if n < opens else 0.2 * n + 1.0 for n in range(opens + 5)]
    seen = kinds_seen(film(wp.route(("stand", opens + 5)), PANEL, PANEL_AT, opens=opens), call_at, seconds=seconds)
    assert seen[opens + 1:] == [[kind]] * 4


def test_panel_listed_again_after_5_s_is_the_panel():
    """Something moves behind it for 5 s, so it falls off the list; when it comes back it is young."""
    calm, behind = 6, 25
    pictures = list(film(wp.route(("stand", calm + behind + 6)), PANEL, PANEL_AT, opens=3))
    x, y = PANEL_AT
    for n in range(calm, calm + behind):
        moving = wp.noise(PANEL.shape[1], PANEL.shape[0], n)
        pictures[n][y:y + PANEL.shape[0], x:x + PANEL.shape[1]] = (0.4 * PANEL + 0.6 * moving).astype(np.uint8)
    seen = kinds_seen(pictures, call_at=4)
    assert seen[calm + 5:calm + behind] == [[]] * (behind - 5)
    assert seen[-3:] == [["rune_panel"]] * 3


def test_call_with_a_box_no_arrow_field_has_is_passed_over():
    """A wrong box of the model round half the game would hide every window in it."""
    pictures = film(wp.route(("stand", 10)), PANEL, PANEL_AT, opens=3)
    assert kinds_seen(pictures, call_at=4, box=(283, 104, 983, 404))[-1] == ["unknown"]


def test_window_like_the_panel_after_it_has_closed_is_unknown():
    """Dark as the panel, in its area, 1 s after it closed and long before the time is over."""
    opens, closes, again = 3, 9, 14
    window, (x, y) = wp.solid_window(300, 200, "dark"), (530, 110)
    pictures = list(film(wp.route(("stand", again + 8)), PANEL, PANEL_AT, opens=opens, closes=closes))
    pictures[again:] = [wp.paste(picture, window, (x, y)) for picture in pictures[again:]]
    seen = kinds_seen(pictures, call_at=4)
    assert seen[5:closes] == [["rune_panel"]] * (closes - 5)
    assert seen[-4:] == [["unknown"]] * 4


@pytest.mark.slow
def test_same_answers_on_jpeg70():
    """Full strength in picture 10, so its look has held for two pictures in 12: listed there, with its age."""
    cameras = wp.route(("stand", 3), ("right", 5), ("stand", 7), ("right", 3), ("stand", 4))
    games = list(film(cameras, wp.solid_window(*MIDDLE, "dark"), opens=8, closes=14, fade_s=0.5))
    live, saved = (ages(windows_seen(OverlayFinder(wp.LAYOUT_MASKS), pictures), box_of(MIDDLE))
                   for pictures in (games, [wp.jpeg70(game) for game in games]))
    assert live == saved
    assert live[8:] == [None] * 4 + [4, 5] + [None] * 8


def test_no_np_ints_in_a_found_window():
    (overlay,) = windows_seen(OverlayFinder(), film(wp.route(("stand", 4)), wp.solid_window(*SMALL, "light"), opens=2))[3]
    assert (overlay.kind, overlay.name) == ("unknown", "")
    assert {type(v) for v in (*overlay.box, overlay.first_seen_ns)} == {int}
