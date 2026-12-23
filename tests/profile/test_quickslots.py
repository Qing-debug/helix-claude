"""Which skill lies on which key (`src/profile/quickslots.py`, `tools/read_keys.py`; DES-B3 2.7). The picture is the
quickslot bar of the game picture saved on 2026-12-22, 560 x 80 px: no name, no chat, no other window. The icons are
the publisher's. The six scores and leads are those of the design's run (RUN-1)."""
import dataclasses
from pathlib import Path

import cv2
import numpy as np
import pytest
from made_up_kits import HERO
from returns.pipeline import is_successful
from returns.result import Success

from src.classes.kanna_kit import KANNA_KIT
from src.classes.moves import SideKind, UpKind, UpMove, moves_for
from src.classes.table import CLASS_TABLE
from src.input.protocol import Key, MoveKeys
from src.profile import kit_for, load_profile, save_profile
from src.profile import quickslots
from src.profile.quickslots import SLOT_KEYS, SlotRead, draft_profile, load_icons, read_quickslots
from tools import read_keys

REPO = Path(__file__).resolve().parents[2]
BAR_PNG = REPO / "tests" / "fixtures" / "quickslots" / "kanna_53.png"
ICON_ROOT = REPO / "assets" / "skill_icons"
MOVE_PICTURES = {"move.teleport", "move.up"}

# key -> (what it shows, the score, the lead over the second best)
RUN_1 = {
    Key.Q: ("soul_shatter_icon", 0.936, 0.145),
    Key.W: ("summon_oni", 0.946, 0.619),
    Key.E: ("move.teleport", 0.963, 0.686),
    Key.R: ("evils_end", 0.942, 0.616),
    Key.N2: ("peacocks_plumage", 0.942, 0.603),
    Key.D: ("order_spinning_strike", 0.878, 0.523),  # drawn grey: Oni was not out
}
SHOWN = {key: icon for key, (icon, _, _) in RUN_1.items()}
KEYS_53 = {icon: key for key, icon in SHOWN.items() if icon != "move.teleport"}
# where a slot lies in the bar's picture: (column, row)
SLOT_E, SLOT_R, SLOT_F = (2, 0), (3, 0), (3, 1)


@pytest.fixture(scope="module")
def icons():
    loaded = load_icons("kanna")
    assert is_successful(loaded), loaded.failure()
    return loaded.unwrap()


@pytest.fixture
def bar():
    picture = cv2.imread(str(BAR_PNG), cv2.IMREAD_COLOR)
    assert picture is not None and picture.shape == (80, 560, 3)
    return picture


@pytest.fixture(scope="module")
def reads_53(icons):
    """What the saved bar reads as. One reading of all 32 slots takes over a second, so the tests that are not about
    the reading share this one."""
    return read_quickslots(cv2.imread(str(BAR_PNG), cv2.IMREAD_COLOR), icons)


@pytest.fixture
def tool_reads(monkeypatch, reads_53):
    """The tool gets `reads_53` for any picture."""
    monkeypatch.setattr(read_keys, "read_quickslots", lambda picture, icons: reads_53)


@pytest.fixture
def profiles(tmp_path, monkeypatch):
    folder = tmp_path / "profiles"
    monkeypatch.setattr(read_keys, "PROFILES", folder)
    return folder


def _shown(reads) -> dict[Key, str]:
    return {read.key: read.icon for read in reads if read.icon is not None}


def _cell(picture: np.ndarray, slot: tuple[int, int]) -> np.ndarray:
    x, y = slot[0] * 35, slot[1] * 35
    return picture[y:y + 32, x:x + 32]


def _empty(picture: np.ndarray, slot: tuple[int, int]) -> None:
    _cell(picture, slot)[:] = 80


def _paste(picture: np.ndarray, slot: tuple[int, int], icon: np.ndarray) -> None:
    """Draws the icon on the slot as the bar does."""
    small = cv2.resize(icon, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    alpha = small[:, :, 3:] / 255
    _cell(picture, slot)[:] = (small[:, :, :3] * alpha + 80 * (1 - alpha)).astype(np.uint8)


def _draft(reads, level: int = 53):
    made = draft_profile("kanna", "kanna-main", level, reads)
    assert is_successful(made), made.failure()
    return made.unwrap()


def _run(picture: np.ndarray, tmp_path: Path, *more: str, level: int = 53) -> int:
    path = tmp_path / "picture.png"
    assert cv2.imwrite(str(path), picture)
    return read_keys.main(["--picture", str(path), "--class", "kanna", "--level", str(level), *more])


# --- reading the bar ------------------------------------------------------------------------------------------------


def test_reads_the_six_slots(reads_53):
    reads = reads_53
    assert [read.key for read in reads] == [key for row in SLOT_KEYS for key in row]
    assert _shown(reads) == SHOWN
    for read in reads:
        if read.key in RUN_1:
            assert (read.score, read.margin) == pytest.approx(RUN_1[read.key][1:], abs=0.005), read.key
        else:
            assert read.score < 0.5, read.key  # nothing else comes near the 0.80 that counts


@pytest.mark.slow
def test_a_cut_with_a_title_bar_gives_the_same(bar, icons, reads_53):
    taller = np.zeros((768, 1366, 3), np.uint8)
    taller[688:, 806:] = bar
    cut, whole = reads_53, read_quickslots(taller, icons)
    assert _shown(whole) == SHOWN
    # an empty slot may score otherwise: the top row and the left column have more room to search in the taller picture
    assert [read.score for read in whole if read.icon] == pytest.approx([read.score for read in cut if read.icon],
                                                                        abs=0.001)


@pytest.mark.slow
def test_a_cut_a_few_pixels_off_still_reads(bar, icons):
    wider = np.zeros((83, 573, 3), np.uint8)  # the bar ends 3 px short of the corner, both ways
    wider[:80, 10:570] = bar
    assert _shown(read_quickslots(wider, icons)) == SHOWN


@pytest.mark.parametrize(("height", "width", "slots"), [(80, 560, 32), (79, 560, 0), (80, 559, 0), (1, 1, 0)])
def test_too_small_picture_gives_no_slot(icons, height, width, slots):
    one = {"one": icons["summon_oni"]}
    assert len(read_quickslots(np.zeros((height, width, 3), np.uint8), one)) == slots


@pytest.mark.parametrize("colour", [(0, 0, 0), (128, 128, 128), (255, 255, 255), (37, 201, 96), (1, 0, 0)])
def test_flat_picture_gives_none_not_nan(icons, colour):
    reads = read_quickslots(np.full((80, 560, 3), colour, np.uint8), {"one": icons["summon_oni"]})
    assert len(reads) == 32 and _shown(reads) == {}
    assert all(np.isfinite(read.score) and np.isfinite(read.margin) and -1 <= read.score <= 1 for read in reads)


@pytest.mark.parametrize(("found", "score"),
                         [([np.nan, np.inf, 50.0, 0.3], 0.3), ([-np.inf, np.nan], -1.0), ([0.2, 1.0005], 1.0)])
def test_a_score_that_cannot_be_is_not_taken(monkeypatch, icons, found, score):
    """A match with a mask divides by zero on a patch of one colour: nan, inf or, by rounding, a number far above 1."""
    monkeypatch.setattr(quickslots.cv2, "matchTemplate", lambda *args, **kwargs: np.array([found], np.float32))
    reads = read_quickslots(np.zeros((80, 560, 3), np.uint8), {"one": icons["summon_oni"]})
    assert [read.score for read in reads] == [pytest.approx(score)] * 32 and max(read.score for read in reads) <= 1


def test_two_equal_icons_give_none(bar, icons):
    reads = read_quickslots(bar, {"one": icons["summon_oni"], "two": icons["summon_oni"]})
    at_w = next(read for read in reads if read.key == Key.W)
    assert at_w.icon is None and at_w.score == pytest.approx(0.946, abs=0.005) and at_w.margin == 0


@pytest.mark.parametrize(("best", "second", "found"),
                         [(0.80, -1.0, True), (0.79, -1.0, False), (0.95, 0.84, True), (0.95, 0.86, False),
                          (0.99, 0.99, False)])
def test_a_slot_needs_the_score_and_the_lead(monkeypatch, icons, best, second, found):
    two = {"one": icons["summon_oni"], "two": icons["evils_end"]}
    scores = iter([best, second] * 32)
    monkeypatch.setattr(quickslots, "_score", lambda area, colour, mask: next(scores))
    reads = read_quickslots(np.zeros((80, 560, 3), np.uint8), two)
    assert {read.icon for read in reads} == ({"one"} if found else {None})


def test_a_slot_without_a_key_is_not_read(bar, icons):
    reads = read_quickslots(bar, icons, ((None, Key.W), (Key.A,)))
    assert [read.key for read in reads] == [Key.W, Key.A] and _shown(reads) == {Key.W: "summon_oni"}


# --- the icons ------------------------------------------------------------------------------------------------------


def test_every_row_has_an_icon():
    classes = [data for data in CLASS_TABLE.values() if (ICON_ROOT / data.key).is_dir()]
    assert "kanna" in [data.key for data in classes]
    for data in classes:
        names = {path.stem for path in (ICON_ROOT / data.key).glob("*.png")}
        rows = {skill.id for skill in data.kit}
        assert rows - names == set(), f"{data.key}: rows without an icon"
        assert names - rows - MOVE_PICTURES == set(), f"{data.key}: icons that are no row and no move"
        teleports = any(moves.side.kind == SideKind.TELEPORT or moves.up.kind == UpKind.TELEPORT
                        for moves in data.moves)
        assert ("move.teleport" in names) is teleports
        assert is_successful(load_icons(data.key))


def test_a_class_without_icons_says_so():
    loaded = load_icons("hero")
    assert not is_successful(loaded)
    assert "no skill icons" in loaded.failure() and "'hero'" in loaded.failure()


@pytest.mark.parametrize("picture", [np.zeros((48, 48, 3), np.uint8), np.zeros((32, 32, 4), np.uint8), None],
                         ids=["no transparency", "another size", "not a picture"])
def test_a_broken_icon_is_named(tmp_path, monkeypatch, picture):
    (tmp_path / "kanna").mkdir()
    path = tmp_path / "kanna" / "summon_oni.png"
    if picture is None:
        path.write_bytes(b"not a picture")
    else:
        assert cv2.imwrite(str(path), picture)
    monkeypatch.setattr(quickslots, "ICON_ROOT", tmp_path)
    loaded = load_icons("kanna")
    assert not is_successful(loaded) and str(path) in loaded.failure()


# --- the draft ------------------------------------------------------------------------------------------------------


def test_the_draft_from_the_picture_can_farm(reads_53, tmp_path):
    profile = _draft(reads_53)
    assert dict(profile.keys) == KEYS_53
    assert profile.move_keys == MoveKeys(Key.ALT, Key.E, None)
    assert profile.interact_key == Key.SPACE and profile.hp_key is None and profile.pickup_key is None
    path = tmp_path / "kanna-main.json"
    assert is_successful(save_profile(profile, path))
    active = kit_for(KANNA_KIT, load_profile(path).unwrap()).unwrap()
    assert {skill.skill.id: skill.key for skill in active.skills} == KEYS_53 and active.left_out == ()


def test_draft_leaves_out_icons_of_other_levels():
    reads = [SlotRead(Key.Q, "soul_shatter_spirit", 0.9, 0.2), SlotRead(Key.W, "summon_oni", 0.9, 0.5),
             SlotRead(Key.A, "soul_shatter_dance", 0.9, 0.2), SlotRead(Key.S, None, 0.9, 0.0)]
    assert dict(_draft(reads, 53).keys) == {"summon_oni": Key.W}
    assert dict(_draft(reads, 60).keys) == {"summon_oni": Key.W, "soul_shatter_spirit": Key.Q}


def test_draft_refuses_what_new_profile_refuses():
    made = draft_profile("kanna", "a/b", 53, ())
    assert not is_successful(made) and "name" in made.failure()


@pytest.mark.slow
def test_teleport_on_another_key_is_taken_from_the_picture(bar, icons):
    _empty(bar, SLOT_E)
    _paste(bar, SLOT_F, icons["move.teleport"])
    reads = read_quickslots(bar, icons)
    assert _shown(reads)[Key.F] == "move.teleport" and Key.E not in _shown(reads)
    assert _draft(reads).move_keys.teleport == Key.F


def _hero_with_an_up_jump_key(monkeypatch):
    moves = HERO.moves[0]
    moves = dataclasses.replace(moves, up=UpMove(UpKind.UP_JUMP, moves.up.reach_px, moves.up.time_s, "own_key"))
    monkeypatch.setitem(CLASS_TABLE, "hero", dataclasses.replace(HERO, moves=(moves,)))
    assert moves_for(CLASS_TABLE["hero"], 200, {}).unwrap().up.trigger == "own_key"


def test_an_up_jump_that_is_not_seen_is_refused(monkeypatch, tmp_path):
    _hero_with_an_up_jump_key(monkeypatch)
    profile = draft_profile("hero", "hero", 200, ()).unwrap()
    assert profile.move_keys == MoveKeys(Key.ALT, None, None)
    saved = save_profile(profile, tmp_path / "hero.json")
    assert not is_successful(saved) and "move_keys.up" in saved.failure()
    assert not (tmp_path / "hero.json").exists()


def test_an_up_jump_that_is_seen_is_taken(monkeypatch, tmp_path):
    _hero_with_an_up_jump_key(monkeypatch)
    profile = draft_profile("hero", "hero", 200, [SlotRead(Key.C, "move.up", 0.9, 0.5)]).unwrap()
    assert profile.move_keys == MoveKeys(Key.ALT, None, Key.C)
    assert is_successful(save_profile(profile, tmp_path / "hero.json"))


# --- the tool -------------------------------------------------------------------------------------------------------


@pytest.mark.slow
def test_the_tool_prints_each_slot_and_writes_nothing_without_write(bar, tmp_path, profiles, capsys):
    assert _run(bar, tmp_path) == 0
    lines = capsys.readouterr().out.splitlines()
    slots = {line.split()[0]: " ".join(line.split()[1:]) for line in lines[:32]}
    assert list(slots) == ["Q", "W", "E", "R", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "O", "P", "A", "S",
                           "D", "F", "CTRL", "ALT", "Z", "X", "C", "U", "I", "J", "K", "L", "N", "M"]
    assert slots["Q"] == "Soul-Shatter Talisman: Icon score 0.936 ahead 0.145"
    assert slots["W"] == "Summon Oni score 0.946 ahead 0.619"
    assert slots["E"] == "the teleport move score 0.963 ahead 0.686"
    assert slots["R"] == "Evil's End Talisman score 0.942 ahead 0.616"
    assert slots["2"] == "Peacock's Plumage score 0.942 ahead 0.603"
    assert slots["D"] == "[Order] Spinning Strike score 0.878 ahead 0.523"
    assert slots["1"].startswith("- score ") and slots["M"].startswith("- score ")
    out = "\n".join(lines)
    assert "Not found on the bar (level 53): nothing" in out
    assert "The teleport was not found" not in out and "on more than one slot" not in out
    assert "The jump key cannot be read from the bar. The profile now says ALT" in out
    assert "The interact key cannot be read from the bar. The profile now says SPACE" in out
    assert read_keys.LAYOUT_WARNING not in out and not profiles.exists()


def test_the_tool_names_the_rows_that_are_not_found(bar, tmp_path, tool_reads, profiles, capsys):
    assert _run(bar, tmp_path, level=60) == 0
    out = capsys.readouterr().out
    assert "Not found on the bar (level 60): Summon Tengu, Soul-Shatter Talisman: Spirit" in out


def test_write_ends_with_the_layout_warning(bar, tmp_path, tool_reads, profiles, capsys):
    assert _run(bar, tmp_path, "--name", "kanna-main", "--write") == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == read_keys.LAYOUT_WARNING
    assert lines[-2] == f"Written: {profiles / 'kanna-main.json'}"
    assert dict(load_profile(profiles / "kanna-main.json").unwrap().keys) == KEYS_53


def test_without_a_name_the_profile_is_named_after_the_class(bar, tmp_path, tool_reads, profiles):
    assert _run(bar, tmp_path, "--write") == 0
    assert [path.name for path in profiles.iterdir()] == ["kanna.json"]


def test_tool_refuses_to_overwrite(bar, tmp_path, tool_reads, profiles, capsys):
    profiles.mkdir()
    (profiles / "kanna-main.json").write_bytes(b"his own file")
    assert _run(bar, tmp_path, "--name", "kanna-main", "--write") == 1
    out = capsys.readouterr().out
    assert "the file exists, and nothing was written" in out and read_keys.LAYOUT_WARNING not in out
    assert (profiles / "kanna-main.json").read_bytes() == b"his own file"
    assert [path.name for path in profiles.iterdir()] == ["kanna-main.json"]


def test_teleport_not_seen_keeps_the_default_and_says_so(bar, tmp_path, profiles, capsys, monkeypatch, reads_53):
    reads = tuple(read for read in reads_53 if read.key != Key.E)
    monkeypatch.setattr(read_keys, "read_quickslots", lambda picture, icons: reads)
    assert _run(bar, tmp_path, "--write") == 0
    assert ("The teleport was not found in the picture. The profile now says E: check this in the game, and correct "
            "the file if it is another key.") in capsys.readouterr().out.splitlines()
    assert load_profile(profiles / "kanna.json").unwrap().move_keys.teleport == Key.E


def test_same_icon_on_two_slots_uses_the_better_and_prints_both(bar, tmp_path, profiles, capsys, monkeypatch):
    reads = (SlotRead(Key.W, "summon_oni", 0.91, 0.5), SlotRead(Key.N3, "summon_oni", 0.95, 0.5),   # the later is better
             SlotRead(Key.E, "move.teleport", 0.96, 0.5), SlotRead(Key.F, "move.teleport", 0.85, 0.5))  # ... is worse
    monkeypatch.setattr(read_keys, "read_quickslots", lambda picture, icons: reads)
    assert _run(bar, tmp_path, "--write") == 0
    lines = capsys.readouterr().out.splitlines()
    assert "Summon Oni is on more than one slot: 3 (0.950) and W (0.910). 3 is used." in lines
    assert "the teleport move is on more than one slot: E (0.960) and F (0.850). E is used." in lines
    profile = load_profile(profiles / "kanna.json").unwrap()
    assert dict(profile.keys) == {"summon_oni": Key.N3} and profile.move_keys.teleport == Key.E


@pytest.mark.slow
def test_a_skill_on_the_default_teleport_key_is_refused_naming_both(bar, icons, tmp_path, profiles, capsys):
    _empty(bar, SLOT_R)
    _paste(bar, SLOT_E, icons["evils_end"])
    assert _run(bar, tmp_path, "--write") == 1
    last = capsys.readouterr().out.splitlines()[-1]
    assert "keys.evils_end" in last and "move_keys.teleport" in last and "Nothing was written" in last
    assert not profiles.exists() or not list(profiles.iterdir())


@pytest.mark.parametrize(("reads", "words"), [
    ((SlotRead(Key.E, "soul_shatter_spirit", 0.93, 0.15), SlotRead(Key.W, "summon_oni", 0.94, 0.6)),
     "shows Soul-Shatter Talisman: Spirit on E, so E cannot be the teleport key"),  # a skill of another level
    ((SlotRead(Key.E, "move.teleport", 0.96, 0.6), SlotRead(Key.W, "summon_oni", 0.94, 0.6),
      SlotRead(Key.ALT, "summon_oni", 0.92, 0.6)), "shows Summon Oni on ALT, so ALT cannot be the jump key")])
def test_a_guessed_key_that_the_picture_shows_a_skill_on_is_not_written(bar, tmp_path, profiles, capsys, monkeypatch,
                                                                        reads, words):
    monkeypatch.setattr(read_keys, "read_quickslots", lambda picture, icons: reads)
    assert _run(bar, tmp_path, "--write") == 1
    out = capsys.readouterr().out
    assert words in out and "Nothing was written" in out and not profiles.exists()


def test_a_wrong_picture_says_what_is_wanted(tmp_path, profiles, capsys, monkeypatch):
    monkeypatch.setattr(read_keys, "load_icons", lambda class_key: Success({}))  # a black picture shows none of them
    assert _run(np.zeros((1080, 1920, 3), np.uint8), tmp_path) == 0
    assert "No skill icon was found" in capsys.readouterr().out


@pytest.mark.parametrize(("size", "words"), [(None, "cannot be read as a picture"), ((40, 40), "smaller than")])
def test_the_tool_reports_a_picture_it_cannot_use(tmp_path, profiles, capsys, size, words):
    path = tmp_path / "picture.png"
    if size is not None:
        assert cv2.imwrite(str(path), np.zeros((*size, 3), np.uint8))
    assert read_keys.main(["--picture", str(path), "--class", "kanna", "--level", "53", "--write"]) == 1
    assert words in capsys.readouterr().out and not profiles.exists()


@pytest.mark.parametrize(("more", "words"), [(("--level", "9"), "level 10"), (("--level", "0"), "1 to 300"),
                                             (("--level", "53", "--name", "../out"), "cannot be a file name")])
def test_the_tool_refuses_a_wrong_level_or_name(bar, tmp_path, tool_reads, profiles, capsys, more, words):
    path = tmp_path / "picture.png"
    assert cv2.imwrite(str(path), bar)
    assert read_keys.main(["--picture", str(path), "--class", "kanna", *more, "--write"]) == 1
    assert words in capsys.readouterr().out and not profiles.exists()
