"""What the app says about the end of a run, or about one that did not start (DES-B7 2.7; H151, H196): first what
happened, then what Hong can do. No Tk, and no exit code, reason word or command in any sentence. `happenedText` and
`lookText` say the same end again in the panel about a run nobody has looked at (2.5).

`endedText` finds the sentence: `stop.json`'s `detail` (the farm's own words for its end) wins over the reason, the
reason over the exit code. The farm's causes (`StopCause`, src/farm/safety.py) are typed here as words, so that the window
does not load the farm's packages for them; a cause without an entry still shows its `detail`."""
import json
import re
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NamedTuple

from src.route import session
from src.route.bad_picture import BAD_PICTURE_STOP_S

if TYPE_CHECKING:
    from src.farm.needs_look import NeedsLook

DETAILS_STEP = "Press History"  # what he does to see the messages; every sentence that sends him there is built with it
COUNT_PARTY_TEXT = "Also count party members as other players"  # PD194-D1, H124: the setting's checkbox, on by default

_DETAILS_STEP_INSIDE = DETAILS_STEP[0].lower() + DETAILS_STEP[1:]  # inside a sentence
_SEE_DETAILS = f"{DETAILS_STEP} to see the details."
LOOKED_BUTTON_TEXT = "I have looked at the game"  # the panel's button
_LOOKED_BUTTON = f'"{LOOKED_BUTTON_TEXT}"'
_LOOK_FIRST = f"Look at the game, then press {_LOOKED_BUTTON}."
LOOK_FIRST_TEXT = f"Look at the game first, then press {_LOOKED_BUTTON}."  # why Start is grey
_NOT_STARTED = "Not started:"  # a sentence that begins so stands without `Ended:` or `Could not start:` before it

UNEXPECTED_END_TEXT = f"Ended: The run stopped unexpectedly. {_SEE_DETAILS}"  # the run's thread ended and said nothing


class _End(NamedTuple):
    happened: str
    advice: str = ""


_MOVE_ON = "Press Start to run again."
_CLICKED_THE_APP = _End("You clicked this app, so the run stopped.", _MOVE_ON)
_ANOTHER_PROGRAM = _End("Another program asked this run to stop.", _LOOK_FIRST)
_WINDOW_CLOSES = _End("")  # the app goes away after the cleanup: nothing to show
_ON_PURPOSE = {  # exit 0: `ended`'s "<reason>/<source>"
    "max_laps": _End("All laps are done."),  # whatever the source: a stop that lands with the last lap changes nothing
    "plan_done": _End("The measurement is finished."),
    "stopped/timer": _End("The time limit was reached."),
    "stopped/hotkey": _End("You pressed F12."),
    "stopped/button": _End("You pressed Stop."),
    "stopped/sigint": _End("The run was stopped with Ctrl+C in its console."),  # a run from the command line
    "stopped/app_focus": _CLICKED_THE_APP,
    "stopped/agent": _ANOTHER_PROGRAM,
    "stopped/window_close": _WINDOW_CLOSES,
    "cancelled/hotkey": _End("You pressed F12 before the first key."),
    "cancelled/button": _End("You pressed Stop before the first key."),
    "cancelled/sigint": _End("The run was stopped with Ctrl+C before the first key."),
    "cancelled/app_focus": _CLICKED_THE_APP,
    "cancelled/agent": _ANOTHER_PROGRAM,
    "cancelled/window_close": _WINDOW_CLOSES,
    "cancelled/countdown_focus": _End(f"{_NOT_STARTED} the game was not in front when the countdown ended.",
                                      "Press Start, then click the game before the countdown ends."),
}
# Every farm run may have pressed keys by then: the arrows that prove the game has the keyboard go out while `starting`,
# also when he clicks the game himself (`FocusKeeper._prove`, src/farm/focus.py)
_ON_PURPOSE_FARM = _ON_PURPOSE | {
    "cancelled/hotkey": _End("You pressed F12 before the bot began to farm."),
    "cancelled/button": _End("You pressed Stop before the bot began to farm."),
    "cancelled/sigint": _End("The run was stopped with Ctrl+C before the bot began to farm."),
}
_ON_PURPOSE_AUTO = _ON_PURPOSE_FARM | {  # a farm run that brings the game to the front itself: no countdown, no click
    "cancelled/countdown_focus": _End(f"{_NOT_STARTED} this Helix window was in front instead of the game.",
                                      "Press Start, then take your hands off the mouse and the keyboard."),
}

# The numbers are the walker's own constants. A reason whose sentence needs the run folder is worked out in `_by_reason`.
_LINK_DOWN = _End("The keyboard board stopped answering.",
                  "Check that the board has power and that Windows shows it as connected, then press Start.")
_FAILED = _End("Helix itself failed during the run.", f"{DETAILS_STEP} and send the text to Claude.")
_BAD_MINIMAP = _End(f"The minimap picture was unusable for {BAD_PICTURE_STOP_S:g} s in a row.",
                    "Check that the minimap is open, not covered and has its old size.")
_UNREACHED = _End(f"The character did not reach {{stop}} in {session.FAILED_LEGS_STOP} tries of "
                  f"{session.LEG_TIMEOUT_S:g} s each.",
                  "Check that the game is in front and that nothing holds the character, or move that stop in the map "
                  "editor.")
_NO_ROUTE = _End("The map has no route to a rune, so the bot could not go to it and the run stopped.",
                 "Add a node near the rune in the map editor.")
_OTHER_PLAYER = _End("Another player was seen on the map.",
                     "Press Start again when you are alone on the map, or change the channel first. If it was a member of "
                     f'your party, untick "{COUNT_PARTY_TEXT}" before you press Start.')
_NO_KEY_WHILE_DOWN = " No key was sent while it was down."
_FOR_SAFETY = "The run stopped for safety."  # a farm's end whose own words are missing
_BY_REASON = {  # stop.json's reason, whatever the exit code
    "link_down": _LINK_DOWN,
    session.NO_WAY: _End("This class cannot walk every leg of the map.",
                         "Open the map in the map editor. It marks the place without a way, and every place where it "
                         "needs an answer from you."),
    "farm_file": _End("The farm points of this map cannot be used.",
                      "Ask Claude to correct the farm points of this map."),
    "error": _FAILED,
    "off_map": _End("The character stood at a place the map does not know.",
                    f"{DETAILS_STEP}: if a line there names a floor that the map draws too high or too low, mend that floor. "
                    "Else check that the right map is chosen and that the character is on it. If both are right, open "
                    "the map in the map editor: a floor may be missing or at the wrong height."),
    "off_graph": _End("The character stood at a place from where the map has no way on.",
                      "Add a node there in the map editor."),
    "no_position": _End("The character was not found on the minimap any more.",
                        "Check that the minimap is open and not covered."),
    "bad_minimap": _BAD_MINIMAP,
    "capture_broken": _End("Helix's screen capture stopped working{error} and starting it again kept failing, so the run "
                           f"stopped.{_NO_KEY_WHILE_DOWN}",
                           "Close Helix and start it again if the minimap does not come back."),
    "unreached": _UNREACHED,
    "no_route": _NO_ROUTE,
    session.OTHER_PLAYER: _OTHER_PLAYER,  # a plain walk ends with it too (H164), and then without a `detail`
    "died": _End(_FOR_SAFETY, "Revive the character, bring it back to the map, then press Start."),
    "unknown_window": _End(
        _FOR_SAFETY, "Look at the game now. If it shows a test, answer it yourself at once: Helix cannot do that. Then "
                     f"press {_LOOKED_BUTTON}."),
    "human_input": _End(
        _FOR_SAFETY, "The bot stops at any touch of the mouse or the keyboard. To go on, press Start and take your hands "
                     "off."),
    "focus_lost": _End(
        _FOR_SAFETY, "Close or move whatever came in front of the game, then press Start."),
    "no_focus": _End(_FOR_SAFETY, "Click the game once, then this app, and press Start."),
    "no_exp": _End(
        _FOR_SAFETY, "Check that monsters are there, that the attack key is right and that the character is not stuck."),
    "rune_unsolved": _End(_FOR_SAFETY, "Solve the rune by hand, then press Start."),
    "supplies": _End(
        _FOR_SAFETY, "Fill up the potions and check the potion key in the profile."),
    "hud_unreadable": _End(
        _FOR_SAFETY, "Check that the whole game is visible, with its status bar at the bottom."),
    "watch_dead": _End(
        _FOR_SAFETY, f"Press Start again. If it comes back, {_DETAILS_STEP_INSIDE} and send the text to Claude."),
}
_BY_CODE = {  # an end without a reason of its own (walk.py's list of exit codes)
    1: _LINK_DOWN,
    2: _End("The folder for this run could not be written.", f"Check that the disk is not full. {_SEE_DETAILS}"),
    3: _End("The minimap or the character on it was not found.",
            f"Show the game with its minimap on the captured monitor, then press Start. {_SEE_DETAILS}"),
    4: _End("The keyboard board did not connect.",
            f"Check that the board has power and that Bluetooth is on, then press Start. {_SEE_DETAILS}"),
    6: _FAILED,
    7: _FAILED,
    9: _End("Helix could not listen for the F12 key.", f"Close Helix and start it again. {_SEE_DETAILS}"),
    12: _BAD_MINIMAP,
    13: _UNREACHED,
    14: _NO_ROUTE,
    15: _OTHER_PLAYER,
}
_WRONG_FIRMWARE = _End("The program on the keyboard board does not fit this version of Helix.",
                       "Ask Claude to update the board.")
_FIRMWARE_ERRORS = ("The board has older firmware", "The board has newer firmware")  # `src/input/link.py` words them
_NOT_LOADED = "The map, the route or the picture of the character did not load."
LOOK_BEFORE_START_TEXT = f"{_NOT_STARTED} look at the game first, then press {_LOOKED_BUTTON}."
_LOOK_BEFORE_START = _End(LOOK_BEFORE_START_TEXT)
_UNKNOWN = _End("The run ended for a reason this window does not know.", _SEE_DETAILS)

STOP_FILE = "stop.json"  # the run folder's stop record (session.py `_STOP`)
SESSION_FILE = "session.json"  # its settings (session.py `_SESSION`)
_SIZE_ERROR_RE = re.compile(r"it was (\d+x\d+) pixels, it is now (\d+x\d+)")  # `session.size_change_error` words it
# What the session puts before the text of an early return
_ERROR_FRONT_RE = re.compile(r"^error: (?:connect failed: |no first frame: |character not found on the minimap: )?")
# " (REJECTED)", " (error 5)" or " (docs/...)" in a `detail`: true, but no words for a person
_CODE_NAME_RE = re.compile(r" \((?:[A-Z_]{5,}|error -?\d+|docs/[^)]*)\)")
_ERROR_BEHIND_RE = re.compile(r" stopped working: .*", re.DOTALL)
_FARM_PATH_RE = re.compile(r"^.*?\.farm\.json: ")
_FARM_REPAIR = "\nHow to fix it:"
_FARM_PROBLEM = "  - "
_FARM_WHERE = "the farm points: "  # in front of a problem that belongs to no one stop (`_FARM_FILE`, src/farm/plan.py)
# A farm run ends at any touch once Helix checks the game picture (DES-B6b 1.3), so he has read it before that: these
# texts stand from the ready line on. The pairs are (the game comes to the front by itself, he clicks it himself).
_ANY_TOUCH = "any touch stops the bot."
_HANDS_OFF = f"your hands off the mouse and the keyboard: {_ANY_TOUCH}"
# Told before and during every farm run started here, because a person watches it (H252)
_WATCH_IT = ("Watch the game until the run ends: Helix may miss a bot test (Lie Detector) that looks different from the ones "
             "it knows. If you see one, press F12.")
_FARM_TEXTS = {
    "ready": (f"Ready. Press Start, then take {_HANDS_OFF} Helix brings the game to the front by itself. {_WATCH_IT}",
              f"Ready. Press Start, click the game before the countdown ends, then take {_HANDS_OFF} {_WATCH_IT}"),
    "connecting": ("Connecting to the board. Take your hands off the mouse and the keyboard now: " + _ANY_TOUCH,
                   "Connecting to the board. After that a countdown starts: click the game then."),
    "starting": (f"Starting: Helix checks the game picture and brings the game to the front. Keep {_HANDS_OFF}",
                 f"Starting: Helix checks the game picture. Keep {_HANDS_OFF}"),
    "running": (f"Running. Keep {_HANDS_OFF} {_WATCH_IT}",) * 2,
}
FARM_CLICK_TEXT = f"Click the game now, then take {_HANDS_OFF}"  # in front of the countdown's numbers


def farmText(state: Literal["ready", "connecting", "starting", "running"], auto: bool) -> str:
    """The status line of a farm run in `state`. `auto`: Helix brings the game to the front itself."""
    return _FARM_TEXTS[state][0 if auto else 1]


# Words of a refusal that itself says what Hong can do; the farm points are then not what is wrong. The first two are
# of `src/farm/start.py`, the others of `src/farm/plan.py`.
_NAMES_ITS_REPAIR = ("the game shows", "Helix has no picture of the minimap", "in the map editor and save the map",
                     "Start the run again")
_MORE_PROBLEMS_RE = re.compile(r"\.\.\. and (\d+) more")  # the last line of a list that was cut


# What the panel says about the look at the game after the end, by the start of `NeedsLook.look` (src/farm/run_end.py)
_LOOKS = (
    ("clear", "In the 2 s after the end nothing lay over the game."),
    ("not clear: window", "In the 2 s after the end a window lay over the game."),
    ("not clear: covered", "In the 2 s after the end a part of the game's display was covered."),
    ("not clear: no fresh picture", "After the end no new picture of the game came."),
    ("not clear: the pictures stopped", "After the end no new picture of the game came."),
    ("not clear: the character is dead", "The character was dead at the end."),
    ("not clear: cannot tell", "Helix could not see whether the character was alive."),
)
_LOOK_NOT_CLEAR = "The look at the game after the end was not clear."
_COVERED_TOO = "; something lay over the game"
_AGENT_ASKED = "An agent asked for the stop."  # `close_run` (src/farm/start.py) words it, whatever else ended the run
_WITH_CODE = "(exit "  # in what `close_run` writes for an end without words of its own: no sentence for Hong
_AS_PLANNED = "The run had ended as planned."
_WINDOW_CLOSED = "The Helix window was closed."


def endedText(code: int | None, text: str, folder: Path | None, first_error: str, *, looks: bool, ran: bool,
              farm: bool = False, auto: bool = False) -> str:
    """The status line for a run that has ended ("" when the app is closing). `code` and `text` are the `ended` event's:
    `text` is `"<stop.json's reason, or none>/<source of the first stop, or empty>"`, and with no code the text of the
    exception that left the run. `folder` is the run folder. `first_error` is this run's first line "error: ...", in
    which the session says why it ends early, "" for none. `looks`: the needs-a-look file exists, so the next Start
    waits for a person. `ran`: a `running` event came. `farm`: it was a farm run; `auto`: one that brings the game to the
    front itself."""
    if code is None:
        end = _End(_sentence(text), _SEE_DETAILS)
    else:
        record = {} if folder is None else readRecord(folder / STOP_FILE)
        own, keys = _keys_left(record.get("detail"))
        end = _end(code, text, {**record, "detail": own}, folder, first_error, looks, farm, auto)
        if keys and end.happened:
            end = end._replace(happened=f"{end.happened} {keys}")
    if not end.happened:
        return ""
    parts = [end.happened, end.advice]
    if looks and not any(_LOOKED_BUTTON in part for part in parts):
        parts.insert(1, _LOOK_FIRST)  # before an advice that ends in "press Start": Start is grey until that click
    said = " ".join(part for part in parts if part)
    if said.startswith(_NOT_STARTED):
        return said
    return f"{'Ended' if ran or not code else 'Could not start'}: {said}"


def unexpectedEndText(looks: bool) -> str:
    """The status line when the run's thread ended and said nothing. `looks` as in `endedText`."""
    return f"{UNEXPECTED_END_TEXT} {_LOOK_FIRST}" if looks else UNEXPECTED_END_TEXT


def happenedText(needs: "NeedsLook") -> str:
    """What ended the farm run of a note with state "ended", for the panel: `endedText`'s sentence without its beginning
    and without advice, from the note and the run folder. Keys that a lost link left down are named: it is the one thing
    he has to do before he types anything."""
    own, keys = _keys_left(needs.detail)
    said = _happened(needs, own)
    return f"{said} {keys}" if keys else said


def _happened(needs: "NeedsLook", detail: str) -> str:
    """`detail`: the note's, without the keys."""
    if detail == _AGENT_ASKED:
        return detail
    folder = Path(needs.run_folder)
    record = readRecord(folder / STOP_FILE)
    if not record:
        if detail and _WITH_CODE not in detail:
            record = {"detail": detail}
        elif needs.code == 0:
            return _AS_PLANNED
    if needs.code is None:
        return _FOR_SAFETY
    return _from_folder(needs.code, needs.reason, record, folder, farm_run=True)


def savedEndText(code: int | None, reason: str | None, folder: Path) -> str:
    """Why a saved run ended, for its replay: `endedText`'s sentence without advice, which was for that moment. `code` and
    `reason` are those of the step log's `end` line; a simulated run writes no code there, so its reason alone tells."""
    said = _from_folder(code or 0, reason, readRecord(folder / STOP_FILE), folder)
    return f"{'Could not start' if code == 5 else 'Ended'}: {said}"


def _from_folder(code: int, reason: str | None, record: dict, folder: Path, farm_run: bool = False) -> str:
    """What happened, from the run folder alone. `record`: its stop.json, or what stands in for it. `farm_run`: known to
    be one, also when session.json can't say so."""
    farm = readRecord(folder / SESSION_FILE).get("farm")
    auto = isinstance(farm, dict) and farm.get("focus") == "auto"
    ended_by = f"{reason or 'none'}/{record.get('trigger_source') or ''}"
    record = {**record, "detail": _keys_left(record.get("detail"))[0]}
    said = _end(code, ended_by, record, folder, "", looks=False, farm=farm_run or isinstance(farm, dict),
                auto=auto).happened
    return _sentence(said.removeprefix(_NOT_STARTED)) if said else _WINDOW_CLOSED


def _keys_left(detail: object) -> tuple[str, str]:
    """A `detail` in two: the run's own words, and what the session puts behind them when the Bluetooth link broke and
    its repair could not lift every key (`RunSession._keys_left`), without the reason in brackets; "" for either."""
    if not isinstance(detail, str):
        return "", ""
    own, found, keys = detail.partition(session.KEYS_LEFT)
    return own, f"{session.KEYS_LEFT}{keys.partition(' (')[0]}. {session.PRESS_KEYS}" if found else ""


def lookText(look: str) -> str:
    """The panel's sentence for `NeedsLook.look`, which is written for agents; "" when nobody looked."""
    if not look:
        return ""
    said = next((text for start, text in _LOOKS if look.startswith(start)), _LOOK_NOT_CLEAR)
    return f"{said} Something lay over the game as well." if look.endswith(_COVERED_TOO) else said


def detailText(detail: str) -> str:
    """A `detail` for the status line: one sentence without the names and numbers that only mean something in the code.
    The whole text is in the messages, because the session logs it."""
    return _sentence(_CODE_NAME_RE.sub("", _ERROR_BEHIND_RE.sub(" stopped working", detail)))


def farmSentence(text: str) -> str:
    """What is wrong with a farm file, from a text of `src/farm/plan.py` or of the start checks: the first problem and
    how many more there are, without the file's path and without the commands that are there for an agent."""
    body = text.split(_FARM_REPAIR)[0]
    problems = [line.removeprefix(_FARM_PROBLEM) for line in body.split("\n") if line.startswith(_FARM_PROBLEM)]
    if not problems:
        problems = [_without_command(line) for line in body.split("\n") if line.strip()]
    cut = _MORE_PROBLEMS_RE.fullmatch(problems[-1]) if problems else None
    more = len(problems) - 1 + (int(cut[1]) - 1 if cut else 0)
    first = _full_stop(problems[0]) if problems else ""
    return f"{first} And {more} more: {_DETAILS_STEP_INSIDE}." if more > 0 else first


def _without_command(line: str) -> str:
    """The command always stands in the last sentence, so everything from that sentence on goes."""
    said = _FARM_PATH_RE.sub("", line).removeprefix(_FARM_WHERE).split(";")[0]
    before, command, _ = said.partition("python ")
    return before[:before.rfind(". ") + 1] if command else said


def _end(code: int, text: str, record: dict, folder: Path | None, first_error: str, looks: bool, farm: bool,
         auto: bool) -> _End:
    """`record` is the run folder's stop.json, empty when there is none."""
    reason = text.partition("/")[0]
    detail = record.get("detail")
    if isinstance(detail, str) and detail:
        said = farmSentence(detail) if reason == "farm_file" else detail
        advice = _BY_REASON[reason].advice if reason in _BY_REASON else ""
        if reason == "farm_file" and any(words in said for words in _NAMES_ITS_REPAIR):
            advice = ""
        return _End(detailText(said), advice)
    if reason in _BY_REASON:
        return _by_reason(reason, record, folder, farm)
    if code == 0:
        table = _ON_PURPOSE_AUTO if auto else _ON_PURPOSE_FARM if farm else _ON_PURPOSE
        return table.get(reason) or table.get(text) or _UNKNOWN
    said_first = _ERROR_FRONT_RE.sub("", first_error)
    if code == 4 and said_first.startswith(_FIRMWARE_ERRORS):
        return _WRONG_FIRMWARE
    if code == 5:
        return _LOOK_BEFORE_START if looks else _not_loaded(said_first)
    return _with_stop(_BY_CODE.get(code, _UNKNOWN), record)


def _by_reason(reason: str, record: dict, folder: Path | None, farm: bool) -> _End:
    """The table's sentence, with what the run folder knows of this end filled in."""
    end = _BY_REASON[reason]
    error = record.get("error")
    error = error if isinstance(error, str) else ""
    if reason == session.NO_WAY and error:
        return end._replace(happened=_sentence(error))  # it names both stops
    if reason == "capture_broken":
        happened = end.happened.format(error=f" ({error})" if error else "")
        # A farm run may still press keys on a picture up to 2 s old (`STATE_MAX_AGE_S`, src/farm/safety.py)
        return end._replace(happened=happened.removesuffix(_NO_KEY_WHILE_DOWN) if farm else happened)
    if reason == "bad_minimap" and (sizes := _SIZE_ERROR_RE.search(error)):
        return end._replace(happened=f"The minimap changed size during the run: it was {sizes[1]}, now it is {sizes[2]}.")
    if reason == session.OTHER_PLAYER and (seen := _other_player_seen(folder)):
        return end._replace(happened=f"Helix saw another player on this map at {seen}, so it stopped the walk and let go "
                                     "of the keys.")
    return _with_stop(end, record)


def _with_stop(end: _End, record: dict) -> _End:
    """The number of the stop she did not reach, from 1 as everywhere Hong sees one."""
    stop = record.get("stop")
    named = f"stop {stop}" if isinstance(stop, int) else "its next stop"
    return end._replace(happened=end.happened.format(stop=named))


def _not_loaded(said_first: str) -> _End:
    """Exit 5 without a reason: the session's own line says what is wrong. A map file with bad lines has a text of many
    lines, of which only the first is shown."""
    first, _, rest = said_first.partition("\n")
    advice = "Repair what the sentence names, then press Start."
    return _End(_sentence(first.split(";")[0]) if first else _NOT_LOADED, f"{advice} {_SEE_DETAILS}" if rest else advice)


def readRecord(path: Path) -> dict:
    """The JSON object of a run folder's file; empty when there is no such file or no object in it."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def _other_player_seen(folder: Path | None) -> str:
    """`HH:MM:SS`, local, of the first "joined" line of the run folder's players.jsonl (the one that asked for the stop),
    or "" when there is no folder, no such file, or no time to read in it."""
    if folder is None:
        return ""
    try:
        with open(folder / session.PLAYERS_FILE, encoding="utf-8") as file:
            for line in file:
                record = json.loads(line)
                if record.get("event") == "joined":
                    return f"{datetime.fromisoformat(record.get('wall_utc')).astimezone():%H:%M:%S}"
    except (OSError, OverflowError, ValueError, TypeError, AttributeError):  # OSError also: a date outside local time
        return ""
    return ""


def _sentence(text: str) -> str:
    text = _full_stop(text)
    return text[:1].upper() + text[1:]


def _full_stop(text: str) -> str:
    text = text.strip()
    return text if text.endswith(("?", "!")) else f"{text.rstrip('.')}."
