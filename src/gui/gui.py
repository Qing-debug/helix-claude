from pathlib import Path
import tkinter as tk
import tkinter.font as tkfont
import tkinter.filedialog as filedialog
import tkinter.messagebox as messagebox
from returns.pipeline import is_successful
from returns.result import Failure
from src.gui.messages import MessageLog
from src.gui.minimap_lost import CAPTURE_GAVE_UP_TEXT, REFUSAL_TEXTS, capture_gave_up_line, read_minimap
from src.controller.controller import BuildOutcome
from src.classes.table import CLASS_TABLE, class_data_of
from src.gui.map_editor import MapEditor
from src.gui.route_tab import RouteTab
from src.gui.setup_rows import SetupRows
from src.route.character import CharacterLocator

# What the buttons that need the minimap say until the first frame arrives.
MINIMAP_NOT_FOUND_MESSAGE = "Minimap not found yet: make the game's minimap visible on the captured monitor, then try again."

# The box the run control asks on a second press of the close button, 10 s into a cleanup that has not ended (spec 5.5,
# H79). The question is Hong's mockup (QB182).
CLOSE_ANYWAY_TITLE = "Helix"
CLOSE_ANYWAY_MESSAGE = "The run is still cleaning up. Close anyway?"

# The character icon the buttons look for on the minimap (the route walker's finder, decision H20).
_CHARACTER_ASSETS = Path(__file__).resolve().parent.parent.parent / "assets" / "chr"
CHARACTER_ICON_PATH = _CHARACTER_ASSETS / "chr.png"
CHARACTER_MASK_PATH = _CHARACTER_ASSETS / "chr_mask.png"
# Shown when the finder says no; the reason is its Failure text ("miss", "ambiguous", or "bad frame: ...").
CHARACTER_NOT_FOUND_MESSAGE = "Character not found on the minimap ({reason})."
CHARACTER_NOT_FOUND_REASONS = {
    "miss": "no place on the minimap looks like the character icon",
    "ambiguous": "two separate places look almost equally like the character icon",
}


class MapleGUI:
    """The window (DES-B7 2.1): one frame, `main_frame`. This class packs `rows` (character, map, limits) at its top; the
    run control (`RouteTab`) builds everything under them: Start and Stop, the status line, the picture, and Saved runs
    or the messages."""
    main_frame: tk.Frame  # built by _setupGUI
    rows: SetupRows

    def __init__(self, controller = None, sharedInfo = None, *, route_tab_factory = RouteTab):
        self.minimap_seen = False  # a first frame came: what "the minimap was found" means (DES-B7 3); `watchMinimap`
        self._capture_gave_up_said = False  # the messages have said once, outside a run, that the capture gave up (H156)
        self.gui = tk.Tk()
        self.message_log = MessageLog()  # what `tell` and `note` write (DES-B7 2.2)
        self._route_tab_factory = route_tab_factory  # called as factory(main_frame, self) at the end of _setupGUI;
        # None builds no run control (the tests of the window alone)
        self.route_tab = None  # the factory's product: None until _setupGUI has run, and with no factory
        self.node_count = 0
        self.controller = controller
        self.sharedInfo = sharedInfo
        self.map_editor = None  # MapEditor instance when open, None otherwise
        self._asking_for_map = False  # the map editor's "Save before closing?" box is open
        self._character_locator = None  # built on the first search for the character (_findCharacter)
        self.zoom_factor = 1.0
        self.min_zoom = 0.5
        self.max_zoom = 3.0
        self.zoom_step = 0.1
        self._base_font_sizes = {}

    def start(self, startup_notice = None):
        """Build the window and run it. `startup_notice`, when given, is the first message, on the status line too
        (`src/main.py` passes the not-elevated warning, H82)."""
        self._setupGUI()
        if startup_notice:
            self.tell(startup_notice, error=True)
        if self.route_tab is not None:
            self.route_tab.startPolling()  # the tab's 100 ms drain; nothing else starts it (contract C5)
        self.gui.mainloop()

    def _captureBaseFontSizes(self):
        # Record each named font's original size so zoom is relative to defaults, not previous zoom state.
        for name in ('TkDefaultFont', 'TkTextFont', 'TkFixedFont', 'TkMenuFont',
                     'TkHeadingFont', 'TkCaptionFont', 'TkSmallCaptionFont',
                     'TkIconFont', 'TkTooltipFont'):
            try:
                self._base_font_sizes[name] = tkfont.nametofont(name).cget('size')
            except tk.TclError:
                pass

    def _applyZoom(self):
        for name, base_size in self._base_font_sizes.items():
            # Negative sizes are pixels, positive are points — preserve sign.
            scaled = abs(base_size) * self.zoom_factor
            new_size = max(1, int(round(scaled)))
            if base_size < 0:
                new_size = -new_size
            tkfont.nametofont(name).configure(size=new_size)

    def _zoomIn(self, event=None):
        self.zoom_factor = min(self.max_zoom, self.zoom_factor + self.zoom_step)
        self._applyZoom()
        return 'break'

    def _zoomOut(self, event=None):
        self.zoom_factor = max(self.min_zoom, self.zoom_factor - self.zoom_step)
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
        # Ctrl + / - / 0 for keyboard zoom; Ctrl + mouse wheel for smooth zoom.
        # bind (not bind_all) on the Tk root scopes these to the main GUI's widget tree;
        # other Toplevels (e.g. MapEditor) have their own bindtag chain and aren't affected.
        self.gui.bind('<Control-plus>', self._zoomIn)
        self.gui.bind('<Control-equal>', self._zoomIn)
        self.gui.bind('<Control-KP_Add>', self._zoomIn)
        self.gui.bind('<Control-minus>', self._zoomOut)
        self.gui.bind('<Control-KP_Subtract>', self._zoomOut)
        self.gui.bind('<Control-0>', self._zoomReset)
        self.gui.bind('<Control-MouseWheel>', self._onCtrlMouseWheel)

    def tell(self, text, error=False):
        """A text the user caused or must know (DES-B7 2.2): into the messages, and on the status line while no run is
        live (during a run only the run control writes that line). Tk thread only."""
        self.note(text, error)
        if self.route_tab is not None:
            self.route_tab.showMessage(text, error)

    def note(self, text, error=False):
        """A detail: into the messages only. The list is filled while it shows, so a hidden list costs nothing in a run;
        History brings it up to date when it opens it. Tk thread only."""
        self.message_log.add(text, error)
        if self.route_tab is not None:
            self.route_tab.refreshMessages()

    def askCloseAnyway(self) -> bool:
        """The "Close anyway?" box (spec 5.5, H79): a Yes/No question on the main window, No the default
        button, so Enter keeps waiting. True for Yes. It lives here and not in `route_tab.py` because the tab's source
        holds no dialog name (spec 5.12 rule 2; its test scans it); this one box is the rule's single exception."""
        return messagebox.askyesno(CLOSE_ANYWAY_TITLE, CLOSE_ANYWAY_MESSAGE, default=messagebox.NO, parent=self.gui)

    def _onClose(self):
        """WM_DELETE_WINDOW: an open editor closes first, with its own question when it has unsaved changes; Cancel keeps
        Helix open. Then the run control decides when the window may go (it waits for a live run's cleanup; no editor is
        open during a run)."""
        editor = self.rows.profile_editor
        if editor is not None and editor.window.winfo_exists() and not editor.close():
            return
        if not self._closeMapEditor():
            return
        if self.route_tab is None:
            self.gui.destroy()
        else:
            self.route_tab.onAppClose(self.gui.destroy)

    def _setupGUI(self):
        self.gui.geometry("1120x1000")
        self.gui.protocol("WM_DELETE_WINDOW", self._onClose)

        self._captureBaseFontSizes()
        self._bindZoomShortcuts()

        self.main_frame = tk.Frame(self.gui)
        self.main_frame.pack(fill=tk.BOTH, expand=True)
        self.rows = SetupRows(self.main_frame, self)
        self.rows.frame.pack(side=tk.TOP, fill=tk.X, padx=8, pady=(6, 0))

        # The run control goes last, since its constructor reads the rows; the focus bindings that call it come after it,
        # and only with one (spec 9: each focus event of the window schedules one re-read of Tk's focus record).
        if self._route_tab_factory is not None:
            self.route_tab = self._route_tab_factory(self.main_frame, self)
        if (tab := self.route_tab) is not None:
            for sequence in ("<FocusIn>", "<FocusOut>"):
                self.gui.bind(sequence, lambda _event: self.gui.after_idle(tab.rereadFocus), add="+")

    def watchMinimap(self):
        """One look at the capture, from the run control's 100 ms drain: whether a first frame came, and whether the
        capture gave up. The picture itself is `LiveMinimap`'s or the run view's."""
        if self.sharedInfo is None:  # tests only
            return
        frame, message = read_minimap(self.sharedInfo)
        if frame is not None:
            self.minimap_seen = True
        self._sayCaptureGaveUp(message)

    def _minimapReady(self):
        """True once a first minimap frame came. Before that, say so and return False."""
        if self.minimap_seen:
            return True
        self.tell(MINIMAP_NOT_FOUND_MESSAGE, error=True)
        return False

    def _minimapLive(self):
        """`_minimapReady()` and a live picture: the buttons that read the character's position from the minimap start with
        `if not self._minimapLive(): return`. While the capture has lost the minimap, restarts or gave up (`read_minimap`
        gives a message) the shared frame is the last one before it, so they say so, in the window's own
        words (`REFUSAL_TEXTS`), and read nothing (LOST171, Hong's sweep165-1 = B; INT2R m2, m3). Start does not go
        through this: it asks `minimap_seen`, `is_lost` and `_findCharacter()` itself."""
        if not self._minimapReady():
            return False
        message = read_minimap(self.sharedInfo)[1]
        if message is not None:
            self.tell(REFUSAL_TEXTS[message], error=True)
            return False
        return True

    def _findCharacter(self):
        """The character's centre on the minimap as (x, y), or None after saying why not (the finder
        says "not found" or "not sure" instead of guessing, decision H20). Call after `_minimapReady()`."""
        if self._character_locator is None:
            built = CharacterLocator.from_files(CHARACTER_ICON_PATH, CHARACTER_MASK_PATH)
            if not is_successful(built):
                self.tell(f"Cannot look for the character: {built.failure()}", error=True)
                return None
            self._character_locator = built.unwrap()
        # Read the frame under the lock and match outside it: the vision thread stores a new
        # array for every frame (`LostTracker.publish`, src/vision/minimap_follow.py), so this array is not mutated while it is searched.
        shared = self.sharedInfo
        assert shared is not None  # _minimapReady() passed, so a frame came from it (the default None is for tests)
        with shared.minimap_frame_lock:
            frame = shared.minimap_frame
        found = self._character_locator.locate(frame)
        if is_successful(found):
            x, y = found.unwrap()
            height, width = frame.shape[:2]
            if not (0 <= x < width and 0 <= y < height):  # an icon the edge cuts: a node there would be off the picture
                found = Failure("miss")
        if not is_successful(found):
            reason = found.failure()
            self.tell(CHARACTER_NOT_FOUND_MESSAGE.format(reason=CHARACTER_NOT_FOUND_REASONS.get(reason, reason)),
                      error=True)
            return None
        return found.unwrap()

    def drawBlueNodeOnCharacter(self):
        self._drawNodeOnCharacter(blue=True)

    def drawOrangeNodeOnCharacter(self):
        self._drawNodeOnCharacter(blue=False)

    def _drawNodeOnCharacter(self, blue):
        """The two draw buttons (H20, H136): a numbered mark where the character stands, on the idle minimap."""
        if not self._minimapLive():
            return
        coords = self._findCharacter()
        if coords is None:
            return
        x, y = coords
        assert self.route_tab is not None  # it holds the buttons that get here
        self.node_count += 1
        self.tell(f"Identifier: {self.node_count}, Type of Node: {'Blue' if blue else 'Orange'} Node | "
                  f"Character Position: ({x},{y})")
        self.route_tab.live_minimap.mark((x, y), blue, str(self.node_count))

    def clearDrawnNodes(self):
        assert self.route_tab is not None  # it holds the button that gets here
        self.route_tab.live_minimap.clearMarks()

    def chooseMap(self):
        """Open a file dialog, then ask the controller to swap to the picked CSV."""
        path = filedialog.askopenfilename(
            parent=self.gui,
            title="Load Map CSV",
            initialdir="maps",
            filetypes=[("CSV files", "*.csv")],
        )
        if not path:
            return  # user cancelled
        result = self.controller.loadMap(path)
        if is_successful(result):
            outcome = result.unwrap()
            if outcome is BuildOutcome.BUILT:
                self.tell(f"Loaded map: {path}; graph built.")
            elif outcome is BuildOutcome.PENDING_CHARACTER:
                self.tell(
                    f"Map CSV loaded ({path}). No character selected yet — "
                    "choose one to build the graph."
                )
        else:
            # A message box, not only the messages: a bad map file must be obvious to the user (decision H16).
            self.tell(f"Failed to load map {path}: {result.failure()}", error=True)
            messagebox.showerror("Could not load map", result.failure(), parent=self.gui)

    def onCharacterPicked(self, event=None):
        """Handle character-picker selection. Sets the chosen class on the
        agent, which builds the graph if a map is already loaded (otherwise
        returns PENDING_CSV — waiting for a map). Branches on the BuildOutcome
        to message the user, and notifies the editor (if open) so it can
        re-evaluate the Show edges checkbox state."""
        selected_name = self.rows.character_var.get()
        # Idempotent guard: same-value re-selection (e.g. picking "Kanna"
        # while Kanna is already active) would otherwise trigger a
        # redundant rebuild.
        current = self.controller.agent.characterClass
        current_data = class_data_of(current) if current is not None else None
        current_name = current_data.name if current_data is not None else ""
        if current_name == selected_name:
            return
        char_class = next(data.character for data in CLASS_TABLE.values() if data.name == selected_name)
        result = self.controller.setCharacterClass(char_class())
        label = f"set to {selected_name}"
        if is_successful(result):
            outcome = result.unwrap()
            if outcome is BuildOutcome.BUILT:
                self.tell(f"Character class {label}; graph built.")
            elif outcome is BuildOutcome.PENDING_CSV:
                self.tell(f"Character class {label}. No map loaded yet — press Choose map.")
        else:
            self.tell(f"Character class {label}, but graph build failed: {result.failure()}", error=True)
        if self.map_editor is not None and self.map_editor.window.winfo_exists():
            self.map_editor.onCharacterClassChanged()

    def openMapEditor(self):
        """Open the map editor Toplevel. If one is already open, raise it to the front. Not before the first minimap
        frame: the editor's load checks and node drawing need the minimap size (see src/gui/CLAUDE.md)."""
        if not self._minimapReady():
            return
        if self.map_editor is not None and self.map_editor.window.winfo_exists():
            self.map_editor.window.lift()
            self.map_editor.window.focus_force()
            return
        self.map_editor = MapEditor(self.gui, self.controller, self.sharedInfo)
        self.map_editor.window.protocol("WM_DELETE_WINDOW", self._closeMapEditor)

    def _closeMapEditor(self) -> bool:
        """The map editor's X, and part of closing Helix. `MapEditor._okToClose` asks when something is unsaved; False =
        the window stays: Cancel, or that question is still open (its box does not hold the main window)."""
        if self.map_editor is None or not self.map_editor.window.winfo_exists():
            return True
        if self._asking_for_map:
            return False
        self._asking_for_map = True
        try:
            self.map_editor.window.deiconify()  # a minimised editor would hide its question
            closes = self.map_editor._okToClose()
        finally:
            self._asking_for_map = False
        if closes:
            self.map_editor.window.destroy()
            self.map_editor = None
        return closes

    def _sayCaptureGaveUp(self, message):
        """Outside a run, write once in the messages that the capture gave up (CAPRST241 C3, H156): the picture
        area shows the short text, this one says what to do and why. During a run its own lines say it (`RunSession`), so a
        give-up first seen then waits until the run is not live."""
        if message != CAPTURE_GAVE_UP_TEXT or self._capture_gave_up_said:
            return
        if self.route_tab is not None and self.route_tab.isRunLive():
            return
        self._capture_gave_up_said = True
        self.note(capture_gave_up_line(self.sharedInfo), error=True)
