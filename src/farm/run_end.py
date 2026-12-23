"""The end of a farm run (DES-B6a 2.7). So far the result of the final look; taking the look and the end sound follow."""

from dataclasses import dataclass
from pathlib import Path

HOLD_AFTER_S = 0.4  # an unknown thing over the game counts from this age on [first value]


@dataclass(frozen=True)
class FinalLook:
    """What the screen showed in the seconds after the keys were let go."""

    clear: bool  # nothing on it needs a person: the next run may start by itself
    pictures: int  # fresh ones seen
    text: str  # "clear", or what was in the way
    picture: Path | None  # the saved last picture, None when there is none
