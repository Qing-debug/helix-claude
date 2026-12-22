"""The one list of the classes Helix knows: the session, the simulator, the viewer and the app's picker read it."""

from dataclasses import dataclass

from src.classes.classes import CharacterClass, Kanna
from src.classes.kanna_moves import KANNA_MOVES
from src.classes.moves import MoveSet


@dataclass(frozen=True)
class ClassData:
    key: str                         # "kanna": what run files, profiles and `--class` hold
    name: str                        # "Kanna": what every sentence for the user shows
    # the class the controller takes; horizontal reach = `side.usual_px`, vertical = the larger of `up.reach_px` and
    # `down_teleport_px`, both of the first row of `moves` (a test holds them equal)
    character: type[CharacterClass]
    moves: tuple[MoveSet, ...]       # by from_level
    kit: tuple[object, ...]          # DES-B3's U1 gives it its type and Kanna's skills
    mp: bool = True                  # False = no MP bar to refill
    hp_is_cost: bool = False         # True = its attacks are paid with HP


# Look a class up at the call, not at import, so that an entry a test puts in reaches the code under test.
CLASS_TABLE: dict[str, ClassData] = {"kanna": ClassData("kanna", "Kanna", Kanna, KANNA_MOVES, ())}


def class_data_of(character: CharacterClass) -> ClassData | None:
    """The entry of `character`'s exact type (a subclass is another class); None when it has none."""
    return next((data for data in CLASS_TABLE.values() if type(character) is data.character), None)
