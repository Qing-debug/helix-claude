"""The app's message list (DES-B7 2.2): `MessageLog` keeps the messages, `MessageList` shows them. Tk thread only."""
import tkinter as tk
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

_INDENT = " " * len("14:03:22  ")  # the lines of one message below its first
_CONTROL = 0x4  # the Ctrl bit of a Tk event's `state`


@dataclass(frozen=True)
class Message:
    at: datetime  # local wall time
    text: str     # without newlines at its end; may have several lines
    error: bool


class MessageLog:
    """The newest `MAX` messages. Pure, no Tk."""

    MAX = 2000  # [first value] a farm run writes well under 200 an hour

    def __init__(self, now: Callable[[], datetime] = datetime.now) -> None:
        self._now = now
        self._kept: deque[Message] = deque(maxlen=self.MAX)
        self.seq = 0  # messages ever added; `clear` does not turn it back

    def __len__(self) -> int:
        return len(self._kept)

    def add(self, text: str, error: bool = False) -> Message:
        message = Message(self._now(), text.rstrip("\n"), error)
        self._kept.append(message)
        self.seq += 1
        return message

    def since(self, seq: int) -> list[Message]:
        """The kept messages added after the log's `seq` was `seq`."""
        new = min(self.seq - seq, len(self._kept))
        return list(self._kept)[len(self._kept) - new:]

    def clear(self) -> None:
        self._kept.clear()


class MessageList(tk.Frame):
    """The log as text one can read, select and copy, with a scrollbar and a Clear button. `refresh` shows what is new:
    its owner calls it while the list can be seen and once when it is opened, so a hidden list costs nothing in a run."""

    def __init__(self, parent: tk.Misc, log: MessageLog, height: int = 12) -> None:
        super().__init__(parent)
        self._log = log
        self._seq = 0  # the log's `seq` at the last refresh
        self._shown: deque[int] = deque()  # the lines of each message in the text, oldest first
        self.clear_button = tk.Button(self, text="Clear", command=self.clear)
        self.clear_button.pack(side=tk.BOTTOM, anchor="e")
        self._scrollbar = tk.Scrollbar(self)
        self._scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self._at_end = True  # whether the end was in view the last time the view moved
        # never state="disabled": such a Text drops our own inserts without a word
        self.text = tk.Text(self, height=height, wrap="word", yscrollcommand=self._scrolled)
        self.text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._scrollbar.config(command=self.text.yview)
        self.text.bind("<Configure>", self._resized)
        self.text.bind("<Key>", _only_copy)
        self.text.bind("<<PasteSelection>>", lambda event: "break")  # the middle mouse button pastes too

    def refresh(self) -> None:
        """Adds the new messages and takes off those the log no longer has. The view follows the end, except when it has
        been scrolled up: then it keeps its place."""
        follow = self.text.dlineinfo("end-1c") is not None  # not `yview`, whose numbers Tk works out later
        new = self._log.since(self._seq)
        self._seq = self._log.seq
        gone = [self._shown.popleft() for _ in range(len(self._shown) + len(new) - len(self._log))]
        self.text.delete("1.0", f"{sum(gone) + 1}.0")
        for message in new:
            lines = message.text.split("\n")
            self.text.insert("end", f"{message.at:%H:%M:%S}  " + f"\n{_INDENT}".join(lines) + "\n")
            self._shown.append(len(lines))
        if follow:
            self.text.see("end")

    def clear(self) -> None:
        self._log.clear()
        self.refresh()

    def _scrolled(self, first: float | str, last: float | str) -> None:  # Tk hands over text
        self._scrollbar.set(first, last)
        self._at_end = float(last) >= 1.0

    def _resized(self, event: tk.Event) -> None:
        """A change of size leaves the top line where it was, so a smaller list would lose the end and stop following.
        Tk runs this before it reports the new view to `_scrolled`, so `_at_end` still speaks of the old one."""
        if self._at_end:
            self.text.see("end")


def _only_copy(event: tk.Event) -> str | None:
    """No key changes the text; Ctrl+C and Ctrl+A keep what they do in every text."""
    copies = int(event.state) & _CONTROL and event.keysym.lower() in ("c", "a")
    return None if copies else "break"
