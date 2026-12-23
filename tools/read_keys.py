"""Reads the keys of a character off a picture of the quickslot bar (DES-B3 2.7).

    python tools/read_keys.py --picture PICTURE.png --class kanna --level 53 [--name kanna-main --write]

The picture is the game picture alone, or a cut of it that keeps its bottom right corner, taken while no skill is on
cooldown. Prints what each slot shows and the skills of the level that were not found; with --write it saves the draft
as `profiles/<name>.json` of this checkout, and never over a file that is there. It reads and writes files only, so it
may run at any time: no key, no board, no window. The key names are right only for the standard bar layout.

Exit 0 done, 1 it could not (the reason is printed), 2 wrong arguments.
"""
import argparse
import sys
from pathlib import Path

import cv2
from returns.pipeline import is_successful

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:  # run as a script, sys.path[0] is tools/; imports are rooted at `src.`
    sys.path.insert(0, str(REPO))

from src.classes.kit import rows_for  # noqa: E402
from src.classes.table import CLASS_TABLE  # noqa: E402
from src.input.protocol import key_name  # noqa: E402
from src.profile import Profile, save_profile  # noqa: E402
from src.profile.quickslots import (  # noqa: E402
    BAR_SIZE,
    MOVE_ICONS,
    SlotRead,
    draft_profile,
    load_icons,
    read_quickslots,
    slots_by_icon,
)

PROFILES = REPO / "profiles"
LAYOUT_WARNING = ("These key names hold only for the standard bar layout. Compare them with the letters on the bar "
                  "before the first run.")
_CHECK = "check this in the game, and correct the file if it is another key."


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="read_keys.py", description="Read the keys off a picture of the bar.")
    parser.add_argument("--picture", type=Path, required=True, help="a picture of the game with the bar visible")
    parser.add_argument("--class", dest="class_key", required=True, choices=sorted(CLASS_TABLE))
    parser.add_argument("--level", type=int, required=True, help="the level whose skills the profile uses")
    parser.add_argument("--name", help="the profile's name (default: the class)")
    parser.add_argument("--write", action="store_true", help="save the draft as profiles/<name>.json")
    return parser.parse_args(argv)


def _fail(reason: str) -> int:
    print(reason)
    return 1


def _names(class_key: str) -> dict[str, str]:
    """What a person calls each icon: the skill's name, or the move."""
    names = {skill.id: skill.name for skill in CLASS_TABLE[class_key].kit}
    return names | {icon: f"the {field} move" for icon, field in MOVE_ICONS.items()}


def _print_slots(reads: tuple[SlotRead, ...], names: dict[str, str]) -> None:
    shown = slots_by_icon(reads)
    width = max((len(names.get(icon, icon)) for icon in shown), default=1)
    for read in reads:
        what = "-" if read.icon is None else names.get(read.icon, read.icon)
        print(f"{key_name(read.key):<5} {what:<{width}}  score {read.score:.3f}  ahead {read.margin:.3f}")
    for icon, slots in shown.items():
        if len(slots) > 1:
            where = " and ".join(f"{key_name(slot.key)} ({slot.score:.3f})" for slot in slots)
            print(f"{names.get(icon, icon)} is on more than one slot: {where}. {key_name(slots[0].key)} is used.")


def _print_missing(class_key: str, level: int, profile: Profile, reads: tuple[SlotRead, ...]) -> None:
    rows = [skill.name for skill in rows_for(CLASS_TABLE[class_key].kit, level) if skill.id not in profile.keys]
    print(f"Not found on the bar (level {level}): {', '.join(rows) if rows else 'nothing'}")
    teleport = profile.move_keys.teleport
    if teleport is not None and "move.teleport" not in slots_by_icon(reads):
        print(f"The teleport was not found in the picture. The profile now says {key_name(teleport)}: {_CHECK}")
    for move, key in (("jump", profile.move_keys.jump), ("interact", profile.interact_key)):
        print(f"The {move} key cannot be read from the bar. The profile now says {key_name(key)}: {_CHECK}")
    print("The potion keys and the pick-up key cannot be read from the bar and are not set: add hp_key, mp_key and "
          "pickup_key to the file if Helix is to press them.")


def _guesses_on_a_skill(profile: Profile, reads: tuple[SlotRead, ...], names: dict[str, str]) -> list[str]:
    """One sentence per move key that is a guess and lies where the picture shows a skill that the draft does not have
    on that key: a skill of another level, or the worse of two slots with one icon. `save_profile` cannot see those."""
    guesses = {"jump": profile.move_keys.jump, "interact": profile.interact_key}
    if profile.move_keys.teleport is not None and "move.teleport" not in slots_by_icon(reads):
        guesses["teleport"] = profile.move_keys.teleport
    shown = {read.key: read.icon for read in reads if read.icon is not None}
    return [f"The picture shows {names.get(shown[key], shown[key])} on {key_name(key)}, so {key_name(key)} cannot be "
            f"the {move} key." for move, key in guesses.items()
            if key in shown and profile.keys.get(shown[key]) != key]


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    picture = cv2.imread(str(args.picture), cv2.IMREAD_COLOR)
    if picture is None:
        return _fail(f"{args.picture}: it cannot be read as a picture")
    icons = load_icons(args.class_key)
    if not is_successful(icons):
        return _fail(icons.failure())
    reads = read_quickslots(picture, icons.unwrap())
    if not reads:
        return _fail(f"{args.picture}: the picture is smaller than the quickslot bar ({BAR_SIZE[0]} x {BAR_SIZE[1]} "
                     "px); give the game picture, or a cut that keeps its bottom right corner")
    name = args.name or args.class_key
    drafted = draft_profile(args.class_key, name, args.level, reads)
    if not is_successful(drafted):
        return _fail(drafted.failure())
    profile = drafted.unwrap()
    _print_slots(reads, _names(args.class_key))
    if not slots_by_icon(reads):
        print("No skill icon was found: the picture must be the game picture alone, or a cut that keeps its bottom "
              "right corner, with the quickslot bar visible.")
    _print_missing(args.class_key, args.level, profile, reads)
    wrong = _guesses_on_a_skill(profile, reads, _names(args.class_key))
    for line in wrong:
        print(line)
    if not args.write:
        return 0
    if wrong:
        return _fail("Nothing was written: write the profile by hand, or change the bar and take a new picture.")
    path = PROFILES / f"{name}.json"
    if path.exists():
        return _fail(f"{path}: the file exists, and nothing was written. Give another --name, or move the file away.")
    saved = save_profile(profile, path)
    if not is_successful(saved):
        return _fail(saved.failure())
    print(f"Written: {path}")
    print(LAYOUT_WARNING)
    return 0


if __name__ == "__main__":
    sys.exit(main())
