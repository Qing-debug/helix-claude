"""The board of the farm simulator (DES-B2b 2.8): `SimLink` with a skill's lock, the stop and a journal."""

from collections.abc import Sequence
from itertools import accumulate

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.farm.sim.clock import FarmClock
from src.farm.sim.world import FarmWorld
from src.input.link import InputError, SendReport
from src.input.protocol import Key, MoveKeys, Step
from src.route.sim.link import SimLink, _Press

_NS_PER_100US = 100_000


class FarmLink(SimLink):
    """`RunLink` for `RunSession`. Three things can happen to a schedule that the board takes: the game gets it; it is
    `lost`, because it was sent before the lock of the last cast had ended; or a `release_all` ends it while it plays
    (`ABORTED`). A lost one looks like any other from here. One that was ended has no effect at all, and the clock still
    goes on to where it would have ended: `SimLink` moves it there in one go."""

    def __init__(self, world: FarmWorld, clock: FarmClock, keys: MoveKeys = MoveKeys()) -> None:
        super().__init__(world.sim, clock, world.sim.params, keys, world.on_keys)
        self.farm = world
        self.sent: list[tuple[int, tuple[Key, ...]]] = []  # of each schedule the board took: when it was sent, its keys
        self.lost = 0
        self.steps_played = 0  # key events, as Windows would have shown them
        self._sent_ns = 0  # of the newest schedule
        self._ended_ns: int | None = None  # the first `release_all` since then

    def connect(self) -> Result[object, str]:
        return Success(None)

    def close(self) -> None:
        pass

    def play(self, steps: Sequence[Step]) -> Result[SendReport, InputError]:
        self._sent_ns, self._ended_ns = self.clock.now_ns(), None
        played = super().play(steps)
        if not is_successful(played):
            return played
        if self._ended_ns is None:
            self.steps_played += len(steps)
            return played
        after = (self._ended_ns - played.unwrap().written_ns) / _NS_PER_100US
        self.steps_played += sum(t <= after for t in accumulate(step.delta_100us for step in steps))
        return Failure(InputError.ABORTED)

    def _apply(self, presses: list[_Press], t_end: int) -> None:
        keys = tuple(press.key for press in presses)
        self.sent.append((self._sent_ns, keys))
        if self._ended_ns is not None:
            self.world.nothing(t_end)
        elif self._sent_ns < self.farm.lock_until_ns:
            self.lost += 1
            self.world.nothing(t_end)
        else:
            self.farm.turn(keys)
            super()._apply(presses, t_end)

    def release_all(self) -> Result[SendReport, InputError]:
        if self._ended_ns is None:
            self._ended_ns = self.clock.now_ns()
        return super().release_all()
