"""Every check before the first key of a farm run, and what is written when it has ended (DES-B6b 2.3 to 2.5).

`refuse_start` asks what needs neither a map nor a picture; `run_start_checks` is the rest, on route-run, in the order a to
e of the design's §3.1, and only its last step sends keys. A check that cannot be made refuses the start. `close_run`
settles whether the next run may start by itself; whatever goes wrong in it, the needs-a-look note stays and blocks.

The proofs (B6b 1.3): five things must have been shown to work on this PC before a run starts with nobody at it. They lie
in `STATE_DIR` as m1.json, m2.json and link_loss.json, one entry per part. All checkouts share them, so a part that rests
on code of ours holds the sum of that code, and counts only for a start with the same code. `python -m
src.farm.measure.focus_check` writes them, nobody else.
"""

import hashlib
import json
import logging
import msvcrt
import os
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.classes.moves import MoveSet, unsourced
from src.classes.table import CLASS_TABLE
from src.farm.focus import DEAF, FocusKeeper
from src.farm.human_input import idle_seconds
from src.farm.needs_look import (
    OTHER_RUN,
    STATE_DIR,
    _now,
    _tries,
    _write,
    complete_needs_look,
    read_needs_look,
    remove_needs_look,
    remove_stop_file,
    stop_asked,
)
from src.farm.plan import BLUE_NODE, FarmPlan, load_farm_file, plan_of_map, validate_farm
from src.farm.run_end import FinalLook, play_end_sound, take_final_look
from src.farm.safety import (
    DEATHS_IN_A_ROW,
    STATE_MAX_AGE_S,
    UNKNOWN_WINDOW_S,
    SafetyMonitor,
    StopCause,
    can_start,
    restart_rule,
)
from src.profile.active_kit import ActiveKit
from src.route.leg_check import numbers_used
from src.route.session import RunParts, StopReport
from src.screen.types import HudState
from src.screen.watch import HudWatch

IDLE_NEEDED_S = 600.0  # without mouse and keyboard before a start with nobody at the PC (H169)
LOOK_MAX_AGE_S = 300.0  # of the starting agent's look at both monitors [first value]
SEE_S = 5.0  # the longest wait for a picture with which a run may start [first value]
WATCHES_S = 5.0  # the longest wait for the first answer of every watch [first value]
# H261. False: no start with nobody at the PC, on any map. True once the title of the bot test (Lie Detector) was found on a
# picture of Hong's own client, or he accepts the gap. The one switch: `_may_scroll` (H249) and `preflight` ask it too.
BOT_TEST_SEEN = False
PLAYER_LOOK_S = 2.0  # so long the player watch must have looked: `Presence` needs it to be sure of a player
GAME_PICTURE = (1366, 768)  # game pixels the game shows at once; a test holds it against the layout

CODE_ROOT = Path(__file__).resolve().parents[2]  # the checkout whose code is starting

_FUTURE_S = 5.0  # clocks that differ a little
_SLICE_S = 0.05  # of every wait, so that a stop is seen in time
_READ_S = 0.02  # a watch that has ended answers at once: without a pause the wait would burn a core
_LOCK_S = 10.0  # the longest wait for another command that changes the proofs
_LOCK_PAUSE_S = 0.02

_CANCELLED = StopReport(0, "cancelled", "")  # a stop came: the session goes by the stop, not by this (B6a R6)

_logger = logging.getLogger(__name__)


def _ns(seconds: float) -> int:
    return round(seconds * 1e9)


# --- the proofs -------------------------------------------------------------------------------------------------------

ProofFile = Literal["m1", "m2", "link_loss"]
Part = Literal["windows", "person", "pass", "title", "link_loss"]


@dataclass(frozen=True)
class _Proof:
    file: ProofFile
    words: str  # what it shows, after "Not proven on this PC yet:"
    command: str  # of focus_check
    code: tuple[str, ...] = ()  # the files and folders of ours it rests on


_PROOFS: dict[Part, _Proof] = {
    "windows": _Proof("m1", "the order of the windows with Alt+Tab, and that the board is not taken for a person",
                      "windows"),
    "person": _Proof("m1", "that a person's touch stops the keys", "windows --person", ("src/farm/human_input.py",)),
    "pass": _Proof("m2", "bringing the game to the front", "pass"),
    "title": _Proof("m2", "telling the game's active title bar from its inactive one", "title",
                    ("src/screen", "assets/hud")),
    "link_loss": _Proof("link_loss", "that a run lifts its held keys after the Bluetooth link broke",
                        "link-loss, started before the probe link_loss_hold", ("src/input/link_repair.py",)),
}
_CHANGED = " (the code has changed since)"
_FOR_HONG = (  # only a person can repeat this one; the agent passes it on as it stands
    "The part of Helix that notices when somebody uses this PC has been changed since you tested it. Until you have "
    "tested it again, the bot does not start with nobody at the PC. It takes half a minute, with MapleStory closed: close "
    "the game, tell the agent, and come to the PC. A test window tells you when to move the mouse, press a letter, press a "
    "volume key and press F12. The agent starts the test with: python -m src.farm.measure.focus_check windows --person")


def proof_sum(part: Part) -> str | None:
    """Which code the part rests on, as one SHA-256; None = on none of ours. Raises OSError when it cannot be read. Any
    change counts, a comment too, but not the line ends: git writes CRLF here and an editor LF."""
    places = _PROOFS[part].code
    if not places:
        return None
    files = sorted((file.relative_to(CODE_ROOT).as_posix(), file) for place in places for file in _files(CODE_ROOT / place))
    digest = hashlib.sha256()
    for name, file in files:
        content = file.read_bytes().replace(b"\r\n", b"\n")
        digest.update(f"{name}\0{len(content)}\0".encode() + content)
    return digest.hexdigest()


def _files(place: Path) -> list[Path]:
    if not place.is_dir():
        return [place]  # one that is missing raises when it is read
    return [file for file in place.rglob("*")
            if file.is_file() and file.suffix != ".md" and "__pycache__" not in file.parts]


def proofs_done(state_dir: Path = STATE_DIR) -> Result[None, str]:
    """Success: all five parts have passed on this PC, with this code where they rest on it. The Failure names each other
    part and its command."""
    doubts: dict[Part, str] = {part: doubt for part in _PROOFS if (doubt := _doubt(part, state_dir)) is not None}
    if not doubts:
        return Success(None)
    parts = "; ".join(f"{_PROOFS[part].words}{doubt}: python -m src.farm.measure.focus_check {_PROOFS[part].command}"
                      for part, doubt in doubts.items())
    text = f"Not proven on this PC yet: {parts}. See docs/superpowers/in-game-session.md."
    return Failure(f"{text}\n{_FOR_HONG}" if doubts.get("person") == _CHANGED else text)


def _doubt(part: Part, state_dir: Path) -> str | None:
    """None = proven; else the words that follow what the part shows, "" when there is no more to say."""
    try:
        entry = _read_proofs(state_dir / f"{_PROOFS[part].file}.json").get(part)
    except OSError as error:
        return f" (its proof cannot be opened: {error})"
    if not isinstance(entry, dict) or entry.get("passed") is not True:
        return ""
    try:
        return None if not _PROOFS[part].code or entry.get("sum") == proof_sum(part) else _CHANGED
    except OSError:
        return _CHANGED


def write_proof(name: ProofFile, part: Part, facts: Mapping[str, object], state_dir: Path, *,
                made_with: str | None) -> Result[None, str]:
    """`part` has passed; the other parts of the file stay. `made_with` = `proof_sum(part)` from before the test. Neither
    it nor `state_dir` has a default: forgotten, it would be a real proof, or one that does not say of which code."""
    if _PROOFS[part].file != name:
        return Failure(f"{part} is not a part of {name}.json")
    if _PROOFS[part].code and made_with is None:
        return Failure(f"the proof of {part} needs the sum of the code it was made with")
    entry = {"passed": True, "at": _now(), "facts": dict(facts), "sum": made_with}
    return _change_proofs(name, state_dir, lambda proofs: {**proofs, part: entry})


def forget_proof(part: Part, state_dir: Path) -> Result[None, str]:
    """Takes one part out, before its test is repeated. Nothing there: Success."""
    return _change_proofs(_PROOFS[part].file, state_dir,
                          lambda proofs: {other: entry for other, entry in proofs.items() if other != part})


def _change_proofs(name: ProofFile, state_dir: Path,
                   change: Callable[[dict[str, object]], dict[str, object]]) -> Result[None, str]:
    path = state_dir / f"{name}.json"
    tmp = state_dir / f"{name}.json.tmp"
    try:
        with _proofs_locked(state_dir):
            proofs = _read_proofs(path)
            changed = change(proofs)
            if changed != proofs:
                _write(tmp, changed, "wb")
                _replace(tmp, path)
    except OSError as error:
        return Failure(f"{path} could not be changed: {error}")
    return Success(None)


def _read_proofs(path: Path) -> dict[str, object]:
    """A damaged file proves nothing, like one that is not there. Raises the OSError of one that cannot be opened: taken
    for an empty one it would be written anew and the other part lost."""
    try:
        proofs = json.loads(path.read_bytes())
    except (FileNotFoundError, ValueError, RecursionError):
        return {}
    return proofs if isinstance(proofs, dict) else {}


def _replace(tmp: Path, path: Path) -> None:
    fault = OSError()
    for _ in _tries():  # Windows refuses while anybody reads the file
        try:
            os.replace(tmp, path)
            return
        except OSError as error:
            fault = error
    raise fault


@contextmanager
def _proofs_locked(state_dir: Path) -> Iterator[None]:
    """One command at a time, from its look at a file to its writing: `title` may run beside `pass`, and would else write
    back the old `pass` that `pass` has just taken out. Windows lets go of the lock when its holder dies."""
    state_dir.mkdir(parents=True, exist_ok=True)
    with open(state_dir / "proofs.lock", "ab") as file:
        until = time.monotonic() + _LOCK_S
        while True:
            try:
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError as error:
                if time.monotonic() >= until:
                    raise OSError("another command has held the proofs all the time") from error
                time.sleep(_LOCK_PAUSE_S)
        try:
            yield
        finally:
            msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)


# --- before there is a map or a picture -------------------------------------------------------------------------------

def refuse_start(*, unattended: bool, looked_at: float | None, state_dir: Path = STATE_DIR,
                 idle: Callable[[], float | None] = idle_seconds) -> Result[None, str]:
    """Why no run may start now, the first reason that applies. Every start is refused while the last end has not been
    looked at; the rest is for a start with nobody at the PC. `looked_at` = `time.time()` of the starting agent's look at
    both monitors."""
    note = read_needs_look(state_dir)
    if note is not None:
        how = "How to go on: python -m src.farm.needs_look show"
        if not note.run_folder:
            return Failure(f"The note about the last run's end is damaged, so nobody knows how it ended: {note.detail}. {how}")
        if note.state == "running":
            return Failure("The last run was cut off (crash, killed or power cut) and has not been looked at. "
                           f"Its folder: {note.run_folder}. {how}")
        why = (note.detail or note.reason or f"exit {note.code}").rstrip(".")
        return Failure(f"The last run's end has not been looked at: {why}. Picture: {note.picture or 'none'}. {how}")
    if not unattended:
        return Success(None)
    if not BOT_TEST_SEEN:
        return Failure("Helix knows the game's bot test (Lie Detector) only from pictures of other players and may not notice "
                       "the one of this game, so no run starts with nobody at the PC (H261). Start it with somebody who "
                       "watches it.")
    proven = proofs_done(state_dir)
    if not is_successful(proven):
        return proven
    used = _pc_in_use(idle)
    if used is not None:
        return Failure(used)
    first = "Look at both monitors first and give the time of that look (--looked-at)."
    if looked_at is None:
        return Failure(first)
    age_s = time.time() - looked_at
    if -_FUTURE_S <= age_s <= LOOK_MAX_AGE_S:
        return Success(None)
    if age_s < 0:
        return Failure(f"{first} The time given lies {-age_s:.0f} s in the future.")
    return Failure(f"{first} The last one is {age_s:.0f} s old.")


def _pc_in_use(idle: Callable[[], float | None]) -> str | None:
    """None = nobody has touched the PC for long enough; else the sentence that refuses."""
    idle_s = idle()
    if idle_s is None:
        return ("Windows does not say when this PC was last used, so nobody knows whether somebody is at it. Try again in a "
                "minute, or start with somebody at the PC.")
    if idle_s >= IDLE_NEEDED_S:
        return None
    return (f"This PC was used {int(idle_s)} s ago. With nobody at it, a run starts only after {IDLE_NEEDED_S / 60:.0f} "
            "minutes without mouse and keyboard.")


# --- the start checks, steps a to e -----------------------------------------------------------------------------------

@dataclass(frozen=True)
class StartParts:
    """What `run_start_checks` asks. `measuring` = a measurement plan runs in place of the farm: its movement numbers may
    be start values. `stopped` = the session has called `on_stop()`. `needs_mp` = the profile has a key for an MP potion."""

    run: RunParts
    farm_file: Path
    kit: ActiveKit
    hud: HudWatch
    safety: SafetyMonitor
    focus: FocusKeeper
    focus_mode: Literal["auto", "manual"]
    class_key: str
    moves: MoveSet  # the one the route graph was built with
    measuring: bool
    unattended: bool
    stopped: Callable[[], bool]
    idle_seconds: Callable[[], float | None] = idle_seconds
    needs_mp: bool = True


def run_start_checks(p: StartParts) -> Result[FarmPlan, StopReport]:
    """Success: the safety monitor is armed, the game has the keyboard, and the run may use the plan. Only the last step
    sends keys. After a stop the answer is some Failure; the session goes by the stop."""
    if p.stopped():
        return Failure(_CANCELLED)
    planned = _plan(p)
    if not is_successful(planned):
        return planned
    for step in (_see, _arm, _still_nobody_there, _to_the_front):
        if p.stopped():
            return Failure(_CANCELLED)
        end = step(p)
        if end is not None:
            return Failure(end)
    return Failure(_CANCELLED) if p.stopped() else planned


def _plan(p: StartParts) -> Result[FarmPlan, StopReport]:
    """Step a: the farm file fits the map, the class and the kit, and nothing speaks against walking there unwatched."""
    loaded = (load_farm_file(p.farm_file, p.run.node_map, p.class_key) if p.farm_file.exists()
              else plan_of_map(p.farm_file, p.class_key))
    if not is_successful(loaded):
        return Failure(StopReport(5, "farm_file", loaded.failure()))
    plan = loaded.unwrap()
    wrong = _other_minimap(plan, p.run)
    if wrong is None:
        wrong = "\n".join(f"{problem.where}: {problem.text}"
                          for problem in validate_farm(plan, p.run.rg, p.run.ropes, p.kit))
    if wrong:
        return Failure(StopReport(5, "farm_file", wrong))
    if p.unattended:
        unknown = None if p.measuring else _not_measured(p)
        if unknown is not None:
            return Failure(StopReport(5, "not_measured", unknown))
        scrolls = None if BOT_TEST_SEEN else _may_scroll(plan, p.farm_file.name)
        if scrolls is not None:
            return Failure(StopReport(5, "camera_scrolls", scrolls))
    return Success(plan)


def _other_minimap(plan: FarmPlan, run: RunParts) -> str | None:
    what = "map" if plan.after_move_skill else "farm points"
    with run.shared.minimap_frame_lock:
        frame = run.shared.minimap_frame
    if not isinstance(frame, np.ndarray):
        return f"Helix has no picture of the minimap to hold the {what} against. Open the minimap in the game."
    height, width = frame.shape[:2]
    if (width, height) == plan.minimap_size:
        return None
    made_for = "x".join(map(str, plan.minimap_size))
    made = "This map is" if plan.after_move_skill else "These farm points are"
    return (f"{made} for a {made_for} minimap, the game shows {width}x{height}. Go to the map of "
            f"{plan.map_csv} and open its whole minimap, or choose the map she stands on.")


def _not_measured(p: StartParts) -> str | None:
    stops = [node for node in p.run.rg.graph if node.nodetype == BLUE_NODE]
    used = numbers_used(p.run.rg, stops)
    names = [name for name in unsourced(p.moves) if name in used]
    if not names:
        return None
    of = f"of {CLASS_TABLE[p.class_key].name}"
    what, whose = (f"{names[0]} {of} has", "Write its value and where it comes from") if len(names) == 1 else (
        f"{', '.join(names)} {of} have", "Write their values and where they come from")
    return (f"{what} not been measured. {whose} into the profile; python -m src.route.harness.measure_moves --supervised "
            f"--class {p.class_key} measures most of them.")


def _may_scroll(plan: FarmPlan, file: str) -> str | None:
    """H240: None = the whole map fits into the picture, so the camera stands still. Asked only while
    `BOT_TEST_SEEN` is False (H249); `refuse_start` has then refused already, so this is the second lock (H261)."""
    scale = plan.game_px_per_minimap_px
    watched = "Start the run from the app with somebody who watches it"
    if scale is None and plan.after_move_skill:
        return ("Without farm points Helix does not know how big this map is, so it cannot tell whether the camera scrolls "
                f"there. {watched}.")
    if scale is None:
        return ("The farm points do not say how big this map is (game_px_per_minimap_px is missing), so Helix cannot tell "
                f"whether the camera scrolls there. {watched}. Or measure the number and write it into {file}. It is the "
                "distance of two places in the game's picture, divided by their distance on the minimap. That helps only on a "
                f"small map, which fits whole into the game's {GAME_PICTURE[0]}x{GAME_PICTURE[1]} pixels.")
    width, height = (round(side * scale) for side in plan.minimap_size)
    if width <= GAME_PICTURE[0] and height <= GAME_PICTURE[1]:
        return None
    return (f"The camera scrolls on this map: it is {width}x{height} pixels big and the game shows "
            f"{GAME_PICTURE[0]}x{GAME_PICTURE[1]}. While the camera moves, Helix can miss a window that opens, the bot test "
            f"too, so nobody may leave a run alone here (H240). {watched}, or choose a map whose "
            f"minimap is at most {int(GAME_PICTURE[0] / scale)}x{int(GAME_PICTURE[1] / scale)} pixels.")


def _see(p: StartParts) -> StopReport | None:
    """Step b: the newest picture shows the game free and readable, and the watch has looked for as long as an unknown
    window needs to count, so one that was there all along has had its time."""
    clock = p.run.clock
    began = clock.now_ns()
    until = began + _ns(SEE_S)
    first_ns: int | None = None
    newest: HudState | None = None
    deaths = 0
    while clock.now_ns() < until:
        if p.stopped():
            return _CANCELLED
        state = p.hud.wait_newer(began if newest is None else newest.t_ns, _SLICE_S)
        if state is None:
            clock.sleep(_READ_S)
            continue
        newest = state
        first_ns = state.t_ns if first_ns is None else first_ns
        deaths = deaths + 1 if state.dead is True else 0
        if deaths >= DEATHS_IN_A_ROW:
            break
        if can_start(state, clock.now_ns(), p.needs_mp) is None and state.t_ns - first_ns >= _ns(UNKNOWN_WINDOW_S):
            if state.level is not None and state.level != p.kit.level:
                p.run.log(f"The game shows level {state.level}, the profile says {p.kit.level}.", False)
            return None
    now = clock.now_ns()
    if newest is None or now - newest.t_ns > _ns(STATE_MAX_AGE_S):
        dead = p.safety.arm()  # a watch that did not start or broke says why itself; "no picture" would hide it
        p.safety.disarm()  # the run ends here either way
        if dead is not None and dead.reason == StopCause.WATCH_DEAD.reason:
            return dead
    return _not_seen(newest, now, p.needs_mp)


def _not_seen(state: HudState | None, now_ns: int, needs_mp: bool) -> StopReport:
    if state is not None and state.dead is True:
        return StopCause.DIED.report("The character is dead.")
    if state is not None:
        for over in state.overlays:
            if over.kind == "unknown" and state.t_ns - over.first_seen_ns >= _ns(UNKNOWN_WINDOW_S):
                x1, y1, x2, y2 = over.box
                return StopCause.UNKNOWN_WINDOW.report(
                    f"Something Helix does not know lies over the game, {x2 - x1}x{y2 - y1} pixels at ({x1}, {y1}). It may "
                    "be the game's bot test.")
        if not state.anchor_ok:
            return StopCause.UNKNOWN_WINDOW.report("The minimap or the HP and MP bars are covered or gone.")
    if state is None or now_ns - state.t_ns > _ns(STATE_MAX_AGE_S):
        return StopCause.HUD_UNREADABLE.report("No new picture of the game came.")
    missing = [name for name, value in (("the HP bar", state.hp), ("whether the character is alive", state.dead),
                                        ("the EXP number", state.exp), ("the MP bar", state.mp if needs_mp else 0.0))
               if value is None]
    if missing:
        return StopCause.HUD_UNREADABLE.report(f"Helix could not read {' and '.join(missing)}.")
    return StopCause.HUD_UNREADABLE.report(f"Helix has not seen the game free for {UNKNOWN_WINDOW_S:.0f} s.")


def _arm(p: StartParts) -> StopReport | None:
    """Step c: from here on a cause ends the run. A player watch that answers late still gets its 2 s."""
    clock = p.run.clock
    until = clock.now_ns() + _ns(WATCHES_S)
    while True:
        if p.stopped():
            return _CANCELLED
        now = clock.now_ns()
        first_beat = p.safety.first_beat_ns("watch")
        if first_beat is not None and now < min(first_beat, until) + _ns(PLAYER_LOOK_S):  # never past 7 s, on any clock
            pass
        elif p.safety.all_reported() or now >= until:
            return p.safety.arm()  # it names a watch that is silent, or a player who is there
        clock.sleep(_SLICE_S)


def _still_nobody_there(p: StartParts) -> StopReport | None:
    """Step d, after the watch for a person was armed, so that no touch falls between the two."""
    used = _pc_in_use(p.idle_seconds) if p.unattended else None
    return None if used is None else StopCause.HUMAN_INPUT.report(used)


def _to_the_front(p: StartParts) -> StopReport | None:
    """Step e, in every start: the first keys of the run."""
    front = p.focus.bring_to_front(p.focus_mode)
    if is_successful(front):
        return None
    if p.stopped():
        return _CANCELLED
    text = front.failure()
    return (StopCause.WATCH_DEAD if text == DEAF else StopCause.NO_FOCUS).report(text)


# --- the end ----------------------------------------------------------------------------------------------------------

def close_run(code: int, reason: str | None, trigger_source: str | None, *, detail: str, reached_ready: bool,
              hud: HudWatch | None, run_folder: Path, state_dir: Path = STATE_DIR,
              now_ns: Callable[[], int] = time.perf_counter_ns,
              end_sound: Callable[[], None] | None = None, keys_left: bool = False) -> FinalLook | None:
    """After the keys are up and `stop.json` is written: looks at the game, then takes the needs-a-look note away or
    writes the end into it. Never raises; after an error the note stays as it was, "running", and blocks the next start.
    None = the run ended before its start checks, so nobody looked. `keys_left`: a key may still be down for Windows, so
    she may walk or attack on; that always calls somebody, whatever ended the run."""
    look: FinalLook | None = None
    mine, sound = True, keys_left
    try:
        if reached_ready:
            look = (FinalLook(False, 0, "not clear: no fresh picture", None) if hud is None
                    else take_final_look(hud, run_folder, now_ns=now_ns))
        asked = stop_asked(state_dir)  # after the look, whatever ended the run: a stop that came second is in no source
        if not asked and not keys_left and restart_rule(code, reason, trigger_source, look) == "may_restart":
            wrote = remove_needs_look(run_folder, state_dir)
        else:
            words = detail or ("An agent asked for the stop." if asked else _words(code, reason))
            wrote = complete_needs_look(run_folder, code, reason, words, look.text if look else "",
                                        look.picture if look else None, state_dir)
            sound = True
        if not is_successful(wrote):
            _logger.error("the end of the run (exit %s, %s) is not in the note: %s", code, reason, wrote.failure())
            mine = wrote.failure() != OTHER_RUN  # then the stop file may be meant for that other run too
    except Exception:
        _logger.exception("the end of the run (exit %s, %s) could not be written", code, reason)
    finally:
        if mine:  # right after the note: later it could be the stop file of a run that has started meanwhile
            gone = remove_stop_file(state_dir)
            if not is_successful(gone):
                _logger.error("%s", gone.failure())
    if sound:
        (end_sound or play_end_sound)()  # last, because it takes up to 3 s
    return look


def _words(code: int, reason: str | None) -> str:
    """For an end that brought no sentence of its own."""
    if reason is None:
        return f"The run crashed or ended without a reason (exit {code})."
    return f"The run ended with {reason} (exit {code})."
