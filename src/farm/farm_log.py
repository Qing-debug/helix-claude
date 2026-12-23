"""`farm.jsonl`, the log of a farm run (design 4.11, DES-B9 2.1).

Only the interface stands here, so that the parts that write a log can be built: nothing is written yet and every call
says so with a `Failure`. DES-B9's unit L1 replaces the three bodies.
"""

from pathlib import Path

from returns.result import Failure, Result

from src.farm.records import FarmRecord
from src.route.session import StopReport

_NOT_BUILT = "the farm log is not built yet"


class FarmLog:
    """One line per record; `write` may be called from any thread. A `Failure` never ends the run."""

    def open(self, out: Path) -> Result[None, str]:
        """Before the run: starts `<out>/farm.jsonl`."""
        return Failure(_NOT_BUILT)

    def write(self, record: FarmRecord) -> Result[None, str]:
        """Adds one line. Never raises."""
        return Failure(_NOT_BUILT)

    def close(self, end: StopReport | None) -> Result[None, str]:
        """After the run: writes `farm_summary.json` too."""
        return Failure(_NOT_BUILT)
