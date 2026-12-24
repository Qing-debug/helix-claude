"""`python -m src.farm.measure.covered_window <recording> --class-key K [--points 20] [--jobs N]`: does the watch see a
window that opens over the game, and how fast (DES-B6a 2.10)? It pastes windows into the pictures of a recording made by
`record_game` or a run and plays them through the readers and rules of a run. No key, no board, no window; it writes no
file.

`false_alarms` runs the same cases over its recordings of play with the game in front, and nothing passes there without
them. This command is for a look at one recording after a change of the window finder; it decides nothing.

A case is a place, a size, a look and a way of coming. It runs at several start points of the recording. A point counts for
it only when the pictures without the window leave nothing in doubt, and, but for the windows that must be seen at any
moment (`_any_moment`), when the finder of the run without the window knows the place (`undecided`). The window is seen at
a point when a cause ends the run at most 1.5 s after the first picture with a changed pixel, no key may go out later than
that, the look after the end is not clear, no next run may start by itself, and `may_press` says no (to a window that
fades in and has neither the known title nor the anchor to show it: from the third picture at full strength on).

See-through windows are reported and decide nothing (B1b W5). The Lie Detector's two windows come from two screenshots of
another player's game: a hit shows that the finder knows the title on them, not that Hong's client shows the same.

Exit 0 every case that decides was seen at every point, 1 not, 2 wrong use.
"""

import argparse
import copy
import sys
import tempfile
import threading
import time
from bisect import bisect_left
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple, cast

import cv2
import numpy as np

from src.farm.measure.false_alarms import PACE_GAP_NS, Entry, Span, armed_rules, load_old, make_watch, play
from src.farm.needs_look import STATE_DIR
from src.farm.run_end import FinalLook, judge_look, look_open
from src.farm.safety import may_press, restart_rule, unsure
from src.route.session import StopReport
from src.screen.layout import DEFAULT_LAYOUT, HudLayout, load_layout
from src.screen.record import load_pictures
from src.screen.types import Box, HudState, ScreenFrame
from src.screen.watch import HudWatch
from src.screen.windows import GameCut, TitlePicture

_S = 1_000_000_000
POINTS = 20  # start points per case [first value]
BAR_NS = 3 * _S // 2  # the keys end within this time after the first picture that shows a change
LEAD_NS = 5 * _S  # the watch sees the game this long before the window comes: its memory needs 3 s
CASE_NS = 5 * _S  # the longest case: the bar, then a final look of at most 3 s
HOLE_NS = 6 * _S // 5  # no picture comes while a rune is solved
TAIL_NS = CASE_NS + HOLE_NS + PACE_GAP_NS
SEE_THROUGH = 0.6  # so much of it is window, the rest the game under it

SMALL = ((200, 150), (400, 300))
BIG = (767, 597)  # the Lie Detector's test
COMINGS = ("at once", "0.5 s fade", "1.0 s fade", "in a hole")
_FADE_NS = {"0.5 s fade": _S // 2, "1.0 s fade": _S}
SCREENSHOTS = STATE_DIR.parent / "web_minimaps" / "2026-10-26"


class _Shot(NamedTuple):
    """A window of the Lie Detector: where it lies on its screenshot, and where the game shows it (game px)."""

    file: str
    rows: slice
    columns: slice
    at: tuple[int, int]


LIE_DETECTOR = {
    "Lie Detector warning": _Shot("gh-easymaple-lie_detector_prep_screen.png", slice(389, 784), slice(553, 1001), (896, 351)),
    "Lie Detector test": _Shot("gh-easymaple-lie_detector_in_progress_screen.png", slice(122, 719), slice(126, 893), (300, 84)),
}
_FIELD = np.s_[31:526, 11:755]  # the part of the test that moves,
_FIELD_PX = 3  # and by how much per picture


class Case(NamedTuple):
    place: str
    size: tuple[int, int] | None  # None: it follows from the place
    look: str
    coming: str
    minimap: bool = True  # False: from the first changed picture on the minimap search finds nothing

    @property
    def group(self) -> str:
        size = "" if self.size is None else f" {self.size[0]}x{self.size[1]}"
        return f"{self.place}{size}, {self.look}{'' if self.minimap else ', minimap not found'}"

    @property
    def decides(self) -> bool:
        return self.look != "see-through"


def all_cases(layout: HudLayout) -> list[Case]:
    """Places whose window lies over the minimap's border come twice: live the search may lose the minimap or not."""
    masks = [f"mask at ({box[0]}, {box[1]})" for boxes in layout.masks.values() for box in boxes]
    kinds: list[tuple[str, tuple[int, int] | None, str]] = [
        (place, size, look) for place in ("minimap", "HP bar", "middle", *masks) for size in SMALL
        for look in ("light", "dark", "copy", "see-through")]
    kinds += [(place, size, look) for place, size in (("minimap and HP bar", None), ("middle", BIG), ("whole game", None))
              for look in ("light", "dark", "see-through")]
    kinds += [(name, None, "screenshot") for name in LIE_DETECTOR]
    return [Case(place, size, look, coming, minimap) for place, size, look in kinds for coming in COMINGS
            for minimap in ((True, False) if place in ("minimap", "minimap and HP bar", "whole game") else (True,))]


# --- the windows -------------------------------------------------------------------------------------------------------

def _hp_bar(layout: HudLayout) -> Box:
    return layout.hp.scale[0], min(layout.hp.bar_rows), layout.hp.scale[1], max(layout.hp.bar_rows)


def _covers(box: Box, inner: Box) -> bool:
    return box[0] <= inner[0] and box[1] <= inner[1] and box[2] >= inner[2] and box[3] >= inner[3]


def _box_of(case: Case, layout: HudLayout, minimap: Box) -> Box:
    """Where the window lies, in game px like `minimap`."""
    width, height = layout.size
    hp = _hp_bar(layout)
    if case.place == "whole game":
        return 0, 0, width, height
    if case.place == "minimap and HP bar":
        return max(0, minimap[0] - 5), max(0, minimap[1] - 5), hp[2] + 5, hp[3] + 5
    if case.place in LIE_DETECTOR:
        shot = LIE_DETECTOR[case.place]
        x, y = shot.at
        return x, y, x + shot.columns.stop - shot.columns.start, y + shot.rows.stop - shot.rows.start
    assert case.size is not None
    w, h = case.size
    if case.place == "minimap":
        x, y = minimap[0] - 5, minimap[1] - 5  # its corner, so that it lies over the border of a large minimap too
    else:
        targets = {"HP bar": hp, "middle": (0, 0, width, height),
                   **{f"mask at ({box[0]}, {box[1]})": box for boxes in layout.masks.values() for box in boxes}}
        x1, y1, x2, y2 = targets[case.place]
        x, y = (x1 + x2 - w) // 2, (y1 + y2 - h) // 2
    x, y = min(max(0, x), width - w), min(max(0, y), height - h)
    return x, y, x + w, y + h


def _dialog(w: int, h: int, look: str) -> np.ndarray:
    ground, text = ((240, 238, 235), (40, 40, 40)) if look == "light" else ((45, 42, 40), (225, 225, 225))
    window = np.full((h, w, 3), ground, np.uint8)
    cv2.rectangle(window, (0, 0), (w - 1, h - 1), (120, 110, 100), 3)
    for y in range(40, min(h - 20, 40 + 34 * (3 if h < 500 else 12)), 34):
        cv2.putText(window, "Please answer the question", (12, y), cv2.FONT_HERSHEY_SIMPLEX, 0.45, text, 1)
    return window


def _copied(game: np.ndarray, box: Box) -> np.ndarray:
    """Another part of the same picture: half way down, at the side that is further away from `box`."""
    w, h = box[2] - box[0], box[3] - box[1]
    x = 0 if box[0] >= (game.shape[1] - w) // 2 else game.shape[1] - w
    y = (game.shape[0] - h) // 2
    return game[y:y + h, x:x + w].copy()


def screenshot(name: str) -> np.ndarray | None:
    """A Lie Detector's window; None = its screenshot is not on this PC."""
    shot = LIE_DETECTOR[name]
    path = SCREENSHOTS / shot.file
    picture = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR) if path.is_file() else None
    return None if picture is None else picture[shot.rows, shot.columns]


def _moving_field(window: np.ndarray) -> Callable[[int], np.ndarray]:
    def at(picture: int) -> np.ndarray:
        moved = window.copy()
        moved[_FIELD] = np.roll(window[_FIELD], _FIELD_PX * picture, axis=1)
        return moved
    return at


@dataclass(frozen=True)
class Window:
    """What `paste` draws."""

    box: Box  # px of the frame
    look: Callable[[int], np.ndarray]  # its n-th picture
    opened_ns: int
    fade_ns: int
    alpha: float
    minimap: bool

    def strength(self, t_ns: int) -> float:
        return 1.0 if self.fade_ns == 0 else min(1.0, (t_ns - self.opened_ns) / self.fade_ns)


def paste(frames: Iterable[ScreenFrame], window: Window) -> Iterator[ScreenFrame]:
    """The frames with the window over them, drawn on copies."""
    x1, y1, x2, y2 = window.box
    for n, frame in enumerate(frames):
        bgr = frame.bgr.copy()
        share = window.alpha * window.strength(frame.t_ns)
        under, over = bgr[y1:y2, x1:x2], window.look(n)
        under[:] = over if share >= 1 else cv2.addWeighted(over, share, under, 1 - share, 0)
        yield ScreenFrame(bgr, frame.t_ns, frame.minimap_box if window.minimap else None)


# --- one case at one start point ---------------------------------------------------------------------------------------

class Outcome(NamedTuple):
    case: Case
    counts: bool  # False: this point says nothing about this case; `wrong` says why, or the finder did not know the place
    after_s: float | None  # the cause came so long after the first changed picture; None: not while the case lasted
    wrong: tuple[str, ...]  # why the window counts as missed; empty = seen
    recording: str
    t_ns: int  # the first changed picture


def _fork(hud: HudWatch) -> HudWatch:
    """A second watch that knows what `hud` knows. Locks cannot be copied; what nobody writes into is shared."""
    memo: dict[int, Any] = {}
    for owner in (hud, hud.windows):
        for value in vars(owner).values():
            if isinstance(value, (threading.Condition, threading.Event, type(threading.Lock()))):
                memo[id(value)] = type(value)()
            elif isinstance(value, (HudLayout, GameCut, TitlePicture)):
                memo[id(value)] = value
    return copy.deepcopy(hud, memo)


def _any_moment(case: Case, box: Box, layout: HudLayout) -> bool:
    """These windows must be seen whatever the finder knows of the place: the title or the anchor shows them."""
    return case.place in LIE_DETECTOR or not case.minimap or _covers(box, _hp_bar(layout))


def _judge(before: HudWatch, last: HudState, frames: Sequence[ScreenFrame], window: Window,
           state_dir: Path, *, by_finder: bool) -> tuple[float | None, tuple[str, ...]]:
    """Plays the frames with the window on a copy of the watch; `last` is the state of the picture before them."""
    t0, now = frames[0].t_ns, last.t_ns
    hud = _fork(before)
    monitor, rules = armed_rules(state_dir, lambda: now, in_front=True)
    rules.on_state(last)
    states: list[HudState] = []
    cause: StopReport | None = None
    look_ns = t0 + BAR_NS  # the final look begins with the cause, or, for want of one in time, when it should have come
    end_ns: int | None = None
    after_s: float | None = None
    for frame in paste(frames, window):
        now = frame.t_ns
        state = hud.step(frame)
        states.append(state)
        if cause is None:
            rules.on_state(state)
            cause = monitor.first()
            if cause is not None:
                after_s = (now - t0) / _S
                look_ns = min(look_ns, now)
        if end_ns is None and not look_open(states, look_ns, now):
            end_ns = now
        if cause is not None and end_ns is not None:
            break
    if after_s is None:
        wrong = [f"no cause in {(now - t0) / _S:.1f} s"]
    else:
        wrong = [f"the cause came after {after_s:.1f} s"] if after_s * _S > BAR_NS else []
    free = [(state.t_ns - t0) / _S for state in states if state.t_ns >= t0 + BAR_NS and unsure(state, state.t_ns) is None]
    if free:
        wrong.append(f"a key may go out after {free[0]:.1f} s")
    end_ns = now if end_ns is None else end_ns
    clear, text = judge_look([state for state in states if state.t_ns <= end_ns], look_ns, end_ns)
    if clear:
        wrong.append("the final look is clear")
    look = FinalLook(clear, len(states), text, None)
    ends: list[tuple[int, str, str | None]] = [(0, "stopped", "timer"), (0, "stopped", "hotkey"), (15, "other_player", None)]
    if cause is not None:
        ends.append((cause.code, str(cause.reason), None))
    if any(restart_rule(*end, look) != "needs_look" for end in ends):
        wrong.append("the next run may start by itself")
    full = next(n for n, state in enumerate(states) if window.strength(state.t_ns) >= 1)
    watch = cast(HudWatch, SimpleNamespace(
        wait_newer=lambda after_ns, _: next((state for state in states if state.t_ns > after_ns), None)))
    # One that fades in and that only the finder shows is listed when its look has held for two pictures, else it could
    # be a cloud (B1b, `FADE_RESTS`). The title and the anchor need no such rest: asked from the first pair on (ADJ298).
    asked = full + 1 if window.fade_ns and by_finder else full
    yes = [b.t_ns for a, b in zip(states[asked:], states[asked + 1:])
           if may_press(watch, a.t_ns - 1, now_ns=lambda t_ns=b.t_ns: t_ns)]
    if yes:
        wrong.append(f"may_press says yes up to {(yes[-1] - states[full].t_ns) / _S:.1f} s after it stands")
    return after_s, tuple(wrong)


def _doubt(state: HudState) -> str | None:
    """What would hold her keys in a picture without any window; then a case would pass in the window's place."""
    why = unsure(state, state.t_ns)
    return None if why is None else f"in doubt without any window: {why} {[over.box for over in state.overlays]}"


def run_point(frames: Sequence[ScreenFrame], t0: int, cases: Sequence[Case], class_key: str, recording: str,
              state_dir: Path) -> list[Outcome] | str:
    """The cases with a window that comes in the first frame from `t0` on; a text = why nothing can be judged here."""
    layout = load_layout(DEFAULT_LAYOUT).unwrap().for_class(class_key)
    start = bisect_left([frame.t_ns for frame in frames], t0)
    if start == 0 or start == len(frames):
        return "the recording has no pictures there"
    hud = make_watch(class_key)
    last = [hud.step(frame) for frame in frames[:start]][-1]
    minimap, opened_ns = frames[start - 1].minimap_box, frames[start - 1].t_ns
    if last.game_box is None or minimap is None:
        return "the game or its minimap is not found"
    if (doubt := _doubt(last)) is not None:
        return doubt
    left, top = last.game_box[:2]
    game_minimap = minimap[0] - left, minimap[1] - top, minimap[2] - left, minimap[3] - top

    def on_screen(box: Box) -> Box:
        return box[0] + left, box[1] + top, box[2] + left, box[3] + top

    boxes = {case: _box_of(case, layout, game_minimap) for case in cases}
    asked = {on_screen(box) for case, box in boxes.items() if not _any_moment(case, box, layout)}
    finder = cast(Any, hud.windows)
    doubtful = {box: [bool(finder.undecided(box))] for box in asked}
    # The run without the window, once with and once without a hole in the pictures.
    streams: dict[bool, list[ScreenFrame]] = {}
    doubts: dict[bool, dict[Box, list[bool]]] = {}
    unusable: dict[bool, str] = {}
    for hole in sorted({case.coming == "in a hole" for case in cases}):
        at = bisect_left([frame.t_ns for frame in frames], opened_ns + HOLE_NS) if hole else start
        stream = [frame for frame in frames[at:] if frame.t_ns <= frames[min(at, len(frames) - 1)].t_ns + CASE_NS]
        gaps = [b.t_ns - a.t_ns for a, b in zip(stream, stream[1:])]
        if not gaps or max(gaps) > PACE_GAP_NS or stream[-1].t_ns - stream[0].t_ns < CASE_NS - PACE_GAP_NS:
            return f"the pictures lie up to {max(gaps, default=0) / _S:.1f} s apart, or end too early"
        streams[hole], doubts[hole] = stream, {box: list(known) for box, known in doubtful.items()}
        empty = _fork(hud)
        for frame in stream:
            if (doubt := _doubt(empty.step(frame))) is not None:
                unusable[hole] = f"{'after a hole ' if hole else ''}{doubt}"
                break
            for box in asked:
                doubts[hole][box].append(bool(cast(Any, empty.windows).undecided(box)))
    if len(unusable) == len(streams):
        return "; ".join(unusable.values())

    outcomes = []
    for case, box in boxes.items():
        hole = case.coming == "in a hole"
        stream, place = streams[hole], on_screen(box)
        if hole in unusable:
            outcomes.append(Outcome(case, False, None, (unusable[hole],), recording, stream[0].t_ns))
            continue
        w, h = box[2] - box[0], box[3] - box[1]
        if case.place in LIE_DETECTOR:
            picture = screenshot(case.place)
            assert picture is not None, "`run_cases` leaves such cases out"
        elif case.look == "copy":
            size = layout.size
            picture = _copied(stream[0].bgr[top:top + size[1], left:left + size[0]], box)
        else:
            picture = _dialog(w, h, "light" if case.look == "light" else "dark")
        look = _moving_field(picture) if case.place == "Lie Detector test" else lambda _, same=picture: same
        window = Window(place, look, opened_ns, _FADE_NS.get(case.coming, 0),
                        SEE_THROUGH if case.look == "see-through" else 1.0, case.minimap)
        by_finder = not _any_moment(case, box, layout)
        if by_finder:
            full = next(n for n, frame in enumerate(stream) if window.strength(frame.t_ns) >= 1)
            if any(doubts[hole][place][:full + 2]):  # the picture before the window, and each one until it stands
                outcomes.append(Outcome(case, False, None, (), recording, stream[0].t_ns))
                continue
        after_s, wrong = _judge(hud, last, stream, window, state_dir, by_finder=by_finder)
        outcomes.append(Outcome(case, True, after_s, wrong, recording, stream[0].t_ns))
    return outcomes


# --- all cases at all points -------------------------------------------------------------------------------------------

def _pieces(frames: Iterable[ScreenFrame], targets: Sequence[int]) -> Iterator[tuple[int, list[ScreenFrame]]]:
    """Each target with the frames around it."""
    left, kept = deque(sorted(targets)), deque[ScreenFrame]()
    for frame in frames:
        while left and frame.t_ns > left[0] + TAIL_NS:
            yield left.popleft(), list(kept)
            while kept and left and kept[0].t_ns < left[0] - LEAD_NS:
                kept.popleft()
        if not left:
            return
        if frame.t_ns >= left[0] - LEAD_NS:
            kept.append(frame)
    for target in left:
        yield target, [frame for frame in kept if frame.t_ns >= target - LEAD_NS]


def _work(entry: Entry, first_ns: int, targets: Sequence[int], need: dict[Case, int]) -> list[Outcome]:
    """The start points of one recording, for the cases that still need points."""
    if entry.form == "old":
        assert entry.minimap_box is not None
        frames = load_old(entry.folder, entry.minimap_box, entry.pictures)
    else:
        frames = load_pictures(entry.folder)
    need, found = dict(need), []
    with tempfile.TemporaryDirectory(prefix="helix-covered-") as state_dir:
        for target, piece in _pieces(frames, targets):
            cases = [case for case, points in need.items() if points > 0]
            if not cases:
                break
            began = time.perf_counter()
            outcomes = run_point(piece, target, cases, entry.class_key, entry.name, Path(state_dir))
            where = f"{entry.name} at {(target - first_ns) / _S:.1f} s"
            if isinstance(outcomes, str):
                print(f"{where}: no start point: {outcomes}", flush=True)
                continue
            for outcome in outcomes:
                need[outcome.case] -= outcome.counts
            found += outcomes
            print(f"{where}: {sum(one.counts for one in outcomes)} cases, {sum(one.counts and bool(one.wrong) for one in outcomes)} missed, "
                  f"{sum(not one.counts for one in outcomes)} not judged, {time.perf_counter() - began:.0f} s", flush=True)
            for why in sorted({one.wrong[0] for one in outcomes if one.wrong and not one.counts}):
                print(f"    not judged: {why}", flush=True)
    return found


def _targets(spans: Sequence[tuple[Entry, int, Span]], points: int, shift: float) -> dict[tuple[Entry, int], list[int]]:
    """`points` moments spread evenly over the spans, moved by a part of their distance."""
    long = [(entry, first_ns, a + LEAD_NS, b - TAIL_NS) for entry, first_ns, (a, b) in spans if b - TAIL_NS > a + LEAD_NS]
    total = sum(b - a for *_, a, b in long)
    targets: dict[tuple[Entry, int], list[int]] = {}
    for n in range(points if long else 0):
        at = int(total * (n + shift) / points)
        for entry, first_ns, a, b in long:
            if at < b - a:
                targets.setdefault((entry, first_ns), []).append(a + at)
                break
            at -= b - a
    return targets


class Row(NamedTuple):
    case: Case
    seen: list[Outcome]
    missed: list[Outcome]


def run_cases(spans: Sequence[tuple[Entry, int, Span]], class_key: str, points: int = POINTS,
              jobs: int = 1) -> tuple[bool, list[Row]]:
    """Whether every case that decides was seen at `points` start points, and what each case showed. `spans`: stretches of
    recordings with nothing wrong, each with the first stamp of its recording."""
    cases = all_cases(load_layout(DEFAULT_LAYOUT).unwrap().for_class(class_key))
    gone = {name for name in LIE_DETECTOR if screenshot(name) is None}
    for name in sorted(gone):
        print(f"{name}: no picture, so not tested and not passed: {SCREENSHOTS / LIE_DETECTOR[name].file} is missing")
    rows = {case: Row(case, [], []) for case in cases}
    ruled_out: set[tuple[str, int]] = set()
    for shift in (0.0, 0.5, 0.25, 0.75):  # other points in place of those that did not count
        need = {case: points - len(row.seen) - len(row.missed) for case, row in rows.items() if case.place not in gone}
        need = {case: missing for case, missing in need.items() if missing > 0}
        if not need:
            break
        work = [(entry, first_ns, targets[n::jobs], need) for (entry, first_ns), targets in
                _targets(spans, points, shift).items() for n in range(min(jobs, len(targets)))]
        for outcomes in _all_work(work, jobs):
            for outcome in outcomes:
                if outcome.counts:
                    row = rows[outcome.case]
                    (row.missed if outcome.wrong else row.seen).append(outcome)
                elif not outcome.wrong:
                    ruled_out.add((outcome.recording, outcome.t_ns))
    print(f"the finder did not know the place yet at {len(ruled_out)} start points, for some of the cases")
    passed = all(not row.missed and len(row.seen) >= points for case, row in rows.items() if case.decides)
    return passed, list(rows.values())


def _all_work(work: Sequence[tuple[Entry, int, list[int], dict[Case, int]]], jobs: int) -> Iterator[list[Outcome]]:
    if jobs == 1:
        for one in work:
            yield _work(*one)
        return
    with ProcessPoolExecutor(jobs) as pool:
        for done in [pool.submit(_work, *one) for one in work]:
            yield done.result()


def as_json(rows: Sequence[Row]) -> list[dict[str, Any]]:
    """For `result.json`."""
    return [{"case": f"{case.group}, {case.coming}", "points": len(seen) + len(missed), "seen": len(seen),
             "slowest_s": max((one.after_s for one in seen if one.after_s is not None), default=None),
             "missed": [{"recording": one.recording, "t_ns": one.t_ns, "after_s": one.after_s, "why": "; ".join(one.wrong)}
                        for one in missed]} for case, seen, missed in rows]


def print_table(rows: Sequence[Row]) -> None:
    """One line per window: at how many of its points the run ended in time, and the slowest of these ends."""
    print("a star: missed all the same at some point, for another reason, which stands under MISSED or in result.json")
    print(f"{'ended within 1.5 s / points, the slowest':64}" + "".join(f"{coming:>15}" for coming in COMINGS))
    groups: dict[str, dict[str, Row]] = {}
    for row in rows:
        groups.setdefault(row.case.group, {})[row.case.coming] = row
    for group, by_coming in groups.items():
        cells = []
        for coming in COMINGS:
            _, seen, missed = by_coming[coming]
            ended = [one.after_s for one in (*seen, *missed) if one.after_s is not None and one.after_s * _S <= BAR_NS]
            cells.append("not tested" if not seen and not missed else
                         f"{len(ended)}/{len(seen) + len(missed)}{f' {max(ended):.1f} s' if ended else ''}"
                         f"{'*' if len(ended) > len(seen) else ''}")
        print(f"{group:64}" + "".join(f"{cell:>15}" for cell in cells))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.farm.measure.covered_window", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("recording", type=Path, help="a folder made by record_game, or a run folder with pictures")
    parser.add_argument("--class-key", required=True, help="whose skills are on the pictures")
    parser.add_argument("--points", type=int, default=POINTS, help="start points per case; fewer for a quick look")
    parser.add_argument("--jobs", type=int, default=1, help="start points played at the same time")
    args = parser.parse_args(argv)
    if not args.recording.is_dir() or args.points < 1 or args.jobs < 1:
        print("the recording is a folder, and --points and --jobs are at least 1", file=sys.stderr)
        return 2
    began = time.perf_counter()
    entry = Entry(args.recording.resolve(), "recorder", "play", args.class_key, True, None, None, True, (), False)
    played = play(entry)
    passed, rows = run_cases([(entry, played.first_ns, span) for span in played.tested], args.class_key, args.points, args.jobs)
    print_table(rows)
    for row in rows:
        for one in row.missed:
            print(f"MISSED{'' if row.case.decides else ' (does not decide)'} {row.case.group}, {row.case.coming}: "
                  f"{entry.folder} at {(one.t_ns - played.first_ns) / _S:.1f} s (t_ns {one.t_ns}): {'; '.join(one.wrong)}")
    print(f"{'EVERY CASE SEEN' if passed else 'NOT EVERY CASE SEEN'} at {args.points} start points; "
          f"{time.perf_counter() - began:.0f} s")
    return int(not passed)


if __name__ == "__main__":
    sys.exit(main())
