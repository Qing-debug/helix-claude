"""The bad-picture rule's counting (`src/route/bad_picture.py`, Hong's H152): only 10 s of bad reads in a row stop.

Times are plain integers in ns, as the walker hands them over; reads come every 50 ms unless a test says otherwise.
"""

import ast
import sys
from pathlib import Path

import pytest

from src.route import bad_picture
from src.route.bad_picture import BAD_PICTURE_STOP_S, MINIMAP_PROBLEM_PREFIX, BadStretch

S = 1_000_000_000
MS = 1_000_000
POLL_NS = 50 * MS
WHERE = "was walking to (58, 60) on the minimap"
TAIL = ("; the run stops here, and no key was sent while the picture was bad. Check that the game is shown on the "
        "captured monitor (the second monitor, not the main display) with its minimap open")


def _first_stop(stretch: BadStretch, start_ns: int, reads) -> int | None:
    """Feeds `reads` (an iterable of (t_ns, kind), kind "good", "stale" or "miss") after `restart(start_ns)` and
    returns the time of the first read that stops, or None."""
    stretch.restart(start_ns)
    for t_ns, kind in reads:
        if kind == "good":
            stretch.good(t_ns)
        elif stretch.bad(t_ns, stale=kind == "stale"):
            return t_ns
    return None


def _every_poll(kind_at, until_s: float):
    """(t_ns, kind) every 50 ms from 50 ms to `until_s`, the kind given by `kind_at(t_ns)`."""
    return ((k * POLL_NS, kind_at(k * POLL_NS)) for k in range(1, round(until_s * S) // POLL_NS + 1))


def test_the_limit_is_10_s_and_the_default():
    assert BAD_PICTURE_STOP_S == 10.0
    assert BadStretch().stop_s == 10.0
    assert MINIMAP_PROBLEM_PREFIX == "minimap problem:"


def test_all_stale_stops_at_exactly_10_s():
    stretch = BadStretch()
    assert _first_stop(stretch, 0, _every_poll(lambda t: "stale", 30)) == 10 * S
    assert stretch.stale_ns == 10 * S and stretch.missed_ns == 0


def test_a_read_just_short_of_10_s_does_not_stop():
    stretch = BadStretch()
    stretch.restart(0)
    assert not stretch.bad(10 * S - 1, stale=True)
    assert stretch.bad(10 * S, stale=True)


def test_alternating_good_and_bad_never_stops():
    """30 s of pictures that are bad every other read, of either kind: no stretch is longer than one poll."""
    def kind_at(t):
        return "good" if (t // POLL_NS) % 2 else ("stale" if (t // POLL_NS) % 4 == 0 else "miss")

    stretch = BadStretch()
    assert _first_stop(stretch, 0, _every_poll(kind_at, 30)) is None
    assert stretch.stale_ns + stretch.missed_ns <= POLL_NS


def test_a_good_read_resets_the_stretch():
    """9.9 s of bad reads, one good read, then bad reads again: the stop comes 10 s after the good read, not at 10 s."""
    def kind_at(t):
        return "good" if t == 9_900 * MS else "stale"

    stretch = BadStretch()
    assert _first_stop(stretch, 0, _every_poll(kind_at, 30)) == 19_900 * MS


def test_good_sets_both_kinds_to_zero():
    stretch = BadStretch()
    stretch.restart(0)
    stretch.bad(3 * S, stale=True)
    stretch.bad(5 * S, stale=False)
    stretch.good(6 * S)
    assert (stretch.stale_ns, stretch.missed_ns) == (0, 0)
    assert not stretch.bad(6 * S + POLL_NS, stale=True)
    assert stretch.stale_ns == POLL_NS   # counted from the good read, not from the reads before it


def test_restart_starts_a_new_stretch_at_its_time():
    """A restart (a new wait) drops the stretch so far, and the time before it is not counted: the first bad read
    after it adds only the time since the restart."""
    stretch = BadStretch()
    stretch.restart(0)
    assert not stretch.bad(9 * S, stale=True)
    stretch.restart(20 * S)   # 11 s with no read: not counted
    assert (stretch.stale_ns, stretch.missed_ns) == (0, 0)
    assert not stretch.bad(20 * S + 150 * MS, stale=True)
    assert stretch.stale_ns == 150 * MS
    assert _first_stop(stretch, 20 * S, ((20 * S + t, k) for t, k in _every_poll(lambda t: "stale", 20))) == 30 * S


def test_a_bad_read_before_any_restart_starts_the_count():
    stretch = BadStretch()
    assert not stretch.bad(50 * S, stale=True)
    assert stretch.stale_ns == 0
    assert stretch.bad(60 * S, stale=True)


def test_the_two_kinds_add_up_to_the_stop():
    """6 s of no new picture, then 4 s of the dot not found, in one stretch: the stop is at 10 s, each kind kept."""
    stretch = BadStretch()
    assert _first_stop(stretch, 0, _every_poll(lambda t: "stale" if t <= 6 * S else "miss", 30)) == 10 * S
    assert (stretch.stale_ns, stretch.missed_ns) == (6 * S, 4 * S)


def test_a_custom_limit():
    stretch = BadStretch(2.5)
    assert _first_stop(stretch, 0, _every_poll(lambda t: "miss", 30)) == 2_500 * MS


# --- the end line -----------------------------------------------------------------------------------------------------


def _stretch(stale_s: float, missed_s: float, stop_s: float = BAD_PICTURE_STOP_S) -> BadStretch:
    stretch = BadStretch(stop_s)
    stretch.restart(0)
    stretch.bad(round(stale_s * S), stale=True)
    stretch.bad(round((stale_s + missed_s) * S), stale=False)
    return stretch


def test_end_text_stale_only():
    assert _stretch(10, 0).end_text(WHERE) == (
        "minimap problem: the minimap picture was bad for 10 s in a row while the bot was walking to (58, 60) on the "
        "minimap (it stopped updating for 10.0 s)" + TAIL)


def test_end_text_missed_only():
    assert _stretch(0, 10.04).end_text(WHERE) == (
        "minimap problem: the minimap picture was bad for 10 s in a row while the bot was walking to (58, 60) on the "
        "minimap (the character's dot could not be found on it for 10.0 s)" + TAIL)


def test_end_text_both_kinds():
    assert _stretch(6.25, 3.75).end_text(WHERE) == (
        "minimap problem: the minimap picture was bad for 10 s in a row while the bot was walking to (58, 60) on the "
        "minimap (it stopped updating for 6.2 s and the character's dot could not be found on it for 3.8 s)" + TAIL)


def test_end_text_names_another_place_and_limit():
    text = _stretch(2.5, 0, stop_s=2.5).end_text("waited to get the character off the rope at (107, 50)")
    assert text.startswith(MINIMAP_PROBLEM_PREFIX + " the minimap picture was bad for 2.5 s in a row while the bot "
                           "waited to get the character off the rope at (107, 50) (it stopped updating for 2.5 s)")
    assert text.endswith(TAIL)


# --- what the module may not do ---------------------------------------------------------------------------------------


def test_the_module_reads_no_clock_and_logs_nothing():
    """The caller hands it every time it uses; it imports only the standard library and none of the clock or output
    modules, and calls no `print`."""
    tree = ast.parse(Path(bad_picture.__file__).read_text(encoding="utf-8"))
    imported = {alias.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for alias in n.names}
    imported |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert imported <= set(sys.stdlib_module_names)
    assert not imported & {"time", "datetime", "logging", "sys", "threading"}
    calls = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "print" not in calls


@pytest.mark.parametrize("kind", ["stale", "miss"])
def test_a_stop_needs_a_bad_read(kind):
    """Good reads alone, however long, never stop."""
    stretch = BadStretch()
    assert _first_stop(stretch, 0, _every_poll(lambda t: "good", 30)) is None
    assert stretch.bad(30 * S + 1, stale=kind == "stale") is False
