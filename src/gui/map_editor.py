"""
In-process map editor for placing/editing/ordering nodes against the live
minimap, producing CSVs the agent can load via Controller.loadMap.

The editor is a tk.Toplevel owned by MapleGUI. It subscribes to the same
SharedInfo.minimap_frame stream as the main GUI; each window owns its own
canvas and _updateCanvas loop.
"""

import copy
import tkinter as tk
import tkinter.filedialog as filedialog
import tkinter.font as tkfont
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
import numpy as np
from PIL import Image, ImageTk
from src.gui.minimap_lost import (CAPTURE_DOWN_TEXT, CAPTURE_GAVE_UP_TEXT, LOST_TEXT, REFUSAL_TEXTS, clear_lost,
                                  message_under_lock, read_minimap, show_lost)
from src.controller.map_csv import EditorNode, read_editor_nodes, write_editor_nodes
from src.controller.map_format import ORANGE_NODE
from src.controller.node import Node
from src.controller.outline import Completion
from src.controller.rope_file import (KEEP_OUT_X_PX, KEEP_OUT_Y_PX, RopeFile, RopeMark, free_x, near_rope_end, read_ropes,
                                      rope_file_for, write_ropes)
from src.controller.rope_finder import SAME_ROPE_PX, find_ropes, median_frame
from src.gui.outline_panel import (IdPair, Outline, OutlineCheck, filledOutline, isKept, keptPlaces, movedPx, savedText,
                                   storeAnswers)
from src.classes.table import class_data_of
from src.route.params import params_of
from src.route.route_graph import RouteGraph
from returns.pipeline import is_successful


RENDER_SCALE = 2  # minimap canvas + node coords rendered at this multiplier of native px

SELECT_RADIUS_PX = 3           # native coords; 6 px screen hit radius at RENDER_SCALE=2
NODE_DRAW_RADIUS_PX = 3        # native coords; 6 px screen radius / 12 px diameter at RENDER_SCALE=2
SELECTED_RING_RADIUS_PX = 1    # native coords; 2 px screen radius / 4 px diameter

FONT_BODY_SIZE = 10            # Tk default is 9pt; one above for slight legibility bump without crowding
FONT_HEADER_SIZE = 16
FONT_NODE_LABEL_SIZE = 7       # local_id text drawn next to blue-node dots on the minimap (not zoom-aware). Sized to roughly match the 12px on-screen dot diameter.
BUTTON_PADX = 12
BUTTON_PADY = 6
PANEL_PADX = 12
PANEL_PADY = 12
COLUMN_MIN_WIDTH_PX = 240      # fits the longest checkbox label ("fall_dist_exceeds_vertical_tp") at body size
SECTION_HEADER_FG = '#1a2b4a'  # dark navy; section-label hierarchy on the lightblue panel
NODE_LABEL_FG = 'white'        # local_id text color over the (typically dark) minimap

WINDOW_INITIAL_WIDTH = 800     # sized so the 3-column panel fits without clipping the rotation column
WINDOW_INITIAL_HEIGHT = 800

ZOOM_MIN = 0.5
ZOOM_MAX = 3.0
ZOOM_STEP = 0.1

CANVAS_TAG_NODE = "editor_node"
CANVAS_TAG_SELECTED = "editor_selected"
CANVAS_TAG_EDGE = "editor_edge"
CANVAS_TAG_BAND = "editor_band"
CANVAS_TAG_ORPHAN = "editor_orphan"
CANVAS_TAG_TELEPORT_LINK = "editor_teleport_link"  # the walker's teleport links; tagged CANVAS_TAG_EDGE too
CANVAS_TAG_ROPE = "editor_rope"
CANVAS_TAG_KEEPOUT = "rope_keepout"

ROPE_LINE_WIDTH = 1            # screen px; a mark is a yellow line from (x, top_y) to (x, bottom_y)
ROPE_SELECTED_LINE_WIDTH = 3
KEEPOUT_RING_EXTRA_PX = 3      # screen px added to the node dot's radius for the red keep-out ring

# Hong's wording (QB236, 2026-11-11); the question a save asks when the map's rope file is damaged and no rope is marked.
ROPE_FILE_DAMAGED_QUESTION = ("This map's rope file is damaged and no ropes are marked. "
                              "Save with no ropes and remove the rope file?")
ROPE_FILE_NOT_LOADED_TEXT = ("The map's nodes were loaded without its ropes. "
                             "Mark the ropes again and save to replace the file.")

# The Ropes panel (H92, plan Task 3b, D3).
ROPE_SCAN_FRAMES = 30          # Find ropes collects this many frames ...
ROPE_SCAN_EVERY_MS = 100       # ... one every this many ms (3 s in all)
ROPE_SELECT_PX = 2             # native px; a click this close to a rope's line selects the rope
ROPE_BOX_MAX = 999             # the number boxes' arrow limit (typed values are checked, not clamped)
FIND_ROPES_TEXT = "Finding ropes: keep the character moving for 3 seconds..."
ADD_ROPE_TOP_TEXT = "Add rope: click the rope's top end, where a node on the platform above would sit."
ADD_ROPE_BOTTOM_TEXT = "Now click its bottom end, where a node on the platform below would sit."
MINIMAP_NOT_FOUND_TEXT = "Minimap not found yet"
ROPE_BOX_LABELS = {"x": "x", "top_y": "top y", "bottom_y": "bottom y"}

# The find that runs by itself (AUTOFIND162; Hong, 2026-11-12: "the attempt to find ropes should ways be done no matter what
# and its implications should be displayed fom the tget go as opposed to me needing to click find ropes"). Its notice sits
# under the status line and, unlike the status line, is not cleared by a click.
ROPE_FINDING_NOTICE = "Finding ropes on the minimap (3 seconds)..."
ROPE_HINT_TEXT = ("A character standing still on a rope can hide it from the find. Move the character, then press "
                  "Find ropes if a rope seems missing.")
# Shown instead of a find when the editor must not run one for the map it just loaded (AUTOFIND163).
ROPE_SKIP_DAMAGED_TEXT = ("No automatic find after this load: the map's rope file could not be read, and a find would let "
                          "Save replace that file without asking first. Press Find ropes to look anyway.")
# AUTOFIND163 M3: the one thing a map file keeps about the minimap it was made on is its `# minimap_size=` line, so a find after
# a load runs only when that line is there and is the live minimap's size.
ROPE_SKIP_NO_SIZE_TEXT = ("No automatic find after this load: the map file does not say which minimap size it was made on, so "
                          "the editor cannot tell whether the game is showing this map. Press Find ropes to look on the live "
                          "minimap.")
ROPE_SKIP_OTHER_SIZE_TEXT = ("No automatic find after this load: the map was made on a different minimap size than the live "
                             "one. Press Find ropes to look anyway.")
# LOST171: the capture has lost the minimap, so its frame is the last one before it; the editor's own find waits (the button says
# `REFUSAL_TEXTS` in the status line). Both notices are in the past tense and say what to press, because a notice stays
# on screen after the minimap is back (LOST181 m1): nothing clears them but the next find or load. The same holds while the
# capture restarts; after the give-up nothing comes back, so there the notices say what the window says (INT2R m2, m3).
ROPE_SKIP_LOST_TEXT = ("No automatic find ran: the minimap was lost just before it would have started. Press Find ropes to look "
                       "for ropes now.")
ROPE_FIND_LOST_TEXT = ("The rope find stopped: the minimap was lost while it was collecting frames. Press Find ropes to look "
                       "for ropes again.")  # LOST181 m2
ROPE_SKIP_TEXTS = {  # by `read_minimap`'s message: the editor's own find that did not start
    LOST_TEXT: ROPE_SKIP_LOST_TEXT,
    CAPTURE_DOWN_TEXT: ("Helix did not look for ropes by itself, because its screen capture had just stopped. Press Find ropes "
                        "to look for ropes now."),
    CAPTURE_GAVE_UP_TEXT: f"No automatic find ran. {CAPTURE_GAVE_UP_TEXT}"}
ROPE_FIND_STOPPED_TEXTS = {  # and a find that was dropped while it collected
    LOST_TEXT: ROPE_FIND_LOST_TEXT,
    CAPTURE_DOWN_TEXT: ("The rope find stopped: the screen capture stopped while it was collecting frames. Press Find ropes to "
                        "look for ropes again."),
    CAPTURE_GAVE_UP_TEXT: f"The rope find stopped. {CAPTURE_GAVE_UP_TEXT}"}
# The height check of the outline (OUTLINE spec 5): why it can't run. The first is the spec's; the other two are for a map
# that the game may well be showing.
HEIGHTS_WAIT_TEXT = "Heights are checked when the game shows this map."
HEIGHTS_BLOCKED_TEXTS = {
    ROPE_SKIP_DAMAGED_TEXT: "Heights are not checked: this map's rope file could not be read.",
    ROPE_SKIP_NO_SIZE_TEXT: ("Heights are not checked: the map file does not say which minimap size it was made on. Save the "
                             "map while the game shows it, then load it again."),
}
ROPE_NOTICE_BG = '#fff2b3'     # pale yellow, so it reads as a notice and not as a second status line
ROPE_NOTICE_FG = '#5c2a00'


def sameRope(a: RopeMark, b: RopeMark) -> bool:
    """One rope seen twice, by the finder's own rule (`rope_finder._same_rope`): columns within SAME_ROPE_PX whose rows
    overlap (ropes stacked in one column only touch at the platform between them, so they are two). The rope file's
    remembered deletions are matched with it (AUTOFIND163); the add-only rule against the marks is still the x test alone."""
    return abs(a.x - b.x) <= SAME_ROPE_PX and a.top_y < b.bottom_y and b.top_y < a.bottom_y


def ropeFindNotice(found: int, added: List[RopeMark], skipped: int = 0) -> str:
    """The notice after a find that ended: `found` ropes seen on the minimap, `added` of them new to the map and `skipped`
    of them left out because the rope file remembers a rope deleted there. It says what was added, what that means for
    placing nodes and for Save, that a wrong rope can be deleted (and stays deleted once saved) and that nothing is
    written before Save; the hint about a character standing still on a rope is always the last line."""
    if found == 0:
        result = "No rope found on the minimap."
    elif not added:
        result = (f"Found {found} rope{'' if found == 1 else 's'} on the minimap, "
                  + ("all already marked in this map." if skipped == 0 else "none added."))
    else:
        where = ", ".join(f"x {mark.x}" for mark in added)
        result = (f"Added {len(added)} rope{'' if len(added) == 1 else 's'} found on the minimap ({where}). "
                  f"Nodes within {KEEP_OUT_X_PX} px sideways and {KEEP_OUT_Y_PX} px of where a rope meets a platform are "
                  "refused and ringed red, and Save is blocked until they are moved. A wrong rope can be deleted: select "
                  "it and press Delete, and it stays deleted once you press Save. Ropes are written only when you press "
                  "Save.")
    if skipped:
        result += (f" Skipped {skipped} rope{'' if skipped == 1 else 's'} found where you deleted one before: a deleted "
                   "rope stays deleted. To bring one back, mark it with Add rope.")
    return f"{result}\n{ROPE_HINT_TEXT}"

# Arrow keys move the selected node (NODEMOVE159; Hong, 2026-11-12, QB240, QB241).
NODE_MOVE_PX = 1               # native px per arrow press
NODE_MOVE_SHIFT_PX = 5         # native px per Shift+arrow press
ARROW_KEY_STEPS = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}  # keysym -> (dx, dy) of one px
# Widgets that take typed text. A key typed in one edits its text first, and the window's bindings (<Delete>, the arrows) run
# after it, so they leave a key whose `event.widget` is one of these alone.
TEXT_BOX_WIDGETS = (tk.Entry, tk.Spinbox, ttk.Entry)


@dataclass
class MapEditorState:
    """Holds the editor's mutable state, isolated from the runtime PathGraph."""
    nodes: Dict[int, EditorNode] = field(default_factory=dict)
    rotation_order: List[int] = field(default_factory=list)  # blue_node local_ids
    selected_id: Optional[int] = None
    next_local_id: int = 1                                   # monotonic
    placement_nodetype: str = "orange_node"                  # default for new placements
    current_file: Optional[str] = None
    dirty: bool = False                                      # any unsaved mutation since last save/load
    # Ropes (H91, H94): marks in map coordinates. After any change to `ropes` or `selected_rope`, call
    # `_recomputeDirty()` then `_renderNodes()`; the dirty flag, the red rings and the Save block follow from `ropes`.
    ropes: List[RopeMark] = field(default_factory=list)
    selected_rope: Optional[int] = None                      # index into `ropes`, drawn thicker
    rope_extra: Dict[str, object] = field(default_factory=dict)  # the loaded rope file's unknown keys; a save keeps them
    # The places the rope file remembers a rope was deleted (`deleted_ropes`, AUTOFIND163), as of the last load or save. The
    # find leaves them empty. What a save writes is `MapEditor._effectiveDeleted()`, which adds the deletions made since.
    deleted_ropes: List[RopeMark] = field(default_factory=list)
    # A rope file was read at load without error, or this editor has written one since. A map with no rope file beside
    # it leaves this false, so saving a map without ropes writes no rope file.
    rope_file_read: bool = False
    # "Add rope" (Task 3b): `add_rope_armed` is set by the button and cleared by the second click or a load;
    # `adding_rope` is the first click (the top end), None until it is made. `Optional[Tuple[int, int]]` has no value
    # for "armed, no click yet", hence the second field.
    adding_rope: Optional[Tuple[int, int]] = None
    add_rope_armed: bool = False
    # The answers about floors (OUTLINE spec 4), as pairs of local_ids so that they move with their points: the pairs answered
    # "gap", and the pairs still open in spite of their end marks. One whose point is gone stays here until the next save.
    gaps: Set[IdPair] = field(default_factory=set)
    still_open: Set[IdPair] = field(default_factory=set)
    # The points whose height he chose himself (`# outline_kept=`): local_id -> the x it was kept at. A point that was
    # deleted or stands at another x is not kept any more; read it through `keptPlaces`.
    kept: Dict[int, int] = field(default_factory=dict)
    # The points Helix moved onto the floor the minimap shows: local_id -> the y he had given the point. No entry: the point
    # stands where he put it. A move of his own drops the entry (`OutlineCheck.arrowed`).
    placed: Dict[int, int] = field(default_factory=dict)


@dataclass(frozen=True)
class LoadedMap:
    """What the last successful load told the editor about the map, for deciding whether the editor's own find may run
    for it (`_ropeFindSkipReason`)."""
    rope_file_failed: bool   # the map's rope file existed but could not be read (the load opened the nodes with no ropes)
    minimap_size: Optional[Tuple[int, int]]  # the CSV's `# minimap_size=` line (native px); None for a legacy CSV without one


class MapEditor:
    def __init__(self, parent_tk, controller, sharedInfo, *, auto_find_ropes: bool = True):
        """
        parent_tk:   the main GUI's tk.Tk instance (used as Toplevel parent).
        controller:  shared Controller; the editor uses controller.agent (buildPathGraphFor, characterClass, the edge
                     tolerance levels).
        sharedInfo:  shared minimap-frame buffer + lock.
        auto_find_ropes: the editor runs the rope find by itself, once when its canvas is built and once after every
                     successful load (AUTOFIND162). Tests turn it off so a window starts no scan of its own.
        """
        self.controller = controller
        self.sharedInfo = sharedInfo
        self._auto_find_ropes = auto_find_ropes
        self._loaded_map: Optional[LoadedMap] = None  # None until a load goes ahead
        self.state = MapEditorState()

        # Saved baseline for state-comparison dirty tracking. Deep-copied on save/load so
        # in-place EditorNode flag toggles can't accidentally mutate the baseline. Initial
        # empty values match the empty initial state, so place-then-delete returns to clean
        # without needing an explicit __init__ snapshot.
        self._saved_nodes: Dict[int, EditorNode] = {}
        self._saved_rotation: List[int] = []
        self._saved_ropes: List[RopeMark] = []
        # `state.gaps`, `state.still_open`, `state.kept`
        self._saved_answers: Tuple[Set[IdPair], Set[IdPair], Dict[int, int]] = (set(), set(), {})
        # The ropes the editor has seen: those of the loaded or saved file, and those its finds added since. One of them
        # that is no longer on the map was deleted or moved away, and the next save remembers its place (`_effectiveDeleted`).
        # A rope that was only ever marked by hand since the last save is not in it, so removing that remembers nothing.
        self._known_ropes: List[RopeMark] = []

        # Find ropes (Task 3b): the frames collected so far, None while no collection runs; the ticks done.
        # The generation numbers the collections: each `after` tick carries its collection's number and stops when it is
        # no longer the current one, so a collection cancelled by `_load` cannot keep running beside a new one.
        self._rope_scan_frames: Optional[List[np.ndarray]] = None
        self._rope_scan_ticks = 0
        self._rope_scan_generation = 0
        self._rope_scan_auto = False  # the collection in flight (or last run) was started by the editor, not the button
        self._rope_scan_for_heights = False  # it looks at the heights of the platforms only, and not for ropes (O4b)
        self._rope_notice_is_find_result = False  # the notice on screen reports a find that ended (`_dropStaleRopeNotice`)

        self.window = tk.Toplevel(parent_tk)
        self.window.title("Map Editor — untitled")
        self.window.geometry(f"{WINDOW_INITIAL_WIDTH}x{WINDOW_INITIAL_HEIGHT}")

        # Per-window zoom state and fonts. Per-instance tkfont.Font objects (not the global
        # named system fonts) so resizing them only affects widgets in this editor window.
        # Bindings live on self.window (not bind_all), so main GUI keystrokes don't trigger
        # editor zoom and vice versa.
        self.zoom_factor = 1.0
        self._base_font_sizes = {
            "body": FONT_BODY_SIZE,
            "header": FONT_HEADER_SIZE,
            "section": FONT_BODY_SIZE,
        }
        default_family = tkfont.nametofont("TkDefaultFont").cget("family")
        self._font_body = tkfont.Font(family=default_family, size=FONT_BODY_SIZE)
        self._font_header = tkfont.Font(family=default_family, size=FONT_HEADER_SIZE, weight="bold")
        self._font_section = tkfont.Font(family=default_family, size=FONT_BODY_SIZE, weight="bold")
        # Canvas-space label for blue-node local_ids; intentionally NOT in _base_font_sizes so it
        # doesn't scale with editor zoom (the minimap canvas itself is fixed-size, so labels are too).
        self._font_node_label = tkfont.Font(family=default_family, size=FONT_NODE_LABEL_SIZE, weight="bold")

        self.minimap_canvas = None
        self.minimap_canvas_bg_img_id = None
        self.minimap_canvas_width = None
        self.minimap_canvas_height = None

        self._buildLayout()
        self._bindZoomShortcuts()
        # Any click or key counts as "he is at work" for the height check. Of the window's own bindings Tk runs only the most
        # exact one, so the arrow keys and Delete say it themselves.
        self.window.bind("<Button>", self._outline.onInput)
        self.window.bind("<Key>", self._outline.onInput)
        self._waitForMinimapAndBuildCanvas()
        self._updateCanvas()

    def _buildLayout(self):
        """Top frame holds the centered minimap canvas. Bottom frame holds a vertically-scrollable
        three-column controls panel (Placement defaults | Inspector | Rotation order).

        Wheel handling binds to self.window (NOT bind_all) so it stays scoped to this Toplevel;
        the main GUI keeps its own wheel handler unaffected.
        """
        self._canvas_frame = tk.Frame(self.window, bg='gray20')
        self._canvas_frame.pack(side=tk.TOP, fill=tk.X)

        # Status line below the canvas: why a click placed nothing (and, in the Ropes panel, what a rope tool did).
        # Two lines high from the start so a long text does not move the panel.
        self._status_label = tk.Label(
            self.window, text="", anchor='nw', justify=tk.LEFT, height=2,
            wraplength=WINDOW_INITIAL_WIDTH - 2 * PANEL_PADX, bg='lightblue', font=self._font_body,
        )
        self._status_label.pack(side=tk.TOP, fill=tk.X, padx=PANEL_PADX)

        # The rope notice (AUTOFIND162): what the find saw, what it means, the hint. Not packed until it has text, then
        # packed right under the status line, so it is on screen without scrolling the panel. `_setRopeNotice` is its
        # one writer.
        self._rope_notice_label = tk.Label(
            self.window, text="", anchor='nw', justify=tk.LEFT, wraplength=WINDOW_INITIAL_WIDTH - 2 * PANEL_PADX - 12,
            bg=ROPE_NOTICE_BG, fg=ROPE_NOTICE_FG, font=self._font_body, relief=tk.SOLID, borderwidth=1, padx=6, pady=4,
        )

        panel_outer = tk.Frame(self.window, bg='lightblue')
        panel_outer.pack(side=tk.BOTTOM, fill=tk.BOTH, expand=True)
        self._panel_outer = panel_outer  # `_setRopeNotice` packs the notice before it, which is right under the status line

        self._panel_canvas = tk.Canvas(
            panel_outer, bg='lightblue', highlightthickness=0, borderwidth=0,
        )
        panel_scrollbar = tk.Scrollbar(
            panel_outer, orient='vertical', command=self._panel_canvas.yview,
        )
        self._panel_canvas.configure(yscrollcommand=panel_scrollbar.set)
        self._panel_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        panel_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self._panel_frame = tk.Frame(self._panel_canvas, bg='lightblue')
        panel_window_id = self._panel_canvas.create_window(
            (0, 0), window=self._panel_frame, anchor='nw',
        )
        self._panel_frame.bind(
            '<Configure>',
            lambda e: self._panel_canvas.configure(scrollregion=self._panel_canvas.bbox('all')),
        )
        self._panel_canvas.bind(
            '<Configure>',
            lambda e: self._panel_canvas.itemconfig(panel_window_id, width=e.width),
        )

        def _on_panel_wheel(event):
            widget = event.widget
            while widget is not None and widget is not self.window:
                if widget is panel_outer:
                    self._panel_canvas.yview_scroll(int(-1 * (event.delta / 120)), 'units')
                    return 'break'
                widget = widget.master
        self.window.bind('<MouseWheel>', _on_panel_wheel)

        tk.Label(
            self._panel_frame, text="Map Editor", bg='lightblue', font=self._font_header,
        ).grid(row=0, column=0, columnspan=3, pady=(PANEL_PADY, 8), sticky='ew')

        # Three equal-width column bays. minsize keeps the longest checkbox label legible even
        # if the user shrinks the window narrower than the natural 3-column width.
        for c in range(3):
            self._panel_frame.grid_columnconfigure(
                c, weight=1, uniform='cols', minsize=COLUMN_MIN_WIDTH_PX,
            )

        placement_col = tk.Frame(self._panel_frame, bg='lightblue')
        placement_col.grid(row=1, column=0, padx=PANEL_PADX, pady=4, sticky='nsew')
        inspector_col = tk.Frame(self._panel_frame, bg='lightblue')
        inspector_col.grid(row=1, column=1, padx=PANEL_PADX, pady=4, sticky='nsew')
        rotation_col = tk.Frame(self._panel_frame, bg='lightblue')
        rotation_col.grid(row=1, column=2, padx=PANEL_PADX, pady=4, sticky='nsew')

        # Sticky flag defaults baked into newly-placed nodes. Independent from the inspector's
        # flag checkboxes (which edit the selected node). Lets the user batch-place a run of
        # nodes that all share a flag config without ticking it per-node.
        tk.Label(
            placement_col, text="Placement defaults",
            bg='lightblue', fg=SECTION_HEADER_FG, font=self._font_section,
        ).pack(anchor='w', pady=(0, 4))

        self._placement_var = tk.StringVar(value="orange_node")
        for label, value in (("blue_node", "blue_node"), ("orange_node", "orange_node")):
            tk.Radiobutton(
                placement_col, text=label, variable=self._placement_var, value=value,
                bg='lightblue', font=self._font_body, command=self._onPlacementChange,
            ).pack(anchor='w', padx=PANEL_PADX)

        self._placement_flag_vars = {
            "can_fall": tk.BooleanVar(),
            "fall_dist_exceeds_vertical_tp": tk.BooleanVar(),
            "is_left_platform_edge": tk.BooleanVar(),
            "is_right_platform_edge": tk.BooleanVar(),
        }
        for field_name, var in self._placement_flag_vars.items():
            tk.Checkbutton(
                placement_col, text=field_name, variable=var,
                bg='lightblue', font=self._font_body,
            ).pack(anchor='w', padx=PANEL_PADX)

        tk.Label(
            inspector_col, text="Inspector",
            bg='lightblue', fg=SECTION_HEADER_FG, font=self._font_section,
        ).pack(anchor='w', pady=(0, 4))

        self._inspector_pos_label = tk.Label(
            inspector_col, text="pos: —", bg='lightblue', font=self._font_body,
        )
        self._inspector_pos_label.pack(anchor='w')

        self._inspector_nodetype_var = tk.StringVar(value="orange_node")
        nodetype_row = tk.Frame(inspector_col, bg='lightblue')
        nodetype_row.pack(anchor='w')
        for label, value in (("blue", "blue_node"), ("orange", "orange_node")):
            tk.Radiobutton(
                nodetype_row, text=label, variable=self._inspector_nodetype_var, value=value,
                bg='lightblue', font=self._font_body, command=self._onInspectorNodetypeChange,
            ).pack(side=tk.LEFT)

        self._inspector_flag_vars = {
            "can_fall": tk.BooleanVar(),
            "fall_dist_exceeds_vertical_tp": tk.BooleanVar(),
            "is_left_platform_edge": tk.BooleanVar(),
            "is_right_platform_edge": tk.BooleanVar(),
        }
        for field_name, var in self._inspector_flag_vars.items():
            tk.Checkbutton(
                inspector_col, text=field_name, variable=var,
                bg='lightblue', font=self._font_body,
                command=lambda f=field_name: self._onInspectorFlagChange(f),
            ).pack(anchor='w')

        tk.Button(
            inspector_col, text="Delete", font=self._font_body,
            padx=BUTTON_PADX, pady=BUTTON_PADY, command=self._deleteSelected,
        ).pack(anchor='w', pady=(4, 0))

        tk.Label(
            rotation_col, text="Rotation order",
            bg='lightblue', fg=SECTION_HEADER_FG, font=self._font_section,
        ).pack(anchor='w', pady=(0, 4))
        self._rotation_frame = tk.Frame(rotation_col, bg='lightblue')
        self._rotation_frame.pack(fill=tk.X)

        self._show_edges_var = tk.BooleanVar(value=False)
        edges_row = tk.Frame(self._panel_frame, bg='lightblue')
        edges_row.grid(row=2, column=0, columnspan=3, sticky='w', padx=PANEL_PADX, pady=(12, 0))
        self._show_edges_cb = tk.Checkbutton(
            edges_row,
            text="Show edges",
            variable=self._show_edges_var,
            bg='lightblue', font=self._font_body,
            command=self._renderPreview,
        )
        self._show_edges_cb.pack(side=tk.LEFT)
        # "for Kanna": the class the preview is drawn for (DES-B10)
        self._show_edges_class_label = tk.Label(edges_row, bg='lightblue', font=self._font_body)
        self._show_edges_class_label.pack(side=tk.LEFT, padx=(8, 0))
        self._evaluateShowEdgesState()  # gate the checkbox on whether a character class is selected

        self._show_bands_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            self._panel_frame,
            text="Show bands",
            variable=self._show_bands_var,
            bg='lightblue', font=self._font_body,
            command=self._renderPreview,
        ).grid(row=3, column=0, columnspan=3, sticky='w', padx=PANEL_PADX)

        # Orphan highlight is a separate render path (not a "preview" overlay) — it draws
        # over the dots, not behind them, so toggling re-runs _renderNodes (which sequences
        # preview → dots → orphan X → selected ring).
        self._show_orphans_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            self._panel_frame,
            text="Highlight orphans",
            variable=self._show_orphans_var,
            bg='lightblue', font=self._font_body,
            command=self._renderNodes,
        ).grid(row=4, column=0, columnspan=3, sticky='w', padx=PANEL_PADX)

        # Ropes section (H92, D3): Find ropes, Add rope, and for the selected rope its three number boxes and Delete rope.
        # Its own child frame, like the File section below.
        ropes_section = tk.Frame(self._panel_frame, bg='lightblue')
        ropes_section.grid(row=5, column=0, columnspan=3, sticky='ew', padx=PANEL_PADX, pady=(12, 0))
        tk.Label(
            ropes_section, text="Ropes",
            bg='lightblue', fg=SECTION_HEADER_FG, font=self._font_section,
        ).pack(anchor='w', pady=(0, 4))
        rope_buttons = tk.Frame(ropes_section, bg='lightblue')
        rope_buttons.pack(anchor='w')
        tk.Button(
            rope_buttons, text="Find ropes", font=self._font_body, command=self._findRopes,
        ).pack(side=tk.LEFT, padx=(0, 8), pady=2)
        tk.Button(
            rope_buttons, text="Add rope", font=self._font_body, command=self._startAddRope,
        ).pack(side=tk.LEFT, pady=2)
        rope_boxes = tk.Frame(ropes_section, bg='lightblue')
        rope_boxes.pack(anchor='w', pady=(4, 0))
        self._rope_vars = {name: tk.StringVar() for name in ROPE_BOX_LABELS}
        self._rope_boxes = {}
        for name, label in ROPE_BOX_LABELS.items():
            tk.Label(rope_boxes, text=label, bg='lightblue', font=self._font_body).pack(side=tk.LEFT, padx=(8, 2))
            box = tk.Spinbox(
                rope_boxes, from_=0, to=ROPE_BOX_MAX, width=5, font=self._font_body,
                textvariable=self._rope_vars[name], command=lambda n=name: self._applyRopeBox(n),
            )
            box.bind('<Return>', lambda e, n=name: self._applyRopeBox(n))
            box.bind('<FocusOut>', lambda e, n=name: self._applyRopeBox(n))
            box.pack(side=tk.LEFT)
            self._rope_boxes[name] = box
        self._delete_rope_button = tk.Button(
            rope_boxes, text="Delete rope", font=self._font_body, command=self._deleteSelectedRope,
        )
        self._delete_rope_button.pack(side=tk.LEFT, padx=(12, 0))
        self._refreshRopeBoxes()  # no rope selected yet: the boxes are empty and disabled

        # The outlined platforms (OUTLINE spec 5): what Helix makes of the points, and the question floor or gap.
        outline_section = tk.Frame(self._panel_frame, bg='lightblue')
        outline_section.grid(row=6, column=0, columnspan=3, sticky='ew', padx=PANEL_PADX, pady=(12, 0))
        self._outline = OutlineCheck(self, outline_section, RENDER_SCALE, SECTION_HEADER_FG,
                                     WINDOW_INITIAL_WIDTH - 5 * PANEL_PADX)  # both paddings, the scroll bar, room to spare

        # File section is its own child frame so the buttons can pack(fill=tk.X) inside
        # without mixing geometry managers with the panel grid above.
        file_section = tk.Frame(self._panel_frame, bg='lightblue')
        file_section.grid(row=7, column=0, columnspan=3, sticky='ew', padx=PANEL_PADX, pady=(12, 0))
        tk.Label(
            file_section, text="File",
            bg='lightblue', fg=SECTION_HEADER_FG, font=self._font_section,
        ).pack(anchor='w', pady=(0, 4))
        tk.Button(
            file_section, text="Save", font=self._font_body, command=self._save,
        ).pack(fill=tk.X, pady=2)
        tk.Button(
            file_section, text="Save As…", font=self._font_body, command=self._saveAs,
        ).pack(fill=tk.X, pady=2)
        tk.Button(
            file_section, text="Load CSV…", font=self._font_body, command=self._load,
        ).pack(fill=tk.X, pady=2)

    def _waitForMinimapAndBuildCanvas(self):
        """
        Poll sharedInfo for a non-None minimap frame, then build the editor's
        own Canvas at minimap's native dimensions. Mirrors MapleGUI's pattern.

        Uses tk.after polling rather than time.sleep so the Tk event loop
        stays responsive while we wait.
        """
        with self.sharedInfo.minimap_frame_lock:
            frame = self.sharedInfo.minimap_frame
        if frame is None:
            self.window.after(200, self._waitForMinimapAndBuildCanvas)
            return
        h, w, _ = frame.shape
        self.minimap_canvas_height = h * RENDER_SCALE
        self.minimap_canvas_width = w * RENDER_SCALE
        self.minimap_canvas = tk.Canvas(
            self._canvas_frame,
            width=self.minimap_canvas_width,
            height=self.minimap_canvas_height,
            background='pink',
            highlightthickness=0,
            borderwidth=0,
            relief='flat',
        )
        self.minimap_canvas.pack(padx=8, pady=8)  # default side=TOP centers horizontally in the frame
        self.minimap_canvas.bind("<Button-1>", self._onCanvasClick)
        self.minimap_canvas.bind("<Button-3>", self._onCanvasRightClick)
        self.window.bind("<Delete>", self._onDeleteKey)
        self._bindArrowKeys()
        self._refreshInspector()  # start with empty inspector since no node is selected yet
        self._refreshRotation()
        self._autoFindRopes()  # the one find per open, now that there is a minimap to look at

    def _onPlacementChange(self):
        self.state.placement_nodetype = self._placement_var.get()

    def _onInspectorNodetypeChange(self):
        sid = self.state.selected_id
        if sid is None or sid not in self.state.nodes:
            return
        new_type = self._inspector_nodetype_var.get()
        node = self.state.nodes[sid]
        if node.nodetype == new_type:
            return
        old_type = node.nodetype
        node.nodetype = new_type
        if old_type == "blue_node" and sid in self.state.rotation_order:
            self.state.rotation_order.remove(sid)
        if new_type == "blue_node" and sid not in self.state.rotation_order:
            self.state.rotation_order.append(sid)
        self._recomputeDirty()
        self._refreshInspector()
        self._renderNodes()
        self._refreshRotation()

    def _onInspectorFlagChange(self, field_name):
        sid = self.state.selected_id
        if sid is None or sid not in self.state.nodes:
            return
        node = self.state.nodes[sid]
        setattr(node, field_name, bool(self._inspector_flag_vars[field_name].get()))
        self._recomputeDirty()
        self._renderNodes()  # is_left/right_platform_edge affect vertical edge validity

    def _refreshInspector(self):
        """Sync inspector widgets to the currently selected node."""
        sid = self.state.selected_id
        if sid is None or sid not in self.state.nodes:
            self._inspector_pos_label.config(text="pos: —")
            self._inspector_nodetype_var.set("orange_node")
            for var in self._inspector_flag_vars.values():
                var.set(False)
            return
        node = self.state.nodes[sid]
        self._inspector_pos_label.config(text=f"pos: {node.pos}")
        self._inspector_nodetype_var.set(node.nodetype)
        for field_name, var in self._inspector_flag_vars.items():
            var.set(getattr(node, field_name))

    def _refreshRotation(self):
        """Rebuild the rotation order list widgets from current state."""
        for child in self._rotation_frame.winfo_children():
            child.destroy()
        for idx, local_id in enumerate(self.state.rotation_order):
            node = self.state.nodes[local_id]
            row = tk.Frame(self._rotation_frame, bg='lightblue')
            row.pack(fill=tk.X)
            tk.Label(
                row,
                text=f"{idx + 1}. #{local_id} {node.pos}",
                bg='lightblue',
                font=self._font_body,
            ).pack(side=tk.LEFT)
            tk.Button(
                row, text="↑", width=2,
                font=self._font_body,
                command=lambda i=idx: self._moveRotation(i, -1),
            ).pack(side=tk.RIGHT)
            tk.Button(
                row, text="↓", width=2,
                font=self._font_body,
                command=lambda i=idx: self._moveRotation(i, +1),
            ).pack(side=tk.RIGHT)

    def _moveRotation(self, idx, delta):
        new_idx = idx + delta
        if new_idx < 0 or new_idx >= len(self.state.rotation_order):
            return
        order = self.state.rotation_order
        order[idx], order[new_idx] = order[new_idx], order[idx]
        self._recomputeDirty()
        self._refreshRotation()
        self._outline.schedule()  # other legs: the notes on places without a way change

    def _applyZoom(self):
        """Resize this editor's Font objects in place. Widgets referencing them auto-update."""
        for key, font_obj in (
            ("body", self._font_body),
            ("header", self._font_header),
            ("section", self._font_section),
        ):
            base = self._base_font_sizes[key]
            font_obj.configure(size=max(1, int(round(base * self.zoom_factor))))

    def _zoomIn(self, event=None):
        self.zoom_factor = min(ZOOM_MAX, self.zoom_factor + ZOOM_STEP)
        self._applyZoom()
        return 'break'

    def _zoomOut(self, event=None):
        self.zoom_factor = max(ZOOM_MIN, self.zoom_factor - ZOOM_STEP)
        self._applyZoom()
        return 'break'

    def _zoomReset(self, event=None):
        self.zoom_factor = 1.0
        self._applyZoom()
        return 'break'

    def _onCtrlMouseWheel(self, event):
        if event.delta > 0:
            self._zoomIn()
        else:
            self._zoomOut()
        return 'break'

    def _bindZoomShortcuts(self):
        """Scope zoom to this editor's Toplevel only — main GUI and other Toplevels unaffected."""
        self.window.bind('<Control-plus>', self._zoomIn)
        self.window.bind('<Control-equal>', self._zoomIn)
        self.window.bind('<Control-KP_Add>', self._zoomIn)
        self.window.bind('<Control-minus>', self._zoomOut)
        self.window.bind('<Control-KP_Subtract>', self._zoomOut)
        self.window.bind('<Control-0>', self._zoomReset)
        self.window.bind('<Control-MouseWheel>', self._onCtrlMouseWheel)

    def _setStatus(self, text: str) -> None:
        """Write the status line below the canvas."""
        self._status_label.config(text=text)

    def _onCanvasClick(self, event):
        """Left-click on canvas. With "Add rope" armed the click is a rope end (`_addRopeClick`). Otherwise: select an
        existing node within SELECT_RADIUS_PX; else select a rope whose line is within ROPE_SELECT_PX (`_selectRopeAt`,
        D3: node first, then rope); else, on a `?` of the outline, open its question (`OutlineCheck.click`, OUTLINE spec 5);
        else place a new node, on a floor line too, unless that spot is inside a rope's keep-out (H91): then nothing is
        placed and the status says why.

        event.x/event.y are in canvas pixels (post-scale); divide by RENDER_SCALE to get
        native minimap coords for storage and hit-testing.
        """
        # A value typed in a number box and not committed is committed before the click acts on the old selection: the
        # click's `focus_set()` below only queues the box's FocusOut, and a click that changes the selection refreshes the
        # boxes first, which would overwrite the typed value (ROPE153-R3bRR n-m1).
        self._commitRopeBoxes()
        native_x = event.x // RENDER_SCALE
        native_y = event.y // RENDER_SCALE
        # A click on the map gives the canvas the keyboard, so a Delete after it reaches `_onDeleteKey` and not a number
        # box that still holds the focus (ROPE150RR R-I2). Tk's focus record inside this window only.
        if self.minimap_canvas is not None:
            self.minimap_canvas.focus_set()
        if self.state.add_rope_armed:
            self._addRopeClick(native_x, native_y)
            return
        hit_id = self._findNodeAt(native_x, native_y)
        if hit_id is not None:
            self._outline.dropClicked()
            self.state.selected_id = hit_id
            self.state.selected_rope = None  # a node and a rope are never selected together
            self._setStatus("")
            self._recomputeDirty()
        elif self._selectRopeAt(native_x, native_y):
            self._outline.dropClicked()
            return
        elif self._outline.click(native_x, native_y):
            self._setStatus("")
            return
        else:
            rope = near_rope_end((native_x, native_y), self.state.ropes)
            if rope is not None:
                left, right = free_x(rope)
                self._setStatus(
                    f"Not placed: ({native_x}, {native_y}) is too close to the rope at x {rope.x}, "
                    f"where it meets a platform. Place it at x {left} or less, or {right} or more."
                )
                return
            self._setStatus("")
            self._placeNode(native_x, native_y)
            self._recomputeDirty()
            self._refreshRotation()
        self._refreshInspector()
        self._refreshRopeBoxes()
        self._renderNodes()

    def _onCanvasRightClick(self, event):
        """Right-click on a floor line, a grey dashed line or a `?` of the outline: open its question (OUTLINE spec 5). It
        never places or selects anything, and does nothing while "Add rope" waits for its two clicks."""
        if not self.state.add_rope_armed:
            self._outline.click(event.x // RENDER_SCALE, event.y // RENDER_SCALE, lines=True)

    def _findNodeAt(self, x, y):
        """Return local_id of the first node within SELECT_RADIUS_PX of (x, y), or None."""
        for node in self.state.nodes.values():
            nx, ny = node.pos
            if (nx - x) ** 2 + (ny - y) ** 2 <= SELECT_RADIUS_PX ** 2:
                return node.local_id
        return None

    def _placeNode(self, x, y):
        """Create a new EditorNode at (x, y) using the current placement nodetype + sticky flag defaults. Auto-selects it."""
        local_id = self.state.next_local_id
        self.state.next_local_id += 1
        flag_kwargs = {name: bool(var.get()) for name, var in self._placement_flag_vars.items()}
        node = EditorNode(
            local_id=local_id,
            nodetype=self.state.placement_nodetype,
            pos=(int(x), int(y)),
            **flag_kwargs,
        )
        self.state.nodes[local_id] = node
        if node.nodetype == "blue_node":
            self.state.rotation_order.append(local_id)
        self.state.selected_id = local_id
        self.state.selected_rope = None  # a node and a rope are never selected together

    def _deleteSelected(self):
        sid = self.state.selected_id
        if sid is None or sid not in self.state.nodes:
            return
        del self.state.nodes[sid]
        if sid in self.state.rotation_order:
            self.state.rotation_order.remove(sid)
        self.state.selected_id = None
        self._recomputeDirty()
        self._refreshInspector()
        self._renderNodes()
        self._refreshRotation()

    def _bindArrowKeys(self):
        """Bind the arrow keys on the window, like <Delete>: an arrow moves the selected node 1 px, Shift+arrow 5 px."""
        for key, (dx, dy) in ARROW_KEY_STEPS.items():
            for sequence, step in ((f"<{key}>", NODE_MOVE_PX), (f"<Shift-{key}>", NODE_MOVE_SHIFT_PX)):
                self.window.bind(sequence, lambda event, dx=dx * step, dy=dy * step: self._onArrowKey(event, dx, dy))

    def _onArrowKey(self, event, dx, dy):
        """An arrow key (NODEMOVE159): move the selected node by (dx, dy) native px. Only `pos` changes: the type, the flags
        and the node's place in the rotation order stay. It does nothing with no node selected (a rope selected, or nothing),
        before the minimap canvas exists, or when the key was typed in a number box (the Spinbox's own binding ran first:
        Left and Right move its cursor, Up and Down change its value, and a typed value must not be hijacked, as for Delete).
        A press that would take a node on the minimap off it stops on the edge pixel (0 or size-1) if it can move at all: a
        Shift+arrow from 1-4 px short of the edge does (Hong, NODEMOVE160 M3), a plain arrow from the edge pixel does nothing.
        A node that is already off the minimap (a map file can hold one, and Save warns) may still be moved toward it, never
        further out. A move into a rope's keep-out is allowed: `_renderNodes` draws the red ring and `_validateForSave` blocks
        Save until the node is moved out (Hong, QB241).
        The window's binding does not `break`, and nothing else binds the arrow keys in the editor."""
        self._outline.onInput()
        if isinstance(getattr(event, "widget", None), TEXT_BOX_WIDGETS):
            return
        sid = self.state.selected_id
        if sid is None or sid not in self.state.nodes or self.minimap_canvas_width is None or self.minimap_canvas_height is None:
            return
        node = self.state.nodes[sid]
        x, y = node.pos
        native_w = self.minimap_canvas_width // RENDER_SCALE
        native_h = self.minimap_canvas_height // RENDER_SCALE
        moved = []
        for old, delta, size in ((x, dx, native_w), (y, dy, native_h)):
            new = old + delta
            if delta and 0 <= old <= size - 1 and not 0 <= new <= size - 1:
                new = min(max(new, 0), size - 1)  # a press that would leave the minimap from it stops on the edge pixel
                if new == old:
                    return  # already on the edge pixel: nothing moves
            off = max(-new, new - (size - 1), 0)  # px beyond the range 0..size-1
            off_before = max(-old, old - (size - 1), 0)
            if delta and off > 0 and off >= off_before:
                return  # an off-map node moved further out; an axis that does not move is not checked
            moved.append(new)
        node.pos = (moved[0], moved[1])
        self._outline.arrowed(sid, up_or_down=dy != 0)
        self._recomputeDirty()
        self._refreshInspector()  # the "pos:" label
        self._refreshRotation()   # a blue node's row shows its position
        self._renderNodes()       # dot, selected ring, keep-out ring, edge preview, bands and orphan marks

    # -- the Ropes panel (H92, plan Task 3b). Every change to `state.ropes` or `state.selected_rope` below ends with the
    # contract's one rule: `_recomputeDirty()`, then `_renderNodes()`. Status texts go through `_setStatus` only.

    def _onDeleteKey(self, event=None):
        """The <Delete> key (Hong, QB235): with a rope selected it deletes that rope, as the panel's "Delete rope" does;
        otherwise `_deleteSelected` does what it always did. The binding is on the window, so a Delete typed in a number
        box (an Entry or Spinbox, which edits its own text first) reaches it too: it does nothing then (R-I2)."""
        self._outline.onInput()
        if isinstance(getattr(event, "widget", None), TEXT_BOX_WIDGETS):
            return
        if self.state.selected_rope is not None:
            self._deleteSelectedRope()
        else:
            self._deleteSelected()

    def _deleteSelectedRope(self):
        index = self.state.selected_rope
        if index is None or not 0 <= index < len(self.state.ropes):
            return
        del self.state.ropes[index]
        self.state.selected_rope = None
        self._setStatus("")
        self._recomputeDirty()
        self._dropStaleRopeNotice()
        self._refreshRopeBoxes()
        self._renderNodes()

    def _selectRopeAt(self, x, y) -> bool:
        """Select the rope whose line is within ROPE_SELECT_PX of native (x, y), the nearest column first, and clear
        the node selection. Returns False, changing nothing, when no rope is that close. Called only when no node is
        hit (D3: node first, then rope, so a node next to a rope stays selectable)."""
        best = None
        for index, mark in enumerate(self.state.ropes):
            dx = abs(x - mark.x)
            if dx <= ROPE_SELECT_PX and mark.top_y - ROPE_SELECT_PX <= y <= mark.bottom_y + ROPE_SELECT_PX:
                if best is None or dx < best[0]:
                    best = (dx, index)
        if best is None:
            return False
        self.state.selected_rope = best[1]
        self.state.selected_id = None
        self._setStatus("")
        self._recomputeDirty()
        self._refreshInspector()
        self._refreshRopeBoxes()
        self._renderNodes()
        return True

    def _refreshRopeBoxes(self):
        """Sync the number boxes and Delete rope to the selected rope: its values, enabled; with none, empty, disabled."""
        index = self.state.selected_rope
        mark = self.state.ropes[index] if index is not None and 0 <= index < len(self.state.ropes) else None
        for name, var in self._rope_vars.items():
            var.set("" if mark is None else str(getattr(mark, name)))
        widget_state = tk.DISABLED if mark is None else tk.NORMAL
        for box in self._rope_boxes.values():
            box.config(state=widget_state)
        self._delete_rope_button.config(state=widget_state)

    def _applyRopeBox(self, field_name):
        """A number box was committed (Return, leaving the box or its arrows): move the selected rope. A value that is
        not a whole number of 0 or more, or that would leave top y at or below bottom y, is refused with a status text and
        the boxes go back to the rope's values (the rope file's reader would refuse such a rope)."""
        index = self.state.selected_rope
        if index is None or not 0 <= index < len(self.state.ropes):
            return
        mark = self.state.ropes[index]
        label = ROPE_BOX_LABELS[field_name]
        text = self._rope_vars[field_name].get().strip()
        if not (text.isascii() and text.isdigit()):
            self._setStatus(f"Not changed: {label} must be a whole number, 0 or more.")
            self._refreshRopeBoxes()
            return
        value = int(text)
        if value == getattr(mark, field_name):
            self._refreshRopeBoxes()  # nothing to change; tidies the text ("0107" -> "107")
            return
        moved = replace(mark, **{field_name: value})
        if moved.top_y >= moved.bottom_y:
            self._setStatus(
                f"Not changed: top y ({moved.top_y}) must be less than bottom y ({moved.bottom_y})."
            )
            self._refreshRopeBoxes()
            return
        self.state.ropes[index] = moved
        self._setStatus("")
        self._recomputeDirty()
        self._dropStaleRopeNotice()
        self._refreshRopeBoxes()
        self._renderNodes()

    def _commitRopeBoxes(self):
        """Commit a number box whose text was typed but not committed yet. The boxes commit on Return, on leaving the box
        and on their arrows, but a click on a button (Save, Save As, Load Map, the window's close) does not take the
        keyboard from a box, so no leave event fires and the typed value would be neither saved nor counted as unsaved
        (ROPE152-R3b I2). `_save`, `_saveAs`, `_okToClose` and `_load` call this first. Only a box whose text differs from
        the selected rope is applied, because applying one resets all three boxes to the rope's values; the boxes commit
        when the user leaves them, so at most one differs. A refused value is refused as it is when leaving the box."""
        index = self.state.selected_rope
        if index is None or not 0 <= index < len(self.state.ropes):
            return
        mark = self.state.ropes[index]
        for name in ROPE_BOX_LABELS:
            if self._rope_vars[name].get() != str(getattr(mark, name)):
                self._applyRopeBox(name)
                return

    def _startAddRope(self):
        """The Add rope button: the next two canvas clicks are the rope's top end and bottom end (D3)."""
        if self.minimap_canvas is None:
            self._setStatus(MINIMAP_NOT_FOUND_TEXT)
            return
        self.state.add_rope_armed = True
        self.state.adding_rope = None
        self._setStatus(ADD_ROPE_TOP_TEXT)

    def _addRopeClick(self, x, y):
        """A canvas click while "Add rope" is armed, in native minimap coordinates as a node click gives them (QB234).
        The first click stores the top end; the second sets the bottom end and adds the rope, x from the first click.
        Two clicks at one height add nothing and keep the first."""
        first = self.state.adding_rope
        if first is None:
            self.state.adding_rope = (x, y)
            self._setStatus(ADD_ROPE_BOTTOM_TEXT)
            return
        x1, y1 = first
        if y == y1:
            self._setStatus(f"Not added: both ends are at y {y}. Click the bottom end at a different height.")
            return
        mark = RopeMark(x1, min(y1, y), max(y1, y))
        self.state.adding_rope = None
        self.state.add_rope_armed = False
        self.state.ropes.append(mark)
        self.state.selected_rope = len(self.state.ropes) - 1  # selected, so the boxes can correct the clicks
        self.state.selected_id = None
        self._setStatus(f"Added the rope at x {mark.x}, from y {mark.top_y} to y {mark.bottom_y}.")
        self._recomputeDirty()
        self._dropStaleRopeNotice()
        self._refreshInspector()
        self._refreshRopeBoxes()
        self._renderNodes()

    def _findRopes(self, auto=False):
        """The Find ropes button: collect ROPE_SCAN_FRAMES minimap frames, one every ROPE_SCAN_EVERY_MS through the
        window's `after`, then find the ropes in their per-pixel median (`_onRopeScanTick`). Pressed while collecting,
        it does nothing, but a collection for the heights gives way to it (its end checks the heights too); before the
        minimap canvas exists it only says so. `auto` marks the editor's own find
        (`_autoFindRopes`): it differs only at the end, in `_finishRopeScan`, and in where it says the minimap is lost: while
        the capture has lost the minimap, restarts or gave up (`read_minimap` gives a message) no collection starts, the
        button says so in the status line and the editor's own find in the rope notice (LOST171, Hong's sweep165-1 = B;
        INT2R m2, m3)."""
        if self.minimap_canvas is None:
            self._setStatus(MINIMAP_NOT_FOUND_TEXT)
            return
        if self._rope_scan_frames is not None and not self._rope_scan_for_heights:
            return
        message = read_minimap(self.sharedInfo)[1]
        if message is not None:  # the frame is the last one before the capture lost the minimap or broke (LOST171)
            if auto:
                self._setRopeNotice(ROPE_SKIP_TEXTS[message])
            else:
                self._setStatus(REFUSAL_TEXTS[message])
            return
        self._rope_scan_auto = auto
        self._setStatus(FIND_ROPES_TEXT)
        self._setRopeNotice(f"{ROPE_FINDING_NOTICE}\n{ROPE_HINT_TEXT}")
        self._startCollection(for_heights=False)

    def _startCollection(self, for_heights: bool) -> None:
        self._rope_scan_generation += 1
        self._rope_scan_frames = []
        self._rope_scan_ticks = 0
        self._rope_scan_for_heights = for_heights
        self.window.after(ROPE_SCAN_EVERY_MS, self._onRopeScanTick, self._rope_scan_generation)

    def _heightsBlocked(self, picture: Optional[np.ndarray] = None) -> str:
        """Why the heights of the platforms can't be checked now, as the outline panel says it; "" when they can (OUTLINE
        spec 5, "Heights need"): the rule of the editor's own rope find, and a live minimap of the map's size, or the `picture` just taken of it."""
        reason = self._ropeFindSkipReason()
        if reason in HEIGHTS_BLOCKED_TEXTS:
            return HEIGHTS_BLOCKED_TEXTS[reason]
        frame, message = read_minimap(self.sharedInfo) if picture is None else (picture, None)
        if reason or message is not None or frame is None or self.minimap_canvas_width is None \
                or self.minimap_canvas_height is None or frame.shape[:2] != (
                    self.minimap_canvas_height // RENDER_SCALE, self.minimap_canvas_width // RENDER_SCALE):
            return HEIGHTS_WAIT_TEXT
        return ""

    def _collectForHeights(self) -> bool:
        """Take a new picture for the height check, without a word in the status line; `OutlineCheck.checkHeights` gets it.
        False: a collection runs already (one for the ropes ends with a height check too)."""
        if self._rope_scan_frames is not None:
            return False
        self._startCollection(for_heights=True)
        return True

    def _autoFindRopes(self):
        """The find the editor starts by itself (AUTOFIND162): when its canvas is built and after every successful
        load. Same collection as the button, same add-only rule (`_finishRopeScan`). With no canvas yet it does nothing
        and says nothing: the canvas's own build ends in this call. Off when the editor was made with
        `auto_find_ropes=False`. When the loaded map is one the find must not run for (`_ropeFindSkipReason`), the
        notice says why and no collection starts; the button still works."""
        if not self._auto_find_ropes or self.minimap_canvas is None:
            return
        reason = self._ropeFindSkipReason()
        if reason:
            self._setRopeNotice(reason)
            return
        self._findRopes(auto=True)

    def _ropeFindSkipReason(self) -> str:
        """The notice text for why the editor's own find must not run for the map loaded now, or "" when it may. It
        reads what the load stored, so it also holds when the load came before the canvas and the canvas's build asks.
        A map whose rope file could not be read: ropes found now would fill `state.ropes`, and the Save after that
        would replace the damaged file without asking Hong's question first (AUTOFIND163 I1, QB236). A map that cannot say
        it belongs to the minimap on screen: the find samples the live minimap, which need not be this map's (AUTOFIND163
        M3). The only identity a map keeps is its `# minimap_size=` line (no map has a minimap.png of its own), so a legacy
        CSV without one, or one made on another size than the live minimap (the load's own size gate is skipped while the
        canvas is unknown, so this is where that case is caught), gets no find. Two different maps of one size still look
        alike to it."""
        loaded = self._loaded_map
        if loaded is None:
            return ""
        if loaded.rope_file_failed:
            return ROPE_SKIP_DAMAGED_TEXT
        if loaded.minimap_size is None:
            return ROPE_SKIP_NO_SIZE_TEXT
        if self.minimap_canvas_width is not None and self.minimap_canvas_height is not None:
            live = (self.minimap_canvas_width // RENDER_SCALE, self.minimap_canvas_height // RENDER_SCALE)
            if loaded.minimap_size != live:
                return ROPE_SKIP_OTHER_SIZE_TEXT
        return ""

    def _setRopeNotice(self, text: str, *, find_result: bool = False) -> None:
        """Write the rope notice under the status line; no text takes the label off the window. `find_result` says the text
        reports a find that ended (`ropeFindNotice`), which a later edit to the ropes can make untrue (`_dropStaleRopeNotice`)."""
        self._rope_notice_is_find_result = bool(text) and find_result
        label = self._rope_notice_label
        label.config(text=text)
        if text and not label.winfo_manager():
            label.pack(side=tk.TOP, fill=tk.X, padx=PANEL_PADX, pady=(0, 4), before=self._panel_outer)
        elif not text and label.winfo_manager():
            label.pack_forget()

    def _dropStaleRopeNotice(self) -> None:
        """Take the notice off the window when it reports a find that ended and the ropes have just been edited (AUTOFIND163
        M4): after he deletes the rope it said was added, or marks or moves another, "Added 1 rope found on the minimap
        (x 57)" would describe a map that is not there. The whole text goes, the hint with it; the next find or load writes a
        new one. Two notices stay because an edit does not make them untrue: "Finding ropes..." while a collection runs (its
        result replaces it) and the one that says why no find ran for this map (`_ropeFindSkipReason`). Called after
        `_recomputeDirty()` by each edit of the ropes: `_deleteSelectedRope`, `_addRopeClick` (once the rope is added) and
        `_applyRopeBox` (once it moved a rope)."""
        if self._rope_notice_is_find_result:
            self._setRopeNotice("")

    def _onRopeScanTick(self, generation):
        """One step of the collection numbered `generation`. The frame is copied under `minimap_frame_lock` into a local
        and the lock is released before any Tk call (the vision thread writes it; nothing here may hold it across Tk or a
        sleep). A tick of an older collection (one `_load` cancelled) does nothing and does not schedule another. The
        capture's state (`message_under_lock`) is read in the same lock take as the frame: a collection that finds the
        minimap lost or the capture stopped is dropped, with no ropes added and the frame not taken (the frames already
        collected are the last ones before that, and the median of them with the ones after it could mix two minimaps;
        LOST181 m2). The status line says `REFUSAL_TEXTS` and the notice `ROPE_FIND_STOPPED_TEXTS`; a collection for the
        heights ends without either (the outline panel says that it waits)."""
        frames = self._rope_scan_frames
        if generation != self._rope_scan_generation or frames is None or not self.window.winfo_exists():
            return
        with self.sharedInfo.minimap_frame_lock:
            message = message_under_lock(self.sharedInfo)
            frame = self.sharedInfo.minimap_frame
            copied = None if frame is None else frame.copy()
        if message is not None:
            self._rope_scan_frames = None
            if not self._rope_scan_for_heights:
                self._setStatus(REFUSAL_TEXTS[message])
                self._setRopeNotice(ROPE_FIND_STOPPED_TEXTS[message])
            self._outline.pictureDropped()
            return
        if copied is not None:
            frames.append(copied)
        self._rope_scan_ticks += 1
        if self._rope_scan_ticks < ROPE_SCAN_FRAMES:
            self.window.after(ROPE_SCAN_EVERY_MS, self._onRopeScanTick, generation)
            return
        self._rope_scan_frames = None
        if not self._rope_scan_for_heights:
            self._finishRopeScan(frames, self._rope_scan_auto)
            return
        median = median_frame(frames)
        if is_successful(median):
            self._outline.checkHeights(median.unwrap())
        else:
            self._outline.pictureDropped()

    def _finishRopeScan(self, frames, auto=False):
        """The end of a collection: add the ropes in the median of its frames that no earlier mark is within SAME_ROPE_PX
        of (only adds: a saved mark is never touched), say so in the status line and in the notice. The added ropes make
        the editor dirty and are written only by a save. The one exception is the editor's own find (`auto`) on an
        untitled map with no nodes: it has nothing of his to lose and no file to save the ropes to, so the ropes it adds
        join the saved baseline and the map stays clean, until he changes something (AUTOFIND162; Hong: "Only when I
        press Save"). Then the heights of all platforms are checked on the same picture (OUTLINE spec 3)."""
        median = median_frame(frames)
        if not is_successful(median):
            self._setStatus(median.failure())
            self._setRopeNotice(f"Rope find failed: {median.failure()}\n{ROPE_HINT_TEXT}")
            self._outline.pictureDropped()
            return
        found = find_ropes(median.unwrap())
        marked = list(self.state.ropes)  # a found rope is skipped only when an earlier mark is that close, not one found now
        deleted = self._effectiveDeleted()  # where a rope was deleted: in the rope file, or in this session
        added: List[RopeMark] = []
        skipped = 0
        for rope in found:
            if any(abs(rope.x - mark.x) <= SAME_ROPE_PX for mark in marked):
                continue  # already marked
            if any(sameRope(rope, gone) for gone in deleted):
                skipped += 1  # a rope he deleted stays deleted
                continue
            added.append(rope)
        self.state.ropes.extend(added)
        self._known_ropes.extend(added)
        if auto and self.state.current_file is None and not self.state.nodes:
            self._saved_ropes = self._saved_ropes + added  # an edit of his own to the ropes still differs from this
        if len(found) == 0:
            self._setStatus("Found no rope")
        else:
            new = "" if len(added) == len(found) else (f", {len(added)} new" if added else ", none new")
            self._setStatus(f"Found {len(found)} rope" + ("" if len(found) == 1 else "s") + new)
        self._setRopeNotice(ropeFindNotice(len(found), added, skipped), find_result=True)
        self._recomputeDirty()
        self._renderNodes()
        self._outline.checkHeights(median.unwrap(), after_rope_find=True)

    def _recomputeDirty(self):
        """Compare current state against the saved baseline; flip dirty + refresh title only if it changed.

        Replaces the one-way _markDirty flag. Place-then-delete, flag toggle-untoggle, and reorder-back
        correctly return the editor to clean because state matches baseline. Uses dataclass equality
        on EditorNode (auto-generated by @dataclass) and list equality on rotation_order.
        """
        was_dirty = self.state.dirty
        self.state.dirty = (
            self.state.nodes != self._saved_nodes
            or self.state.rotation_order != self._saved_rotation
            or self.state.ropes != self._saved_ropes
            or set(self._effectiveDeleted()) != set(self.state.deleted_ropes)
            or (self.state.gaps, self.state.still_open, self.state.kept) != self._saved_answers
        )
        if self.state.dirty != was_dirty:
            self._refreshTitle()

    def _effectiveDeleted(self) -> List[RopeMark]:
        """The places the rope file should remember as deleted (AUTOFIND163, Hong's rope163-1): the file's own, minus those
        a mark on the map now covers (a rope marked again there clears the deletion), plus every rope the editor has seen
        (`_known_ropes`) that no mark covers any more. It is worked out from the map as it is, not from a log of edits,
        so a rope moved a pixel at a time is remembered where it started, a rope moved away and back is remembered
        nowhere, and a rope marked by hand and deleted again before any save leaves nothing. A mark covers a place when it
        is the same rope (`sameRope`), so a rope moved 2 px or less needs no memory: the find's add-only rule already
        treats the found rope as the one he moved. Save writes this and the baseline holds it (`state.deleted_ropes`)."""
        marks = self.state.ropes
        result = [gone for gone in self.state.deleted_ropes if not any(sameRope(gone, mark) for mark in marks)]
        for seen in self._known_ropes:
            if not any(sameRope(seen, mark) for mark in marks) and not any(sameRope(seen, gone) for gone in result):
                result.append(seen)
        return result

    def _refreshTitle(self):
        """Composes the title bar from dirty marker + current file name (basename only)."""
        prefix = "* " if self.state.dirty else ""
        name = Path(self.state.current_file).name if self.state.current_file else "untitled"
        self.window.title(f"{prefix}{name} — Map Editor")

    def _save(self):
        """Save to current_file; falls through to Save As when none is set.

        Pre-save validation runs BEFORE any file dialog so the user isn't asked to pick
        a filename for a save that will be rejected.
        """
        self._commitRopeBoxes()
        if not self._okToSave():
            return
        if self.state.current_file is None:
            self._promptAndWrite()
        else:
            self._writeTo(self.state.current_file)

    def _saveAs(self):
        """Always prompts for a path (useful for renaming the file under edit).

        Pre-save validation runs BEFORE the file dialog opens.
        """
        self._commitRopeBoxes()
        if not self._okToSave():
            return
        self._promptAndWrite()

    def _okToSave(self) -> bool:
        """Run validation and surface block/warn modals. Returns True iff save should proceed."""
        verdict, message = self._validateForSave()
        if verdict == "block":
            messagebox.showerror("Cannot save", message, parent=self.window)
            return False
        if verdict == "warn":
            proceed = messagebox.askokcancel(
                "Validation warnings", message, parent=self.window,
            )
            if not proceed:
                return False
        return True

    def _promptAndWrite(self):
        """Open Save As dialog and write to the chosen path. Assumes _okToSave already passed."""
        path = filedialog.asksaveasfilename(
            parent=self.window,
            title="Save Map As",
            initialdir="maps",
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
        )
        if not path:
            return
        self._writeTo(path)

    def _validateForSave(self):
        """Pre-save check. Returns one of:
          ("ok", "")        — proceed silently
          ("warn", message) — show askokcancel; OK proceeds, Cancel aborts
          ("block", message) — show showerror; abort save unconditionally

        Hard block: rotation_order empty (no blue_nodes — agent has nothing to rotate to).
        Soft warnings: duplicate positions, off-minimap positions, orphan nodes.
        """
        # rotation_order is kept in lockstep with blue_node membership by _placeNode,
        # _deleteSelected, _onInspectorNodetypeChange, and CSV load; empty ⇔ no blue_nodes.
        if not self.state.rotation_order:
            return ("block",
                    "Cannot save: at least one blue_node is required.\n"
                    "The agent has nothing to rotate to.")

        # Nodes inside a rope's keep-out (H91, Hong's pick "Refuse and block Save"): loaded from a file, or left there
        # when a rope was added or moved. The click refusal in _onCanvasClick keeps new ones out.
        near_ropes = [(n, rope) for n in self.state.nodes.values()
                      if (rope := near_rope_end(n.pos, self.state.ropes)) is not None]
        if near_ropes:
            lines = ["Cannot save: these nodes are too close to a rope where it meets a platform:"]
            for n, rope in near_ropes:
                left, right = free_x(rope)
                lines.append(
                    f"#{n.local_id} {n.pos}: rope at x {rope.x}; place it at x {left} or less, or {right} or more"
                )
            return ("block", "\n".join(lines))

        issues = []

        positions = {}
        for node in self.state.nodes.values():
            positions.setdefault(node.pos, []).append(node.local_id)
        dupes = {p: ids for p, ids in positions.items() if len(ids) > 1}
        # One bullet per affected node so each issue requiring a fix is visually distinct;
        # include position so the user can match the ID to a dot on the minimap without
        # toggling "Highlight orphans" on.
        # Duplicates group by position (one bullet per colliding pos with all node IDs), since
        # the unit of repair is the position — move one of the colliding dots. Off-bounds and
        # orphans below bullet per-node because each is fixed independently.
        if dupes:
            issues.append("Duplicate positions:")
            for pos, ids in dupes.items():
                issues.append(f"  • {pos}: nodes #{', #'.join(str(i) for i in ids)}")

        # node.pos is in native minimap coords; canvas dimensions are scaled by RENDER_SCALE,
        # so divide back to compare against the native frame. Clicks always land inside the
        # canvas (i.e., in-bounds native pos), so this check only fires for CSV-loaded nodes
        # with out-of-range coords.
        if self.minimap_canvas_width is not None and self.minimap_canvas_height is not None:
            native_w = self.minimap_canvas_width // RENDER_SCALE
            native_h = self.minimap_canvas_height // RENDER_SCALE
            off_nodes = [
                n for n in self.state.nodes.values()
                if not (0 <= n.pos[0] < native_w and 0 <= n.pos[1] < native_h)
            ]
            if off_nodes:
                issues.append(f"Nodes outside minimap bounds ({native_w}x{native_h}):")
                for n in off_nodes:
                    issues.append(f"  • #{n.local_id} at {n.pos}")

        # Same accepted tradeoff as the edge-preview path (Task 12): bumps Node.node_id_counter.
        path_graph, id_to_node = self._buildPreviewGraph()
        if path_graph is None:
            # No character selected — orphan detection requires a built graph.
            # Skip it; the other validations above (rotation_order, duplicates,
            # off-bounds) still apply, so save-with-no-character stays usable.
            pass
        else:
            # a node reached only by a teleport link of the walker's (anymap182-1) is no orphan
            connected_nodes = self._previewConnectedNodes(path_graph, self._buildPreviewRoute(path_graph))
            orphan_nodes = [
                self.state.nodes[lid] for lid, n in id_to_node.items()
                if n not in connected_nodes
            ]
            if orphan_nodes:
                issues.append("Orphan nodes (no link the walker can use):")  # Task 4b: a dropped gap is still drawn
                for n in orphan_nodes:
                    issues.append(f"  • #{n.local_id} at {n.pos}")

        if issues:
            return ("warn", "\n".join(issues) + "\n\nSave anyway?")
        return ("ok", "")

    def _writeTo(self, path):
        """Pure I/O step: write current editor state to path; show success/failure modal.

        Validation is the caller's responsibility (`_okToSave` runs in `_save` /
        `_saveAs` before any file dialog).
        """
        # Pass current native minimap dims so read_editor_nodes can compare on load.
        # canvas width/height are stored at RENDER_SCALE; metadata must reflect native
        # pixel space because EditorNode.pos is in native coords.
        minimap_size = None
        if self.minimap_canvas_width is not None and self.minimap_canvas_height is not None:
            minimap_size = (
                self.minimap_canvas_width // RENDER_SCALE,
                self.minimap_canvas_height // RENDER_SCALE,
            )
        # The rope file beside the CSV (H94). With no ropes marked and a damaged rope file at the target, ask before
        # anything is written (Hong, QB236): Yes removes the file, No leaves it. Either way the CSV is written.
        rope_path = rope_file_for(Path(path))
        rope_file_problem = None  # the reader's message, when the rope file beside the target cannot be read
        if not self.state.ropes:
            existing_ropes = read_ropes(rope_path)
            if not is_successful(existing_ropes):
                rope_file_problem = existing_ropes.failure()
        rope_file_damaged = rope_file_problem is not None
        # Hong's sentence stays as he worded it; the reader's own message follows it, so a rope file from a newer Helix or
        # one that cannot be opened says why it failed before anyone answers Yes (ROPE152-R3a M1).
        remove_rope_file = rope_file_damaged and messagebox.askyesno(
            "Rope file damaged", f"{ROPE_FILE_DAMAGED_QUESTION}\n\n{rope_file_problem}",
            default=messagebox.NO, parent=self.window,
        )
        # The answers about floors as the file holds them (OUTLINE spec 4): some become end marks on two points.
        outline, completion = filledOutline(self.state, self.controller.agent)
        nodes = {local_id: replace(self.state.nodes[local_id], is_left_platform_edge=node.left_end,
                                   is_right_platform_edge=node.right_end)
                 for local_id, node in zip(outline.ids, outline.nodes)}
        result = write_editor_nodes(
            path,
            nodes,
            self.state.rotation_order,
            minimap_size=minimap_size,
            gaps=outline.gaps,
            still_open=outline.still_open,
            kept=keptPlaces(self.state),
        )
        if not is_successful(result):
            messagebox.showerror(
                "Save failed",
                f"Could not write {path}:\n\n{result.failure()}",
                parent=self.window,
            )
            return
        # The CSV is written. A rope file is written when ropes are marked, when a rope file was read (so ropes deleted
        # from a good file stay deleted and its unknown keys are kept) or when a deletion is to be remembered; a map with
        # none of these stays one file.
        rope_error = None
        deleted = tuple(self._effectiveDeleted())  # where a rope was deleted: the file remembers it (AUTOFIND163)
        if rope_file_damaged:
            if remove_rope_file:
                try:
                    rope_path.unlink(missing_ok=True)
                    self.state.rope_file_read = False
                except OSError as error:
                    rope_error = f"{rope_path} could not be removed: {error.strerror or error}."
        elif self.state.ropes or self.state.rope_file_read or deleted:
            rope_result = write_ropes(
                rope_path, RopeFile(tuple(self.state.ropes), minimap_size, self.state.rope_extra, deleted),
            )
            if is_successful(rope_result):
                self.state.rope_file_read = True
            else:
                rope_error = rope_result.failure()
        if rope_error is not None:
            messagebox.showerror(
                "Save failed",
                f"The map was written to {path}, but its rope file was not:\n\n{rope_error}",
                parent=self.window,
            )
            return
        self.state.current_file = path
        storeAnswers(self.state, outline)
        self.state.kept = {local_id: x for local_id, x in self.state.kept.items() if isKept(self.state, local_id)}
        moved_px = movedPx(self.state, self._saved_nodes)
        self._snapshotSavedBaseline()
        self._refreshInspector()  # an end box of the selected node may be ticked now
        messagebox.showinfo(
            "Saved",
            savedText(path, outline, len(completion.open_pairs), self._outline.heightQuestionCount(), moved_px,
                      self._outline.movedOnto()),
            parent=self.window,
        )

    def _snapshotSavedBaseline(self):
        """Snapshot current state as the new saved baseline; clear dirty + refresh title.

        Called after successful save or load. Deep-copies nodes so subsequent in-place flag
        toggles on EditorNode instances don't mutate the baseline; rotation_order is shallow-
        copied (its int contents are immutable).
        """
        self._saved_nodes = copy.deepcopy(self.state.nodes)
        self._saved_rotation = list(self.state.rotation_order)
        self._saved_ropes = list(self.state.ropes)  # RopeMark is frozen, so a shallow copy is a snapshot
        self._saved_answers = (set(self.state.gaps), set(self.state.still_open), dict(self.state.kept))
        self.state.deleted_ropes = self._effectiveDeleted()  # before `_known_ropes` is reset: it holds what was deleted
        self._known_ropes = list(self.state.ropes)
        self.state.dirty = False
        self._refreshTitle()

    def _load(self):
        """Load a CSV into the editor.

        If state is dirty, prompts Save/Discard/Cancel first:
          - Cancel: abort the load entirely.
          - Save: run the standard save flow (silent overwrite if current_file is set,
            else Save As). Afterwards, if state is still dirty (Save As cancelled OR
            write_editor_nodes failed), abort the load. Otherwise proceed.
          - Discard: fall through to the load dialog, abandoning unsaved changes.
        A Find ropes collection still running is cancelled once the load goes ahead (not when it is refused or cancelled:
        the editor state is unchanged then, and so is the collection).
        """
        self._commitRopeBoxes()  # a typed number box counts as an unsaved change
        if self.state.dirty:
            name = Path(self.state.current_file).name if self.state.current_file else "untitled"
            resp = messagebox.askyesnocancel(
                "Unsaved changes",
                f"You have unsaved changes to {name}.\nSave before loading?",
                parent=self.window,
            )
            if resp is None:
                return  # user cancelled
            if resp is True:
                self._save()
                # If user cancelled Save As, current_file may still be None and dirty still True.
                if self.state.dirty:
                    return
            # resp is False: discard — fall through to the load dialog.

        path = filedialog.askopenfilename(
            parent=self.window,
            title="Load Map CSV",
            initialdir="maps",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not path:
            return  # user cancelled the load dialog

        result = read_editor_nodes(path)
        if not is_successful(result):
            reason = result.failure()
            print(f"[MapEditor] Load failed for {path}: {reason}")  # dev log
            messagebox.showerror(
                "Could not load map",
                f"{reason}\n\n"
                "Your current editor state has not been changed.",
                parent=self.window,
            )
            return

        nodes_list, rotation_order, metadata = result.unwrap()

        # Metadata-based dimension gate (Task 19). When `minimap_size` metadata is
        # present, it's authoritative - mismatch aborts the load even if all nodes
        # happen to fit current bounds. Legacy CSVs (no metadata) skip this block
        # and fall through to the per-node bounds check below.
        if self.minimap_canvas_width is not None and self.minimap_canvas_height is not None:
            native_w = self.minimap_canvas_width // RENDER_SCALE
            native_h = self.minimap_canvas_height // RENDER_SCALE
            saved_dims = metadata.get('minimap_size')
            if saved_dims is not None and saved_dims != (native_w, native_h):
                messagebox.showerror(
                    "Could not load map",
                    f'Could not load "{Path(path).name}".\n\n'
                    f"Minimap dimension saved as {saved_dims[0]}x{saved_dims[1]}; "
                    f"current minimap is {native_w}x{native_h}.\n\n"
                    "Fix: ensure your current minimap dimensions match the minimap "
                    "dimensions in use when this CSV was created.\n\n"
                    "Your current editor state has not been changed.",
                    parent=self.window,
                )
                return

        # Pre-mutation bounds check. CSV stores native coords; if any node falls outside
        # the current minimap's native dimensions the file likely came from a different
        # MapleStory window size (or was hand-edited). Refuse the load so the user doesn't
        # end up with invisible off-canvas nodes silently populating state.
        if self.minimap_canvas_width is not None and self.minimap_canvas_height is not None:
            native_w = self.minimap_canvas_width // RENDER_SCALE
            native_h = self.minimap_canvas_height // RENDER_SCALE
            off_nodes = [
                n for n in nodes_list
                if not (0 <= n.pos[0] < native_w and 0 <= n.pos[1] < native_h)
            ]
            if off_nodes:
                # One bullet per offending node + its position, so each problem the user
                # needs to fix is enumerable.
                bullet_list = "\n".join(f"  • #{n.local_id} at {n.pos}" for n in off_nodes)
                messagebox.showerror(
                    "Could not load map",
                    f'Could not load "{Path(path).name}".\n\n'
                    f"Nodes are outside the current minimap bounds ({native_w}x{native_h}):\n"
                    f"{bullet_list}\n\n"
                    "Fix: ensure your current minimap dimensions match the minimap dimensions in use when this CSV was created.\n\n"
                    "Your current editor state has not been changed.",
                    parent=self.window,
                )
                return

        # The rope file beside the CSV (H94), read only now: a bad CSV, a size mismatch or nodes out of bounds were
        # refused above, before this. A bad rope file does not stop the load: the nodes open with no ropes (C11).
        rope_path = rope_file_for(Path(path))
        rope_file_existed = rope_path.exists()  # before the read: a missing file reads as Success with no ropes
        rope_result = read_ropes(rope_path)

        if self._rope_scan_frames is not None:  # its frames are of the live minimap and must not add ropes to this map
            self._rope_scan_frames = None  # the pending tick of this collection sees that and stops
            self._setStatus("")  # "Finding ropes: ..." no longer says what is happening
        self._setRopeNotice("")  # whatever it said was about the map this load replaces
        self.state.nodes = {n.local_id: n for n in nodes_list}
        self.state.rotation_order = list(rotation_order)
        self.state.selected_id = None
        self.state.selected_rope = None
        self.state.adding_rope = None  # an armed "Add rope" does not survive a load (ROPE148RR N-m1)
        self.state.add_rope_armed = False
        self.state.next_local_id = (max(self.state.nodes) + 1) if self.state.nodes else 1
        self.state.current_file = path
        self._loaded_map = LoadedMap(rope_file_failed=not is_successful(rope_result), minimap_size=metadata.get('minimap_size'))
        if is_successful(rope_result):
            rope_file = rope_result.unwrap()
            self.state.ropes = list(rope_file.ropes)
            self.state.rope_extra = dict(rope_file.extra)
            self.state.deleted_ropes = list(rope_file.deleted)
            self.state.rope_file_read = rope_file_existed  # assigned on every load: no stale flag from the last map
        else:
            self.state.ropes = []
            self.state.rope_extra = {}
            self.state.deleted_ropes = []
            self.state.rope_file_read = False
        self._known_ropes = list(self.state.ropes)  # the file's ropes are the ones seen; the old map's are not
        self.state.gaps, self.state.still_open = set(), set()
        if 'outline_gaps' in metadata:  # as positions: of two nodes at one place the first
            id_at = {n.pos: n.local_id for n in reversed(nodes_list)}
            answers = metadata['outline_gaps']
            self.state.gaps = {(id_at[a], id_at[b]) for a, b in answers.gaps}
            self.state.still_open = {(id_at[a], id_at[b]) for a, b in answers.still_open}
        kept = metadata.get('outline_kept', ())
        self.state.kept = {n.local_id: n.pos[0] for n in nodes_list if n.pos in kept}
        self.state.placed = {}
        self._outline.forget()
        self._snapshotSavedBaseline()
        self._refreshInspector()
        self._refreshRopeBoxes()
        self._refreshRotation()
        self._renderNodes()
        if not is_successful(rope_result):
            messagebox.showerror(
                "Rope file not loaded",
                f"{rope_result.failure()}\n\n{ROPE_FILE_NOT_LOADED_TEXT}",
                parent=self.window,
            )
        self._autoFindRopes()  # after the box, so the collection runs while the loaded map is in front

    def _okToClose(self):
        """Hooked to WM_DELETE_WINDOW via gui.py. Returns True if the window should be
        destroyed, False if the user cancelled (so gui.py knows whether to clear its ref).

        When dirty, prompts Save/Discard/Cancel. Cancel → False. Discard → True. Save runs
        the standard save flow; if state is still dirty after (Save As cancelled OR write
        failed), treat as a cancel and keep the window open.
        """
        self._commitRopeBoxes()  # a typed number box counts as an unsaved change
        if not self.state.dirty:
            return True
        name = Path(self.state.current_file).name if self.state.current_file else "untitled"
        resp = messagebox.askyesnocancel(
            "Unsaved changes",
            f"You have unsaved changes to {name}.\nSave before closing?",
            parent=self.window,
        )
        if resp is None:
            return False
        if resp is True:
            self._save()
            if self.state.dirty:
                return False
        return True

    def onCharacterClassChanged(self) -> None:
        """Called by MapleGUI after the character picker changes (gui.py). Re-
        evaluates editor state that depends on the selected character: the Show
        edges checkbox, which needs a character to build a preview graph, and the
        name beside it; with the edges or the orphan marks shown, they are drawn
        again for the new class. This is the hook the picker handler already invokes."""
        self._evaluateShowEdgesState()
        if self._show_edges_var.get() or self._show_orphans_var.get():
            self._renderNodes()
        self._outline.schedule()

    def _buildPreviewGraph(self):
        """
        Build a throwaway PathGraph that matches what the runtime would build after
        a save → load cycle of the current editor state.

        The outline is filled for the class first (`filledOutline`, OUTLINE spec 1). Insertion order into node_map is
        map_format.ordered_local_ids, the row order
        map_csv.write_editor_nodes writes: rotation-order blue_nodes first, then
        orange_nodes sorted by local_id. This matters because
        PathGraph._findClosest* methods break distance ties by keeping the first-inserted
        candidate (strict `>` comparison), so iteration order can flip edges in tie cases.

        Returns (path_graph, id_to_node) where id_to_node maps each EditorNode's
        local_id to the Node instance built for the preview. Bumps Node.node_id_counter
        every call — accepted tradeoff documented under Task 12 in the plan; UUIDs are
        runtime-only and not persisted.
        """
        return MapEditor._previewGraphOf(self, *filledOutline(self.state, self.controller.agent))

    def _previewGraphOf(self, outline: Outline, completion: Completion):
        """`_buildPreviewGraph` for a fill that is already worked out. After his nodes come the points Helix adds for the
        class (`Node.added`), as in `MapleAgent`; `id_to_node` holds only his."""
        id_to_node = {}
        node_map = {}
        for local_id, marks in zip(outline.ids, outline.nodes):
            editor_node = self.state.nodes[local_id]
            n = Node(
                nodetype=editor_node.nodetype,
                minimap_pos=editor_node.pos,
                can_fall=editor_node.can_fall,
                fall_dist_exceeds_vertical_tp=editor_node.fall_dist_exceeds_vertical_tp,
                is_left_platform_edge=marks.left_end,
                is_right_platform_edge=marks.right_end,
            )
            node_map[n.uuid] = n
            id_to_node[editor_node.local_id] = n
        for point in completion.added:
            n = Node(ORANGE_NODE, point.pos, point.can_fall, False, False, False, added=True)
            node_map[n.uuid] = n
        res = self.controller.agent.buildPathGraphFor(node_map)
        if not is_successful(res):
            # Reached when no character is selected (buildPathGraphFor returns
            # Failure — it needs the character's traversal caps). All three
            # callers guard on this None return: _validateForSave,
            # _renderOrphanHighlights, and _renderPreview.
            return None, id_to_node
        path_graph = res.unwrap()
        # Any buildGraph() Failure is tolerated here — the empty editor returns
        # Failure("Node_dict is empty."), and the node_map/graph-mismatch guard
        # can't trip (the graph is freshly built from this exact node_map).
        # Either way path_graph.graph stays a valid graph and callers tolerate
        # no edges, so we read it without checking the result.
        path_graph.buildGraph()
        return path_graph, id_to_node

    def _buildPreviewRoute(self, path_graph) -> Optional[RouteGraph]:
        """The walker's route graph on the preview PathGraph, built as the walk builds it (`RouteGraph.build(path_graph,
        params)` with `params_of` the character, src/route/session.py). The editor reads its teleport links (Hong's
        anymap182-1, H111): links the walker adds from a platform end that stops a teleport, which are not PathGraph edges.

        None when there is no PathGraph (no character selected), Helix cannot do a move of the class or the build fails;
        the callers then draw no link and count the PathGraph edges alone, and say nothing (ANYMAP194-D1). `RouteGraph.build` makes no Node, so the
        counter bump of `_buildPreviewGraph` stays the only one."""
        if path_graph is None:
            return None
        params = params_of(self.controller.agent.characterClass)
        if not is_successful(params):
            return None
        built = RouteGraph.build(path_graph, params.unwrap())
        return built.unwrap() if is_successful(built) else None

    @staticmethod
    def _previewTeleportLinks(route: Optional[RouteGraph]) -> List[Tuple[Node, Node]]:
        """The teleport links the walker offers: the (end node, near node) pairs of `route.teleport_links` that have an
        edge in `route.graph` (a link the gap cap, H112, leaves with no edge is not offered). Sorted by position, so the
        drawing order is the same every time. Empty when there is no route graph."""
        if route is None:
            return []
        offered = [(u, v) for u, v in route.teleport_links if route.graph.has_edge(u, v)]
        return sorted(offered, key=lambda pair: (pair[0].minimap_position, pair[1].minimap_position))

    @staticmethod
    def _droppedPreviewEdges(path_graph, route: Optional[RouteGraph]) -> set:
        """The PathGraph edges u -> v the walker drops, those the walker's graph has no u -> v for:
        - an up or down edge the class cannot make (DES-B10): up with no way up or too short a one, down with no
          teleport down that reaches and no drop from the upper node. Kanna drops none.
        - a side edge (ANYMAP194-D2) with u and v on different platforms, where the platform end u leaves from toward v
          stops a teleport (`route.split_ends`: a marked gap, or an end of one). That is a gap wider than the cap (H112),
          one whose teleport lands on a nearer platform (H103's nearest rule), or any gap of a class that crosses none.

        Empty when there is no route graph: the editor cannot tell what the walker drops, so it shows and counts the
        PathGraph edges as they are, silently, as ANYMAP194-D1 rules for the links (plan minor m-new1)."""
        if route is None:
            return set()
        dropped = set()
        for u, v in path_graph.graph.edges():
            if route.graph.has_edge(u, v):
                continue  # the walker has this one
            (ux, uy), (vx, vy) = u.minimap_position, v.minimap_position
            if abs(vx - ux) < abs(vy - uy):  # up or down, the test RouteGraph.build types by
                dropped.add((u, v))
                continue
            start = route.terrain.platform_index(u)
            if start != route.terrain.platform_index(v) and (start, 1 if vx > ux else -1) in route.split_ends:
                dropped.add((u, v))
        return dropped

    def _previewConnectedNodes(self, path_graph, route: Optional[RouteGraph]) -> set:
        """The preview Nodes that have a link the walker can use, for the orphan check (Highlight orphans and the Save
        warning): the nodes of the PathGraph edges the walker does not drop (Task 4b, ANYMAP194-D2; a pair with one
        direction offered still connects both nodes) plus those of the teleport links it offers (anymap182-1). With no
        route graph, the PathGraph edges alone (ANYMAP194-D1). `_buildPreviewGraph`'s `id_to_node` maps editor ids to
        these same Nodes."""
        dropped = self._droppedPreviewEdges(path_graph, route)
        connected = {n for edge in path_graph.graph.edges() if edge not in dropped for n in edge}
        for u, v in self._previewTeleportLinks(route):
            connected.update((u, v))
        return connected

    def _evaluateShowEdgesState(self) -> None:
        """Enable "Show edges" only when a character class is selected — the
        preview graph needs the character's traversal caps to build, so with no
        character `buildPathGraphFor` returns Failure and there is nothing to
        show. The disabled label carries the reason in-band (Tkinter has no
        native tooltip; a custom one is overkill for a single hint).

        Single-character-per-session: the class is chosen once and never
        cleared, so the only transition is the initial no-character state ->
        enabled on the first pick. There is no enabled->disabled path, hence no
        force-off-the-checkbox cleanup."""
        character = self.controller.agent.characterClass
        data = None if character is None else class_data_of(character)
        self._show_edges_class_label.config(text="" if data is None else f"for {data.name}")
        if character is None:
            self._show_edges_cb.config(
                state=tk.DISABLED,
                text="Show edges (pick a character first)",
            )
        else:
            self._show_edges_cb.config(
                state=tk.NORMAL,
                text="Show edges",
            )

    def _renderPreview(self):
        """Render preview overlays (edges + tolerance bands). Called whenever toggles or state change.

        Edges and bands are gated independently; bands need a selected node, edges don't.
        """
        if self.minimap_canvas is None:
            return
        self.minimap_canvas.delete(CANVAS_TAG_EDGE)
        self.minimap_canvas.delete(CANVAS_TAG_BAND)
        if self._show_edges_var.get():
            path_graph, id_to_node = self._buildPreviewGraph()
            # path_graph is None when no character is selected (Task 7 disables
            # the checkbox to keep the toggle from reaching here, but other
            # redraw triggers can still call _renderPreview — guard regardless).
            # Scoped skip rather than early return so band rendering below runs.
            if path_graph is not None and id_to_node:
                route = self._buildPreviewRoute(path_graph)  # None: no teleport link is drawn (ANYMAP194-D1)
                # Classify edges horizontal vs vertical by Δy vs Δx; minimap_position is native
                # coords, multiply by RENDER_SCALE for canvas pixels (same pattern as _renderNodes).
                # Dedupe by unordered pair so one line renders per pair; arrowheads encode which
                # directed edges actually exist (asymmetric vertical edges with platform-edge gating
                # would otherwise look bidirectional to the eye — see _isVerticalEdgeValid).
                # Arrowheads go only on the directions the walker offers (Task 4b, ANYMAP194-D2, Ruling ANYMAP195-PR-I1):
                # a direction it drops (_droppedPreviewEdges) gets none, and a pair it drops every way is drawn grey50,
                # dashed (2, 2), with no arrowhead, as not crossed. With no route graph nothing is dropped (m-new1).
                dropped = self._droppedPreviewEdges(path_graph, route)
                drawn = set()
                for u, v in path_graph.graph.edges():
                    key = frozenset((u, v))
                    if key in drawn:
                        continue
                    drawn.add(key)
                    has_uv = path_graph.graph.has_edge(u, v) and (u, v) not in dropped
                    has_vu = path_graph.graph.has_edge(v, u) and (v, u) not in dropped
                    if has_uv and has_vu:
                        arrow_spec = tk.BOTH
                    elif has_uv:
                        arrow_spec = tk.LAST
                    elif has_vu:
                        arrow_spec = tk.FIRST
                    else:
                        arrow_spec = None  # the walker drops every direction of this pair
                    ux, uy = u.minimap_position
                    vx, vy = v.minimap_position
                    is_vertical = abs(vy - uy) > abs(vx - ux)
                    color = "darkgreen" if is_vertical else "limegreen"
                    sx1, sy1 = ux * RENDER_SCALE, uy * RENDER_SCALE
                    sx2, sy2 = vx * RENDER_SCALE, vy * RENDER_SCALE
                    if arrow_spec is None:
                        self.minimap_canvas.create_line(
                            sx1, sy1, sx2, sy2,
                            fill="grey50", dash=(2, 2), width=1,  # Tk's default arrow is none
                            tags=CANVAS_TAG_EDGE,
                        )
                    else:
                        self.minimap_canvas.create_line(
                            sx1, sy1, sx2, sy2,
                            fill=color, width=1, arrow=arrow_spec,
                            tags=CANVAS_TAG_EDGE,
                        )
                # The walker's teleport links (Hong's anymap182-1, H111), which are not PathGraph edges: one line per
                # pair, from the end node to the landing platform's near node, arrowheads on the directions the walker
                # offers. Style ANYMAP194-D1 (colour per the ANYMAP195-PF ruling): dashed magenta, width 1. Also tagged
                # CANVAS_TAG_EDGE, so the delete above clears them.
                links = self._previewTeleportLinks(route)
                offered = set(links)
                drawn_links = set()
                for u, v in links:
                    key = frozenset((u, v))
                    if key in drawn_links:
                        continue
                    drawn_links.add(key)
                    ux, uy = u.minimap_position
                    vx, vy = v.minimap_position
                    self.minimap_canvas.create_line(
                        ux * RENDER_SCALE, uy * RENDER_SCALE, vx * RENDER_SCALE, vy * RENDER_SCALE,
                        fill="magenta", dash=(4, 2), width=1, arrow=tk.BOTH if (v, u) in offered else tk.LAST,
                        tags=(CANVAS_TAG_TELEPORT_LINK, CANVAS_TAG_EDGE),
                    )
        if self._show_bands_var.get() and self.state.selected_id is not None:
            sel = self.state.nodes.get(self.state.selected_id)
            if sel is not None:
                # Dashed-outline rectangles (no fill) visualize the ±y / ±x tolerance windows
                # PathGraph uses when picking neighbours for horizontal / vertical edges.
                # Tk has no native alpha blending, so dashed outline + no fill keeps the
                # minimap underneath readable.
                y_tol = self.controller.agent.edge_y_tolerance_level
                x_tol = self.controller.agent.edge_x_tolerance_level
                sx = sel.pos[0] * RENDER_SCALE
                sy = sel.pos[1] * RENDER_SCALE
                y_tol_px = y_tol * RENDER_SCALE
                x_tol_px = x_tol * RENDER_SCALE
                w = self.minimap_canvas_width
                h = self.minimap_canvas_height
                self.minimap_canvas.create_rectangle(
                    0, sy - y_tol_px, w, sy + y_tol_px,
                    outline="blue", dash=(2, 4), width=1,
                    tags=CANVAS_TAG_BAND,
                )
                self.minimap_canvas.create_rectangle(
                    sx - x_tol_px, 0, sx + x_tol_px, h,
                    outline="purple", dash=(2, 4), width=1,
                    tags=CANVAS_TAG_BAND,
                )

    def _renderOrphanHighlights(self):
        """Draw a red X within each orphan node's circle when the 'Highlight orphans' toggle is on.

        Orphan = no link the walker can use to or from this node: no PathGraph edge it keeps (a gap it drops does not
        count, though its grey line is drawn) and no teleport link it offers (_previewConnectedNodes). Helps the
        user visually identify isolated nodes (especially orange ones, which don't get
        local_id labels on the canvas) when the orphan warning lists ids.
        """
        if not self._show_orphans_var.get():
            return
        path_graph, id_to_node = self._buildPreviewGraph()
        if path_graph is None:
            # No character selected — no graph to compute orphans from. The
            # Highlight-orphans toggle is independent of Show-edges, so this is
            # the only guard protecting this path against the None return.
            return
        if not id_to_node:
            return
        connected_nodes = self._previewConnectedNodes(path_graph, self._buildPreviewRoute(path_graph))
        node_r = NODE_DRAW_RADIUS_PX * RENDER_SCALE
        for local_id, node in id_to_node.items():
            if node in connected_nodes:
                continue
            editor_node = self.state.nodes[local_id]
            sx, sy = editor_node.pos[0] * RENDER_SCALE, editor_node.pos[1] * RENDER_SCALE
            # Two diagonals spanning the dot diameter form an X inside the circle.
            self.minimap_canvas.create_line(
                sx - node_r, sy - node_r, sx + node_r, sy + node_r,
                fill="red", width=2, tags=CANVAS_TAG_ORPHAN,
            )
            self.minimap_canvas.create_line(
                sx - node_r, sy + node_r, sx + node_r, sy - node_r,
                fill="red", width=2, tags=CANVAS_TAG_ORPHAN,
            )

    def _renderRopes(self):
        """Draw each rope mark as a yellow line from (x, top_y) to (x, bottom_y), the selected one thicker.
        Called by _renderNodes before the dots, so the dots sit on top of the lines."""
        if self.minimap_canvas is None:
            return
        self.minimap_canvas.delete(CANVAS_TAG_ROPE)
        for index, rope in enumerate(self.state.ropes):
            width = ROPE_SELECTED_LINE_WIDTH if index == self.state.selected_rope else ROPE_LINE_WIDTH
            self.minimap_canvas.create_line(
                rope.x * RENDER_SCALE, rope.top_y * RENDER_SCALE,
                rope.x * RENDER_SCALE, rope.bottom_y * RENDER_SCALE,
                fill="yellow", width=width, tags=CANVAS_TAG_ROPE,
            )

    def _renderNodes(self):
        """Redraw all nodes + the selected-ring overlay. Calls _renderPreview first so
        node dots sit on top of edge/band overlays.

        Render order: preview (edges + bands) → rope lines → node dots (a red keep-out ring under each node near a
        rope end) → orphan X overlay → selected ring.
        node.pos is in native minimap coords; multiply by RENDER_SCALE for canvas pixels.
        """
        self._outline.schedule()  # every edit ends here
        if self.minimap_canvas is None:
            return
        self._renderPreview()
        self.minimap_canvas.delete(CANVAS_TAG_NODE)
        self.minimap_canvas.delete(CANVAS_TAG_SELECTED)
        self.minimap_canvas.delete(CANVAS_TAG_ORPHAN)
        self.minimap_canvas.delete(CANVAS_TAG_KEEPOUT)
        self._renderRopes()
        node_r = NODE_DRAW_RADIUS_PX * RENDER_SCALE
        keepout_r = node_r + KEEPOUT_RING_EXTRA_PX
        for node in self.state.nodes.values():
            x, y = node.pos
            sx, sy = x * RENDER_SCALE, y * RENDER_SCALE
            if near_rope_end(node.pos, self.state.ropes) is not None:
                self.minimap_canvas.create_oval(
                    sx - keepout_r, sy - keepout_r, sx + keepout_r, sy + keepout_r,
                    fill="", outline="red", width=2, tags=CANVAS_TAG_KEEPOUT,
                )
            fill = "lightblue" if node.nodetype == "blue_node" else "orange"
            outline = "blue" if node.nodetype == "blue_node" else "darkorange"
            self.minimap_canvas.create_oval(
                sx - node_r, sy - node_r,
                sx + node_r, sy + node_r,
                fill=fill, outline=outline, width=1,
                tags=CANVAS_TAG_NODE,
            )
            if node.nodetype == "blue_node":
                self.minimap_canvas.create_text(
                    sx + node_r + 2, sy,
                    text=f"#{node.local_id}",
                    anchor='w',
                    fill=NODE_LABEL_FG,
                    font=self._font_node_label,
                    tags=CANVAS_TAG_NODE,
                )
        self._renderOrphanHighlights()
        if self.state.selected_id is not None and self.state.selected_id in self.state.nodes:
            x, y = self.state.nodes[self.state.selected_id].pos
            sx, sy = x * RENDER_SCALE, y * RENDER_SCALE
            ring_r = SELECTED_RING_RADIUS_PX * RENDER_SCALE
            self.minimap_canvas.create_oval(
                sx - ring_r, sy - ring_r,
                sx + ring_r, sy + ring_r,
                fill="", outline="yellow", width=2,
                tags=CANVAS_TAG_SELECTED,
            )

    def _updateCanvas(self):
        """
        Pull the latest minimap frame and draw it. Schedules itself every 10ms
        via tk.after, matching MapleGUI._updateCanvas's cadence, also after a
        pass that raised. Stops when the editor window has been destroyed.
        """
        if not self.window.winfo_exists():
            return  # window destroyed — stop the loop
        try:
            if self.minimap_canvas is None:
                return  # the finally below still schedules the next pass
            # Read the reference under the lock and draw outside it: the lock is never held across a Tk call (G9-217).
            # The vision thread stores a new array for every frame (src/vision/vision.py:87), so this one is not mutated.
            frame, message = read_minimap(self.sharedInfo)
            if frame is not None and not message:
                pil_minimap = Image.fromarray(frame)
                if RENDER_SCALE != 1:
                    pil_minimap = pil_minimap.resize(
                        (self.minimap_canvas_width, self.minimap_canvas_height),
                        Image.NEAREST,  # game pixels stay sharp; no interpolation blur
                    )
                minimap_img = ImageTk.PhotoImage(pil_minimap)
                self.minimap_canvas.image = minimap_img  # prevent GC
                if self.minimap_canvas_bg_img_id is None:
                    self.minimap_canvas_bg_img_id = self.minimap_canvas.create_image(
                        0, 0, image=minimap_img, anchor=tk.NW
                    )
                else:
                    self.minimap_canvas.itemconfig(
                        self.minimap_canvas_bg_img_id, image=minimap_img
                    )
            if frame is not None and message:  # the capture lost the minimap or stopped: the message over the frozen picture (VIS162-FIX, H156)
                show_lost(self.minimap_canvas, self.minimap_canvas_width, self.minimap_canvas_height, message)
            else:
                clear_lost(self.minimap_canvas)
        finally:
            # Schedule the next frame, also after a body that raised: one bad frame does not end the loop (as gui.py's)
            self.window.after(10, self._updateCanvas)
