"""DES-B7 unit A1: what the app says about the end of a run (`src/gui/run_texts.py`, spec 2.7 and `farmSentence` of 2.3).
Every sentence is typed out here once; `test_route_tab.py` has the tab's
side, `test_route_tab_no_way.py` the map a class cannot walk."""
import json
import re
from datetime import datetime, timedelta, timezone

import pytest
from returns.result import Failure

from src.farm import plan as farm_plan
from src.farm.needs_look import NeedsLook
from src.farm.safety import StopCause
from src.farm.start import _words
from src.gui import run_texts
from src.gui.run_texts import detailText, endedText, farmSentence, happenedText, lookText, savedEndText
from src.input.link import VER, InputError, _wrong_version
from src.route import session

DETAILS = "Press History to see the details."
LOOK = 'Look at the game, then press "I have looked at the game".'
CLICKED = "Ended: You clicked this app, so the run stopped. Press Start to run again."
OTHER_ADVICE = ("Press Start again when you are alone on the map, or change the channel first. If it was a member of your "
                'party, untick "Also count party members as other players" before you press Start.')


def _ended(code, text, folder=None, first_error="", *, looks=False, ran=True, farm=False, auto=False):
    return endedText(code, text, folder, first_error, looks=looks, ran=ran, farm=farm, auto=auto)


@pytest.fixture
def stopped(tmp_path):
    """`stopped(code, reason, **keys)`: the sentence for a run whose stop.json has the reason and the keys."""
    def end(code, reason, **keys):
        (tmp_path / "stop.json").write_text(json.dumps({"reason": reason, **keys}), encoding="utf-8")
        return _ended(code, f"{reason}/", tmp_path)

    return end


@pytest.mark.parametrize("text, walk, auto", [
    ("max_laps/", "Ended: All laps are done.", None),
    ("max_laps/hotkey", "Ended: All laps are done.", None),  # a stop that lands as the last lap ends
    ("plan_done/", "Ended: The measurement is finished.", None),
    ("stopped/timer", "Ended: The time limit was reached.", None),
    ("stopped/hotkey", "Ended: You pressed F12.", None),
    ("stopped/button", "Ended: You pressed Stop.", None),
    ("stopped/app_focus", CLICKED, None),
    ("cancelled/app_focus", CLICKED, None),
    ("stopped/agent", f"Ended: Another program asked this run to stop. {LOOK}", None),
    ("cancelled/agent", f"Ended: Another program asked this run to stop. {LOOK}", None),
    ("stopped/window_close", "", None),
    ("cancelled/window_close", "", None),
    ("cancelled/hotkey", "Ended: You pressed F12 before the first key.",
     "Ended: You pressed F12 before the bot began to farm."),
    ("cancelled/button", "Ended: You pressed Stop before the first key.",
     "Ended: You pressed Stop before the bot began to farm."),
    ("cancelled/countdown_focus", "Not started: the game was not in front when the countdown ended. Press Start, then "
                                  "click the game before the countdown ends.",
     "Not started: this Helix window was in front instead of the game. Press Start, then take your hands off the mouse "
     "and the keyboard."),
])
def test_cancelled_and_not_started_read_as_one_sentence(text, walk, auto):
    assert _ended(0, text, ran=False) == walk
    assert _ended(0, text, ran=False, auto=True) == (auto or walk)


@pytest.mark.parametrize("code, reason, happened, advice", [
    (1, "link_down", "The keyboard board stopped answering.",
     "Check that the board has power and that Windows shows it as connected, then press Start."),
    (5, "no_way", "This class cannot walk every leg of the map.",
     "Open the map in the map editor. It marks the place without a way, and every place where it needs an answer "
     "from you."),
    (5, "farm_file", "The farm points of this map cannot be used.", "Ask Claude to correct the farm points of this map."),
    (6, "error", "Helix itself failed during the run.", "Press History and send the text to Claude."),
    (7, "error", "Helix itself failed during the run.", "Press History and send the text to Claude."),
    (10, "off_map", "The character stood at a place the map does not know.",
     "Press History: if a line there names a floor that the map draws too high or too low, mend that floor. Else check that "
     "the right map is chosen and that the character is on it. If both are right, open the map in the map editor: a floor "
     "may be missing or at the wrong height."),
    (10, "off_graph", "The character stood at a place from where the map has no way on.",
     "Add a node there in the map editor."),
    (10, "no_position", "The character was not found on the minimap any more.",
     "Check that the minimap is open and not covered."),
    (12, "bad_minimap", "The minimap picture was unusable for 10 s in a row.",
     "Check that the minimap is open, not covered and has its old size."),
    (12, "capture_broken", "Helix's screen capture stopped working and starting it again kept failing, so the run "
                           "stopped. No key was sent while it was down.",
     "Close Helix and start it again if the minimap does not come back."),
    (13, "unreached", "The character did not reach its next stop in 3 tries of 20 s each.",
     "Check that the game is in front and that nothing holds the character, or move that stop in the map editor."),
    (14, "no_route", "The map has no route to a rune, so the bot could not go to it and the run stopped.",
     "Add a node near the rune in the map editor."),
    (15, "other_player", "Another player was seen on the map.", OTHER_ADVICE),
    (20, "died", None, "Revive the character, bring it back to the map, then press Start."),
    (21, "unknown_window", None, "Look at the game now. If it shows a test, answer it yourself at once: Helix cannot do "
                                 'that. Then press "I have looked at the game".'),
    (23, "human_input", None, "The bot stops at any touch of the mouse or the keyboard. To go on, press Start and take "
                              "your hands off."),
    (24, "focus_lost", None, "Close or move whatever came in front of the game, then press Start."),
    (24, "no_focus", None, "Click the game once, then this app, and press Start."),
    (25, "no_exp", None, "Check that monsters are there, that the attack key is right and that the character is not "
                         "stuck."),
    (26, "rune_unsolved", None, "Solve the rune by hand, then press Start."),
    (27, "supplies", None, "Fill up the potions and check the potion key in the profile."),
    (28, "hud_unreadable", None, "Check that the whole game is visible, with its status bar at the bottom."),
    (29, "watch_dead", None, "Press Start again. If it comes back, press History and send the text to Claude."),
])
def test_every_code_and_reason_has_a_sentence(code, reason, happened, advice, stopped):
    """The reason decides, whatever the code. A farm's end brings its own words (`detail`); without them the run stopped
    for safety."""
    said = f"Ended: {happened or 'The run stopped for safety.'} {advice}"
    assert _ended(code, f"{reason}/") == _ended(0, f"{reason}/hotkey") == said
    if reason not in ("farm_file", "no_way"):  # their words have tests of their own
        assert stopped(code, reason, detail="something new happened") == f"Ended: Something new happened. {advice}"


def test_no_stop_cause_of_the_farm_is_without_advice(stopped):
    for cause in StopCause:
        assert stopped(cause.code, cause.reason, detail="X happened.") != "Ended: X happened.", cause


def test_a_reason_nobody_knows_shows_its_detail_or_sends_to_the_details(stopped):
    assert stopped(30, "something_new", detail="The moon fell down.") == "Ended: The moon fell down."
    unknown = f"Ended: The run ended for a reason this window does not know. {DETAILS}"
    assert _ended(30, "something_new/") == _ended(0, "stopped/") == _ended(0, "none/") == unknown


@pytest.mark.parametrize("code, reason", [(12, "bad_minimap"), (13, "unreached"), (14, "no_route"), (15, "other_player"),
                                          (1, "link_down"), (6, "error"), (7, "error")])
def test_a_code_without_its_reason_reads_the_same(code, reason):
    assert _ended(code, "none/") == _ended(code, f"{reason}/")


@pytest.mark.parametrize("code, reason, stop, sentence", [
    (0, "max_laps", {}, "Ended: All laps are done."),
    (0, "stopped", {"trigger_source": "timer"}, "Ended: The time limit was reached."),
    (13, "unreached", {"stop": 5}, "Ended: The character did not reach stop 5 in 3 tries of 20 s each."),
    (22, "unknown_window", {"detail": "a window lay over the game"}, "Ended: A window lay over the game."),
    (0, "stopped", {"trigger_source": "window_close"}, "Ended: The Helix window was closed."),
    (5, "farm_file", {"detail": "The farm file is damaged."}, "Could not start: The farm file is damaged."),
    (None, "max_laps", {}, "Ended: All laps are done."),  # a simulated run
    (None, None, {}, "Ended: The run ended for a reason this window does not know."),
])
def test_a_saved_run_says_why_it_ended_without_advice(tmp_path, code, reason, stop, sentence):
    (tmp_path / run_texts.STOP_FILE).write_text(json.dumps({"reason": reason, **stop}), encoding="utf-8")
    assert savedEndText(code, reason, tmp_path) == sentence


def test_ran_decides_between_ended_and_could_not_start(stopped):
    assert _ended(12, "bad_minimap/", ran=False).startswith("Could not start: The minimap picture was unusable")
    assert _ended(12, "bad_minimap/", ran=True).startswith("Ended: The minimap picture was unusable")
    assert _ended(0, "stopped/button", ran=False) == "Ended: You pressed Stop."


def test_stop_is_named_by_number(stopped):
    assert "did not reach stop 5 in 3 tries" in stopped(13, "unreached", stop=5)


def test_the_size_and_capture_ends_name_what_stop_json_knows(stopped, tmp_path):
    """The sizes are read back out of the session's own text, so a new wording there fails here."""
    sizes = stopped(12, "bad_minimap", error=session.size_change_error((162, 82), (170, 90)))
    assert sizes == ("Ended: The minimap changed size during the run: it was 162x82, now it is 170x90. Check that the "
                     "minimap is open, not covered and has its old size.")
    broken = stopped(12, "capture_broken", error="ValueError: Invalid {Region}")
    assert broken.startswith("Ended: Helix's screen capture stopped working (ValueError: Invalid {Region}) and starting")
    for damaged in ("not json", "[1]", '{"error": 5, "detail": 5, "stop": "x"}'):  # the sentence without it, no exception
        (tmp_path / "stop.json").write_text(damaged, encoding="utf-8")
        for code, text in ((12, "bad_minimap/"), (13, "unreached/"), (12, "capture_broken/")):
            assert _ended(code, text, tmp_path) == _ended(code, text)


# ---- another player (H164, H208) ---------------------------------------------------------------------------------------

def _joined(minute, event="joined"):
    """A line of players.jsonl, written in a zone one hour east of the PC's own, and its local HH:MM:SS: a reader that
    shows the stored hour fails on any PC."""
    local = datetime(2026, 12, 22, 14, minute, 7).astimezone()
    written = local.astimezone(timezone(local.utcoffset() + timedelta(hours=1)))
    return json.dumps({"event": event, "wall_utc": written.isoformat()}), local.strftime("%H:%M:%S")


def test_plain_walk_ended_by_another_player(tmp_path):
    """OTHERSTOP's own sentence names the time of the first "joined", the one that asked for the stop."""
    first, clock = _joined(3)
    players = tmp_path / session.PLAYERS_FILE
    players.write_text("\n".join([_joined(1, "left")[0], first, _joined(5)[0]]), encoding="utf-8")
    assert _ended(15, "other_player/other_player", tmp_path) == (
        f"Ended: Helix saw another player on this map at {clock}, so it stopped the walk and let go of the keys. "
        f"{OTHER_ADVICE}")
    plain = f"Ended: Another player was seen on the map. {OTHER_ADVICE}"
    for damaged in ("", "not json", "[1]", '{"event": "joined"}', '{"event": "joined", "wall_utc": "not a time"}',
                    '{"event": "joined", "wall_utc": "1900-01-01T00:00:00+00:00"}'):  # Windows has no local time for it
        players.write_text(damaged, encoding="utf-8")
        assert _ended(15, "other_player/other_player", tmp_path) == plain, damaged
    assert _ended(15, "other_player/other_player", tmp_path / "never_made") == plain


# ---- ends before the first step, which have no reason ----------------------------------------------------------------

@pytest.mark.parametrize("line, happened", [
    ("error: route graph: the ropes; and more", "Route graph: the ropes."),
    ("error: character not found on the minimap: too dark", "Too dark."),
])
def test_exit_5_names_the_first_error_line(line, happened):
    assert _ended(5, "none/", None, line, ran=False) == (
        f"Could not start: {happened} Repair what the sentence names, then press Start.")


def test_exit_5_without_a_line_or_with_a_long_one():
    assert _ended(5, "none/", ran=False) == ("Could not start: The map, the route or the picture of the character did not "
                                             "load. Repair what the sentence names, then press Start.")
    long = "error: cannot load map a.csv: Fix the 2 problems below.\n\nline 3: x\nline 4: y"
    assert _ended(5, "none/", None, long, ran=False) == (
        "Could not start: Cannot load map a.csv: Fix the 2 problems below. Repair what the sentence names, then press "
        f"Start. {DETAILS}")


@pytest.mark.parametrize("code, sentence", [
    (2, "The folder for this run could not be written. Check that the disk is not full."),
    (3, "The minimap or the character on it was not found. Show the game with its minimap on the captured monitor, then "
        "press Start."),
    (4, "The keyboard board did not connect. Check that the board has power and that Bluetooth is on, then press Start."),
    (9, "Helix could not listen for the F12 key. Close Helix and start it again."),
])
def test_codes_2_3_4_9_keep_their_sentence_and_send_to_the_list(code, sentence):
    """The session's line is often a program error, so it stays in the list."""
    said = _ended(code, "none/", None, "error: connect failed: BleakError('x')", ran=False)
    assert said == f"Could not start: {sentence} {DETAILS}"


@pytest.mark.parametrize("board", [VER - 1, VER + 1])
def test_a_board_with_another_firmware_has_its_own_sentence(board):
    line = f"error: connect failed: {_wrong_version(board)}"
    assert _ended(4, "none/", None, line, ran=False) == (
        "Could not start: The program on the keyboard board does not fit this version of Helix. Ask Claude to update the "
        "board.")


def test_the_file_of_a_look_that_is_due_is_named_once():
    said = _ended(1, "link_down/", looks=True)  # Start is grey until he has looked, so that comes before "press Start"
    assert said.startswith(f"Ended: The keyboard board stopped answering. {LOOK} Check") and said.endswith("press Start.")
    assert _ended(0, "stopped/agent", looks=True).count("I have looked at the game") == 1
    assert _ended(0, "stopped/window_close", looks=True) == ""
    # the file appeared between Start and the session's own check, whose text names a folder
    assert _ended(5, "none/", None, "error: C:/x/needs_look.json is there", looks=True, ran=False) == (
        'Not started: look at the game first, then press "I have looked at the game".')


def test_an_exception_shows_its_text_as_before(tmp_path):
    assert _ended(None, "the run stopped unexpectedly: RuntimeError: x", tmp_path, ran=False) == (
        f"Ended: The run stopped unexpectedly: RuntimeError: x. {DETAILS}")
    assert run_texts.UNEXPECTED_END_TEXT == f"Ended: The run stopped unexpectedly. {DETAILS}"


# ---- a farm's own words ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("detail, shown", [
    ("The watch for other players stopped working: KeyError('x.y').", "The watch for other players stopped working."),
    ("the board stopped working (error 5)", "The board stopped working."),
    ("The board has older firmware (docs/flash.md). Flash it", "The board has older firmware. Flash it."),
    ("The HP (HP) bar was gone for 10 s, 30x20 pixels at (3, 4)!", "The HP (HP) bar was gone for 10 s, 30x20 pixels at "
                                                                   "(3, 4)!"),
])
def test_detail_text(detail, shown):
    assert detailText(detail) == shown


def test_no_board_error_name_reaches_the_status_line():
    for error in InputError:
        said = detailText(f"the board refused three key presses in a row ({error})")
        assert said == "The board refused three key presses in a row."


def _refusal(result):
    assert isinstance(result, Failure)
    return result.failure()


def test_no_farm_sentence_names_a_command(tmp_path, stopped):
    """Texts of `src/farm/plan.py` itself, so a new shape there fails here."""
    path = tmp_path / "my map.kanna.farm.json"
    texts = [_refusal(farm_plan.read_farm_file(path, "kanna"))]  # no such file
    for content in ("{", "[1]", '{"version": 99}', '{"version": 1}'):
        path.write_text(content, encoding="utf-8")
        texts.append(_refusal(farm_plan.read_farm_file(path, "kanna")))
    one_stop = farm_plan.FarmPlan("my map.csv", "0", (162, 61), "kanna", (), None, (), None)
    texts += [problem.text for problem in farm_plan.validate_farm(one_stop, None, None, None)]
    texts += [problem.text for problem in farm_plan._other_stops((), [(3, 4)], farm_plan._command("farm", "my map.csv", "k"))]
    assert len(texts) == 7
    for text in texts:
        said = farmSentence(text)
        assert not re.search(r"python|How to fix|tools/|--|\.json|[\\]", said) and len(said) > 20, (text, said)
        assert said.endswith(".") and "\n" not in said


@pytest.mark.parametrize("text, sentence", [
    ("C:/maps/a.kanna.farm.json: no farm points for this map and class.\nHow to fix it: make one with python x.",
     "no farm points for this map and class."),
    ("C:/maps/a.kanna.farm.json cannot be used:\n  - the map file a.csv has changed since these farm points were made\n"
     "How to fix it: run python tools/map_setup.py.", "the map file a.csv has changed since these farm points were made."),
    ("a cannot be used:\n  - first; as it is\n  - second\n  - ... and 3 more\nHow to fix it: x.",
     "first; as it is. And 4 more: press History."),
    ("This stop is not the same as in the map file. Make the farm points again with python tools/map_setup.py farm.\n"
     "The portal is outside.", "This stop is not the same as in the map file. And 1 more: press History."),
    ("Skill 'x' is unknown. Correct the name; then save.", "Skill 'x' is unknown. Correct the name."),
])
def test_farm_sentence_shows_the_first_problem_and_counts_the_others(text, sentence):
    assert farmSentence(text) == sentence


@pytest.mark.parametrize("detail", [  # src/farm/start.py, then a problem of src/farm/plan.py
    "These farm points are for a 162x61 minimap, the game shows 200x90. Go to the map of a.csv and open its whole minimap, or "
    "choose the map she stands on.",
    "Helix has no picture of the minimap to hold the farm points against. Open the minimap in the game.",
    f"The route: she cannot get to stop 3. Add a node on the way, {farm_plan._SAVE_MAP}",
])
def test_a_refusal_that_names_its_repair_does_not_send_him_to_claude(detail, stopped):
    assert stopped(5, "farm_file", detail=detail) == f"Ended: {detail}"


def test_a_farm_file_that_refuses_the_start(stopped):
    detail = "C:/a.kanna.farm.json cannot be used:\n  - the map file a.csv has changed\nHow to fix it: run python x."
    assert stopped(5, "farm_file", detail=detail) == (
        "Ended: The map file a.csv has changed. Ask Claude to correct the farm points of this map.")


# -- the panel about an end nobody has looked at (DES-B7 2.5) ---------------------------------------------------------------

@pytest.fixture
def noted(tmp_path):
    """`noted(code, reason, detail, stop, session)`: what the panel says for a note with these; no `stop` = no stop.json."""
    def say(code, reason, detail="", stop=None, session=None):
        for name, content in (("stop.json", stop), ("session.json", session)):
            (tmp_path / name).unlink(missing_ok=True)
            if content is not None:
                (tmp_path / name).write_text(json.dumps(content), encoding="utf-8")
        return happenedText(NeedsLook("ended", str(tmp_path), "", code, reason, detail, "", None))

    return say


@pytest.mark.parametrize("code, reason, detail, stop, said", [
    (20, "died", "She died.", {"reason": "died", "detail": "She died (HP_ZERO)."}, "She died."),
    (20, "died", "She died.", None, "She died."),  # stop.json was never written
    (20, "died", "The run ended with died (exit 20).", None, "The run stopped for safety."),
    (0, "stopped", "The run ended with stopped (exit 0).", None, "The run had ended as planned."),
    (0, "stopped", "The run ended with stopped (exit 0).", {"trigger_source": "timer"}, "The time limit was reached."),
    (0, "stopped", "An agent asked for the stop.", {"trigger_source": "timer"}, "An agent asked for the stop."),
    (0, "stopped", "", {"trigger_source": "window_close"}, "The Helix window was closed."),
    (0, "cancelled", "", {"trigger_source": "countdown_focus"}, "The game was not in front when the countdown ended."),
    (6, None, "The run crashed or ended without a reason (exit 6).", None, "Helix itself failed during the run."),
    (13, "unreached", "", {"stop": 5}, "The character did not reach stop 5 in 3 tries of 20 s each."),
    (None, None, "", None, "The run stopped for safety."),
])
def test_the_panel_says_what_happened_without_advice(code, reason, detail, stop, said, noted):
    assert noted(code, reason, detail, stop) == said


def test_a_farm_run_does_not_say_that_no_key_went_out_while_the_capture_was_down(noted):
    """It may still press keys on a picture up to 2 s old."""
    assert noted(12, "capture_broken", "", {"error": "OSError: gone"}) == (
        "Helix's screen capture stopped working (OSError: gone) and starting it again kept failing, so the run stopped.")
    assert "No key was sent while it was down." in _ended(12, "capture_broken/")


KEYS = ("These keys may still be down for Windows: left Alt, right arrow{why}. "
        "Press and release each of them once on this PC's own keyboard.")


@pytest.mark.parametrize("code, reason, own, said", [
    (1, "link_down", "", "The keyboard board stopped answering."),
    (20, "died", "She died.", "She died."),
    (0, "stopped", "", "You pressed F12."),
])
def test_keys_that_a_lost_link_left_down_are_named_beside_the_end(noted, tmp_path, code, reason, own, said):
    """The session puts them into `detail` (B4 2.7a), whose words would else stand in place of what ended the run."""
    detail = f"{own} {KEYS.format(why=' (the board did not come back: error -5)')}".strip()
    stop = {"reason": reason, "detail": detail, "trigger_source": "hotkey"}
    assert noted(code, reason, detail, stop) == f"{said} {KEYS.format(why='')}"
    told = endedText(code, f"{reason}/hotkey", tmp_path, "", looks=False, ran=True, farm=True)
    assert told.startswith(f"Ended: {said} {KEYS.format(why='')}")
    assert "press Start" in told if code else told.endswith("own keyboard.")


def test_the_panel_knows_who_brought_the_game_to_the_front(noted):
    assert noted(0, "cancelled", "", {"trigger_source": "hotkey"}) == "You pressed F12 before the bot began to farm."
    stop = {"trigger_source": "countdown_focus"}
    assert noted(0, "cancelled", "", stop, {"farm": {"focus": "auto"}}) == (
        "This Helix window was in front instead of the game.")


def test_the_panel_never_shows_a_reason_word(noted):
    """Every end there is, with the words `close_run` fills in for one without its own."""
    ends = {(code, None) for code in range(1, 16)} | {(cause.code, cause.reason) for cause in StopCause}
    ends |= {(code, reason) for reason in run_texts._BY_REASON for code in (5, 12)}
    ends |= {(0, reason) for reason in ("max_laps", "plan_done", "stopped", "cancelled")}
    for code, reason in ends:
        for stop in (None, {"reason": reason, "trigger_source": reason}):
            said = noted(code, reason, _words(code, reason), stop)
            assert said.endswith(".") and not re.search(r"\(exit |_|[{}]|Ended:|Not started", said), (code, reason, said)


@pytest.mark.parametrize("look, said", [  # the texts of src/farm/run_end.py
    ("clear", "In the 2 s after the end nothing lay over the game."),
    ("clear (one picture could not be read)", "In the 2 s after the end nothing lay over the game."),
    ("not clear: window 420x310 at (470, 210)", "In the 2 s after the end a window lay over the game."),
    ("not clear: covered: the minimap", "In the 2 s after the end a part of the game's display was covered."),
    ("not clear: no fresh picture", "After the end no new picture of the game came."),
    ("not clear: the pictures stopped; something lay over the game",
     "After the end no new picture of the game came. Something lay over the game as well."),
    ("not clear: the character is dead", "The character was dead at the end."),
    ("not clear: cannot tell whether the character is alive", "Helix could not see whether the character was alive."),
    ("not clear: the look broke off: KeyError: 'x'", "The look at the game after the end was not clear."),
    ("", ""),
])
def test_every_look_text_has_a_sentence(look, said):
    assert lookText(look) == said
