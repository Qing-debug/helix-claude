"""The main window's idle live minimap (spec 5.2 "What the view area shows", H70; contract C7 of
docs/superpowers/plans/2026-10-31-route-tab.md; DES-B7 2.1).

The window's one minimap picture, shown in the view area whenever no run view and no replay is: the shared minimap frame
at the view's 4x, the loaded map's nodes in the view's look, the character where route's `CharacterLocator` finds it,
and the nodes drawn with the buttons under it (H20, H136), which `mark` keeps in minimap pixels. It is not a
`RouteViewWindow`, which is built for one run folder: it is one frame, built once, packed and hidden by `RouteTab`
(`_showMinimap`, `_hideMinimap`), which calls `draw()` from its 100 ms drain, on the Tk thread, only while the frame is
packed. Nothing here prints, so a miss writes no line; a
draw error is passed to `report` (into the message list, H71; RDO110-2 [review]) once: a repeat of the last error
is not passed again, since the drain draws ten times a second, until a draw succeeds (RDO110-R m6).
"""
import contextlib
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import font as tkfont
from typing import TYPE_CHECKING, Literal, NamedTuple

from PIL import Image, ImageTk
from returns.pipeline import is_successful

from src.gui.minimap_lost import read_minimap
from src.controller.map_csv import read_editor_nodes
from src.controller.map_format import BLUE_NODE
from src.route.character import CharacterLocator
from src.route_view.model import DEFAULT_SCALE
from src.route_view.window import (BLUE_FILL, BLUE_LINE, CHARACTER, DARK, LABEL_FG, NODE_R, ORANGE_FILL, ORANGE_LINE,
                                   ORANGE_R)

if TYPE_CHECKING:
    import numpy as np

    from src.gui.gui import MapleGUI

NOT_FOUND_TEXT = "Minimap not found yet"  # the canvas before the first frame (spec 5.2)
NOT_FOUND_PX = (480, 160)  # the dark canvas's size until a frame gives it the minimap's


class _Mark(NamedTuple):
    pos: tuple[int, int]
    blue: bool
    label: str  # "#1", "#2", ... for blue nodes in rotation order; "" for orange ones


def _readMarks(csv: Path | None) -> tuple[_Mark, ...]:
    """The map's nodes, read with the editor's reader (no runtime `Node` is made, so `Node.node_id_counter` stays):
    blue nodes in rotation order (file order) labelled `#1`, `#2`, ..., then the orange ones. No map, or a file that
    cannot be read: no nodes."""
    if csv is None:
        return ()
    read = read_editor_nodes(str(csv))
    if not is_successful(read):
        return ()
    nodes, rotation_order, _ = read.unwrap()
    by_id = {node.local_id: node for node in nodes}
    marks = [_Mark(by_id[i].pos, True, f"#{n}") for n, i in enumerate(rotation_order, 1)]
    marks += [_Mark(node.pos, False, "") for node in nodes if node.nodetype != BLUE_NODE]
    return tuple(marks)


class LiveMinimap:
    """C7: `frame` (the picture `canvas` and the row of buttons under it) is built in `parent` and not packed; `draw()` is
    one redraw and never raises. `report` (RT-8c piece 4) takes a draw error's line; None (the default) drops it."""

    frame: tk.Frame
    canvas: tk.Canvas

    def __init__(self, parent: tk.Misc, gui: "MapleGUI", *, report: Callable[[str], None] | None = None) -> None:
        self._parent = parent
        self._report = report
        self._reported: str | None = None  # the last error line passed to `report`, until a draw succeeds
        self._gui = gui
        self.frame = tk.Frame(parent)
        buttons = tk.Frame(self.frame)
        buttons.pack(side=tk.BOTTOM, anchor=tk.W, pady=4)  # before the canvas: a low window cuts the picture, not the row
        self.draw_blue_button = tk.Button(buttons, text="draw blue node on character", command=gui.drawBlueNodeOnCharacter)
        self.draw_orange_button = tk.Button(buttons, text="draw orange node on character",
                                            command=gui.drawOrangeNodeOnCharacter)
        self.clear_nodes_button = tk.Button(buttons, text="clear drawn nodes on minimap", command=gui.clearDrawnNodes)
        self._buttons = (self.draw_blue_button, self.draw_orange_button, self.clear_nodes_button)
        for button in self._buttons:
            button.pack(side=tk.LEFT, padx=(0, 8))
        self.canvas = tk.Canvas(self.frame, width=NOT_FOUND_PX[0], height=NOT_FOUND_PX[1], bg=DARK, highlightthickness=0,
                                bd=0)
        self.canvas.pack(side=tk.TOP, anchor=tk.NW)
        self._drawn: list[_Mark] = []  # the nodes of the two draw buttons, until they are cleared
        self._label_font = tkfont.nametofont("TkDefaultFont", root=parent).copy()
        self._label_font.configure(size=8)  # as the view's labels (route_view/window.py, RouteViewWindow.__init__)
        self._csv: Path | None = None  # the `CSV_file` object the marks were read from
        self._marks: tuple[_Mark, ...] = ()
        self._locator: CharacterLocator | None = None
        self._locator_tried = False  # built once; a build that failed is not retried
        self._photo: ImageTk.PhotoImage | None = None  # the shown picture, kept so Tk does not drop it

    def lock(self, locked: bool) -> None:
        """Grey the buttons out for a run, or bring them back (H64)."""
        state: Literal["normal", "disabled"] = "disabled" if locked else "normal"
        for button in self._buttons:
            button.configure(state=state)

    def mark(self, pos: tuple[int, int], blue: bool, label: str) -> None:
        """Draw a node at `pos` (minimap pixels) from the next redraw on, over the map's own."""
        self._drawn.append(_Mark(pos, blue, label))

    def clearMarks(self) -> None:
        self._drawn.clear()

    def draw(self) -> None:
        """One redraw: the frame, the nodes, the character; the dark canvas with `NOT_FOUND_TEXT` before the first
        frame. An error leaves the canvas as last drawn (the 100 ms drain must go on; nothing is printed) and its line
        goes to `report`, unless it repeats the last one with no good draw in between; an error in `report` itself is
        dropped too."""
        try:
            self._draw()
            self._reported = None  # a good draw ends the repeat: an error that comes back is reported again
        except Exception as err:
            text = f"live minimap error: {type(err).__name__}: {err}"
            if self._report is not None and text != self._reported:
                self._reported = text
                with contextlib.suppress(Exception):
                    self._report(text)

    def _draw(self) -> None:
        shared = self._gui.sharedInfo
        frame, message = (None, None) if shared is None else read_minimap(shared)  # the reference only: no Tk call or match under the lock
        canvas = self.canvas
        if message is not None:  # the capture lost the minimap or stopped: the message in place of its frozen picture (VIS162-FIX, H156)
            if frame is None:  # the capture stopped before the first frame: the "not found yet" canvas, with the message
                canvas.configure(width=NOT_FOUND_PX[0], height=NOT_FOUND_PX[1])
            w, h = int(canvas.cget("width")), int(canvas.cget("height"))
            canvas.delete("all")
            canvas.create_text(w // 2, h // 2, text=message, fill=LABEL_FG, width=max(w - 8, 20), justify="center",
                               tags="lost")
            self._photo = None
            return
        if frame is None:
            canvas.delete("all")
            canvas.configure(width=NOT_FOUND_PX[0], height=NOT_FOUND_PX[1])
            canvas.create_text(NOT_FOUND_PX[0] // 2, NOT_FOUND_PX[1] // 2, text=NOT_FOUND_TEXT, fill=LABEL_FG,
                               tags="notfound")
            self._photo = None
            return
        controller = self._gui.controller
        csv = controller.agent.CSVParser.CSV_file if controller is not None else None
        if csv is not self._csv:  # a new object per load (MapleAgent.setCSV): a reload of the same file reads again
            self._csv = csv
            self._marks = _readMarks(csv)
        s = DEFAULT_SCALE
        image = Image.fromarray(frame)
        w, h = image.size
        photo = ImageTk.PhotoImage(image.resize((w * s, h * s), Image.Resampling.NEAREST), master=self._parent)
        character = self._character(frame)
        canvas.delete("all")
        canvas.configure(width=w * s, height=h * s)
        canvas.create_image(0, 0, image=photo, anchor="nw", tags="bg")
        self._photo = photo
        for mark in self._marks:  # the view's look (route_view/window.py, RouteViewWindow._draw_nodes)
            x, y = mark.pos[0] * s, mark.pos[1] * s
            r = (NODE_R if mark.blue else ORANGE_R) * s
            canvas.create_oval(x - r, y - r, x + r, y + r, fill=BLUE_FILL if mark.blue else ORANGE_FILL,
                               outline=BLUE_LINE if mark.blue else ORANGE_LINE, width=1, tags="node")
            if mark.blue:
                canvas.create_text(x + r + 2, y, text=mark.label, anchor="w", fill=LABEL_FG, font=self._label_font,
                                   tags="label")
        for mark in self._drawn:
            x, y, r = mark.pos[0] * s, mark.pos[1] * s, 2 * s
            canvas.create_oval(x - r, y - r, x + r, y + r, fill="lightblue" if mark.blue else "orange",
                               outline="lightblue" if mark.blue else "darkorange", tags="drawn")
            canvas.create_text(x, y - r - 2, text=mark.label, anchor="s", fill="yellow", font=self._label_font,
                               tags="drawn_label")
        if character is not None:  # as the view draws it (route_view/window.py, RouteViewWindow._draw)
            x, y, r = character[0] * s, character[1] * s, 2 * s
            canvas.create_oval(x - r, y - r, x + r, y + r, fill=CHARACTER, outline="white", tags="character")

    def _character(self, frame: "np.ndarray") -> tuple[int, int] | None:
        """The character's centre on `frame`, or None (a miss, an unsure match, a bad frame, no icon files)."""
        if not self._locator_tried:
            self._locator_tried = True
            # Imported here: gui.py imports route_tab, which imports this module, so a top-level import is a cycle.
            from src.gui.gui import CHARACTER_ICON_PATH, CHARACTER_MASK_PATH
            built = CharacterLocator.from_files(CHARACTER_ICON_PATH, CHARACTER_MASK_PATH)
            self._locator = built.unwrap() if is_successful(built) else None
        if self._locator is None:
            return None
        found = self._locator.locate(frame)
        return found.unwrap() if is_successful(found) else None
