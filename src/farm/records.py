"""The lines of a run folder's `farm.jsonl` (full bot, design 4.11, DES-B2a 2.10), one frozen dataclass per kind of line.

Every record begins with the same four fields, in this order: `t_ns` (when it happened, on the run's clock), `lap` and
`leg` (the walker's labels), and `pos` (the character's place on the minimap, None where nobody read it). A record that
belongs to no leg has `lap` and `leg` -1. The field order is part of the contract, because some writers build a record by
position. This module only says what a line holds: `FarmLog` writes it, and it imports nothing of ours, so every part of
the bot may use it.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class CastRecord:
    """One skill sent, or refused by the link. `t_ns` is when the engine decided, before the reaction wait."""

    t_ns: int
    lap: int
    leg: int
    pos: tuple[int, int] | None
    skill: str
    key: str  # the key's name, without the arrow held with it
    why: Literal["attack", "move_attack", "keep_up", "place"]
    done_ns: int | None  # None when the send failed
    error: str | None
    facing: Literal["left", "right"] | None = None  # the way she faces as the skill goes out; None: not known
    down_ns: int | None = None  # when the skill's key went down, counted back from `done_ns`; None when the send failed


@dataclass(frozen=True)
class DrinkRecord:
    """One potion key sent, or refused by the link. `t_ns` is when the engine decided, before the reaction wait."""

    t_ns: int
    lap: int
    leg: int
    pos: tuple[int, int] | None
    what: Literal["hp", "mp"]
    before: float
    done_ns: int | None  # None when the send failed
    error: str | None


@dataclass(frozen=True)
class RuneVisitRecord:
    """One visit to a rune. `t_ns` is its start."""

    t_ns: int
    lap: int
    leg: int
    pos: tuple[int, int] | None
    rune: int
    first_seen_ns: int
    end_ns: int
    rounds: int
    tries: int
    outcome: str  # `AttemptOutcome.value`


@dataclass(frozen=True)
class HudRecord:
    """What the bars at the bottom of the game showed; a None field could not be read. `t_ns` is the `HudState`'s."""

    t_ns: int
    lap: int
    leg: int
    pos: tuple[int, int] | None
    hp: float | None
    mp: float | None
    exp: float | None
    level: int | None
    exp_points: int | None


@dataclass(frozen=True)
class SafetyRecord:
    """A cause that ends the run, written by the `SafetyMonitor` alone: `lap` and `leg` are -1, `pos` is None."""

    t_ns: int
    lap: int
    leg: int
    pos: tuple[int, int] | None
    cause: str
    detail: str
    first: bool


@dataclass(frozen=True)
class MeasureRecord:
    """One key or wait of a measurement plan: `lap` and `leg` are 0."""

    t_ns: int
    lap: int
    leg: int
    pos: tuple[int, int] | None
    measurement: str
    step: int
    action: str
    done_ns: int | None
    error: str | None
    data: Mapping[str, float | str]


@dataclass(frozen=True)
class RuneSeenRecord:
    """The engine's first look at a rune, once per rune number. `t_ns` is that look; `first_seen_ns` is the rune watch's
    own, the same number as in the rune's `RuneVisitRecord`."""

    t_ns: int
    lap: int
    leg: int
    pos: tuple[int, int] | None
    rune: int
    first_seen_ns: int


@dataclass(frozen=True)
class HoldRecord:
    """A time in which the engine sent nothing because it could not trust the screen, written when it ends. `t_ns` is its
    start and `reason` what started it (the text of `unsure`)."""

    t_ns: int
    lap: int
    leg: int
    pos: tuple[int, int] | None
    reason: str
    end_ns: int


@dataclass(frozen=True)
class ReleaseRecord:
    """The keys let go after the run's stop, once per run, written by `FarmExtras`: `t_ns` is `done_ns`, `lap` and `leg`
    are -1, `pos` is None."""

    t_ns: int
    lap: int
    leg: int
    pos: tuple[int, int] | None
    source: str
    trigger_ns: int
    done_ns: int
    after_ms: float


@dataclass(frozen=True)
class RuneWatchRecord:
    """The rune watch stopped working or never started: from `t_ns` (when `FarmExtras` noticed) on nobody looks for runes.
    At most once per run, written by `FarmExtras`: `lap` and `leg` are -1, `pos` is None."""

    t_ns: int
    lap: int
    leg: int
    pos: tuple[int, int] | None
    reason: str


FarmRecord = (
    CastRecord | DrinkRecord | RuneVisitRecord | HudRecord | SafetyRecord | MeasureRecord
    | RuneSeenRecord | HoldRecord | ReleaseRecord | RuneWatchRecord
)
