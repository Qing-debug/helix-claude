"""The map-CSV format: the one place to change it.

Shared by the runtime parser (`csv_parser.CSVParser`) and the editor's reader and writer (`map_csv`). It holds what
both sides do identically: the header, the node types, the boolean cells, the `(x, y)` position cell, the check of a
whole file against them with the messages the user sees (`read_rows`, `problems_message`, `no_nodes_message`;
decisions H16 and H19), the loading of a file through that check (`load_rows`: exists, open, `read_rows`, problems, no
nodes) and the order the editor writes rows in (which the editor's edge preview must copy,
because edge ties go to the first-inserted node). What still differs between the readers (the editor's strict
`# minimap_size=` line, the runtime's message for a `None` path, how each opens the file: `load_rows` takes the mode)
stay in their own modules; tests/controller/test_map_csv_characterization.py and test_map_reader_line_endings.py pin
both.

Pure: it builds no `Node` or `EditorNode`, so importing or calling it never touches `Node.node_id_counter`.
"""

import ast
import csv
import re
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, TypeGuard

from returns.result import Failure, Result, Success

HEADER: tuple[str, ...] = (
    "nodetype",
    "pos_in_minimap",
    "can_fall",
    "fall_dist_exceeds_vertical_tp",
    "is_left_platform_edge",
    "is_right_platform_edge",
)
BOOL_FIELDS: tuple[str, ...] = HEADER[2:]

BLUE_NODE = "blue_node"      # a rotation stop, in file order
ORANGE_NODE = "orange_node"  # an intermediary
NODETYPES = frozenset({BLUE_NODE, ORANGE_NODE})

# How maps are drawn, so the same for every character class: two level nodes at most this far apart are one floor, and
# a character this far past a platform's last node is still on it.
WALK_LINK_PX = 19
# The path graph looks at least this far up and down for every class, because a drop needs no reach. Whether the class
# can make a link is decided where it is priced (`route_graph._edge_cost`, `down_options`).
VERTICAL_LINK_PX = 23

# The run folder's copy of every node the run's graph was built from, the points Helix added included (OUTLINE spec 1).
# Its first line says how many of the last rows are added.
MAP_USED = "map_used.csv"
ADDED_COMMENT = "# helix_added="

TRUE = "TRUE"
FALSE = "FALSE"
BOOL_CELLS = (TRUE, FALSE)


def bool_from_cell(cell: str) -> bool:
    """`TRUE` is True; any other cell is False (`read_rows` rejects other cells before this is called)."""
    return cell == TRUE


def bool_to_cell(value: bool) -> str:
    return TRUE if value else FALSE


def pos_from_cell(cell: str) -> Any:
    """The cell as a Python literal. Raises what `ast.literal_eval` raises (ValueError, SyntaxError, TypeError, ...)."""
    return ast.literal_eval(cell)


def is_pos(value: object) -> TypeGuard[tuple[int, int]]:
    """A valid position: a 2-tuple of ints (bools count, as `isinstance(True, int)`)."""
    return isinstance(value, tuple) and len(value) == 2 and all(isinstance(c, int) for c in value)


def pos_to_cell(pos: tuple[int, int]) -> str:
    return f"({pos[0]}, {pos[1]})"


class _RunNode(Protocol):
    """A runtime `Node`, as far as `write_used_map` reads it."""
    nodetype: str
    minimap_position: tuple[int, int]
    can_fall: bool
    fall_dist_exceeds_vertical_tp: bool
    is_left_platform_edge: bool
    is_right_platform_edge: bool
    added: bool


def write_used_map(path: Path, nodes: Iterable[_RunNode]) -> None:
    """Write `map_used.csv`: the rows in the order of `nodes`, added ones last. Raises `OSError`."""
    ordered = sorted(nodes, key=lambda node: node.added)  # stable: the order holds, and the last N rows are the added
    with open(path, "w", newline="") as file:
        file.write(f"{ADDED_COMMENT}{sum(node.added for node in ordered)}\r\n")
        writer = csv.writer(file)
        writer.writerow(HEADER)
        for node in ordered:
            flags = (node.can_fall, node.fall_dist_exceeds_vertical_tp, node.is_left_platform_edge,
                     node.is_right_platform_edge)
            writer.writerow((node.nodetype, pos_to_cell(node.minimap_position), *map(bool_to_cell, flags)))


def read_helix_added(lines: Iterable[str]) -> int | None:
    """N of the `# helix_added=N` first line of a `map_used.csv`; None: the first line is not that."""
    found = re.fullmatch(re.escape(ADDED_COMMENT) + r"(\d+)", next(iter(lines), "").strip())
    return None if found is None else int(found[1])


class _HasNodetype(Protocol):
    @property
    def nodetype(self) -> str: ...


def ordered_local_ids(nodes: Mapping[int, _HasNodetype], rotation_order: Iterable[int]) -> list[int]:
    """The order the editor writes rows in: the rotation (blue nodes) as given, then orange nodes by ascending id.

    The runtime parser inserts nodes in file order, so this is also the runtime's `node_map` insertion order after a
    save and load, which the editor's edge preview must match.
    """
    return list(rotation_order) + [local_id for local_id in sorted(nodes) if nodes[local_id].nodetype == ORANGE_NODE]


# --- checking a whole file (decision H16) ---------------------------------------------------------------------------

MAX_LISTED_PROBLEMS = 20  # problems_message lists at most this many, so a message box stays readable

_HEADER_LINE = ",".join(HEADER)
_POS_EXAMPLE = '"(12, 34)"'


@dataclass(frozen=True)
class MapRow:
    """One node row of a file that passed `read_rows`. `line` is its line number in the file (1-based, `#` lines
    counted)."""
    line: int
    nodetype: str
    pos: tuple[int, int]
    can_fall: bool
    fall_dist_exceeds_vertical_tp: bool
    is_left_platform_edge: bool
    is_right_platform_edge: bool


_GAPS_KEY = "outline_gaps="
_GAP_ENTRY = re.compile(r"\((\d+),\s*(\d+)\)\s*-\s*\((\d+),\s*(\d+)\)\s*(\??)")


@dataclass(frozen=True)
class OutlineGaps:
    """The `# outline_gaps=` line of a map (OUTLINE spec 4): the pairs the person answered "gap" and the pairs still open
    (entries with `?`), each pair left point first. `gaps` None: the line cannot be read, or it names a point the map
    does not have; `problem` then says which line and how to fix it."""
    gaps: frozenset[tuple[tuple[int, int], tuple[int, int]]] | None
    still_open: frozenset[tuple[tuple[int, int], tuple[int, int]]]
    problem: str | None = None


def read_outline_gaps(lines: Iterable[str], positions: Collection[tuple[int, int]]) -> OutlineGaps:
    """`positions`: the places of the map's nodes. No line reads as no answer."""
    gaps: set[tuple[tuple[int, int], tuple[int, int]]] = set()
    still_open: set[tuple[tuple[int, int], tuple[int, int]]] = set()
    end = ("Fix it, or delete the line; then Helix asks about these places again (not between a left-end and a "
           "right-end mark: it takes that as floor).")
    for number, raw in enumerate(lines, start=1):
        text = raw.strip()
        if not is_comment(text) or not text[1:].strip().startswith(_GAPS_KEY):
            continue
        for entry in text[1:].strip()[len(_GAPS_KEY):].split(";"):
            found = _GAP_ENTRY.fullmatch(entry.strip())
            if found is None:
                return OutlineGaps(None, frozenset(), f"line {number}: the \"# {_GAPS_KEY}\" line is '{text}'; it must "
                                   f"be pairs of points like \"# {_GAPS_KEY}(60, 16)-(86, 12)\". {end}")
            x1, y1, x2, y2 = (int(cell) for cell in found.groups()[:4])
            left, right = sorted(((x1, y1), (x2, y2)))
            for point in (left, right):
                if point not in positions:
                    return OutlineGaps(None, frozenset(), f"line {number}: the \"# {_GAPS_KEY}\" line names {point}, "
                                       f"but this map has no point there. {end}")
            (still_open if found.group(5) else gaps).add((left, right))
    return OutlineGaps(frozenset(gaps), frozenset(still_open))


def outline_gaps_line(
    gaps: Iterable[tuple[tuple[int, int], tuple[int, int]]], still_open: Iterable[tuple[tuple[int, int], tuple[int, int]]],
) -> str | None:
    """The line `read_outline_gaps` reads, without its line end; None when there is no entry. The caller writes it by hand
    like `# minimap_size=`: csv.writer would quote it."""
    entries = sorted([(pair, "") for pair in gaps] + [(pair, "?") for pair in still_open])
    if not entries:
        return None
    return f"# {_GAPS_KEY}" + ";".join(f"{left}-{right}{mark}" for (left, right), mark in entries)


_KEPT_KEY = "outline_kept="
_KEPT_ENTRY = re.compile(r"\((\d+),\s*(\d+)\)")


def read_outline_kept(lines: Iterable[str], positions: Collection[tuple[int, int]]) -> tuple[frozenset[tuple[int, int]], str | None]:
    """The `# outline_kept=` line of a map (OUTLINE spec 4): the places of the points whose height the person chose
    himself, so the editor never moves them and a run says nothing about them. The second value says which line cannot be read, or names a point the
    map does not have, and how to fix it. `positions`: the places of the map's nodes. No line reads as none."""
    kept: set[tuple[int, int]] = set()
    end = "Fix it, or delete the line; then Helix may move these points onto the floor line again."
    for number, raw in enumerate(lines, start=1):
        text = raw.strip()
        if not is_comment(text) or not text[1:].strip().startswith(_KEPT_KEY):
            continue
        for entry in text[1:].strip()[len(_KEPT_KEY):].split(";"):
            found = _KEPT_ENTRY.fullmatch(entry.strip())
            if found is None:
                return frozenset(), (f"line {number}: the \"# {_KEPT_KEY}\" line is '{text}'; it must be points like "
                                     f"\"# {_KEPT_KEY}(62, 1);(70, 0)\". {end}")
            point = (int(found.group(1)), int(found.group(2)))
            if point not in positions:
                return frozenset(), (f"line {number}: the \"# {_KEPT_KEY}\" line names {point}, but this map has no point "
                                     f"there. {end}")
            kept.add(point)
    return frozenset(kept), None


def outline_kept_line(kept: Iterable[tuple[int, int]]) -> str | None:
    """The line `read_outline_kept` reads, without its line end; None when there is no entry. Written by hand like
    `outline_gaps_line`'s."""
    places = sorted(set(kept))
    return f"# {_KEPT_KEY}" + ";".join(map(str, places)) if places else None


def is_comment(line: str) -> bool:
    """A `#` line: a comment or metadata such as `# minimap_size=W,H`. Readers skip it."""
    return line.lstrip().startswith("#")


def read_rows(lines: Iterable[str]) -> tuple[list[MapRow], list[str]]:
    """Check a map file's lines (text mode, line endings optional) against the format and decode its node rows.

    Returns `(rows, problems)`. `problems` is empty when the file is valid; otherwise each entry starts with the line
    number ("line 4: ...") or describes the file, says what is wrong and how to fix it, and `rows` must not be used.
    `#` lines and blank lines are skipped. The first other line must be the header; if it is wrong only that is
    reported, as the rows cannot be read against an unknown column order. Otherwise every row is checked and every
    problem is reported, several per row if a row has several bad cells.
    """
    rows: list[MapRow] = []
    problems: list[str] = []
    header_seen = False
    for number, raw in enumerate(lines, start=1):
        line = raw.rstrip("\r\n")
        if is_comment(line) or not line.strip():
            continue
        cells: list[str] | None = None
        csv_error = ""
        try:
            cells = next(csv.reader([line]))
        except csv.Error as e:
            csv_error = str(e)
        if not header_seen:
            if cells != list(HEADER):
                return [], [
                    f"line {number}: the header row is not the expected one. Replace the line with the expected one.\n"
                    f"    expected: {_HEADER_LINE}\n"
                    f"    found:    {line}"
                ]
            header_seen = True
        elif cells is None:
            problems.append(f"line {number}: cannot be read as CSV ({csv_error}). Check the quotes and commas.")
        else:
            row = _read_row(number, cells, problems)
            if row is not None:
                rows.append(row)
    if not header_seen:
        return [], [
            "The file has no header row (it is empty or has only # lines). Its first line that is not a # line must "
            f"be:\n    {_HEADER_LINE}"
        ]
    return rows, problems


def _read_row(number: int, cells: list[str], problems: list[str]) -> MapRow | None:
    """Decode one row, or append its problems and return None."""
    if not any(cell.strip() for cell in cells):
        problems.append(f"line {number}: the row is empty (only commas). Delete the line.")
        return None
    if len(cells) != len(HEADER):
        if len(cells) > len(HEADER) and not any(cell.strip() for cell in cells[len(HEADER):]):
            problems.append(f"line {number}: {len(cells)} cells, expected {len(HEADER)}. Remove the extra comma(s) at "
                            "the end of the line.")
        else:
            problems.append(f"line {number}: {len(cells)} cells, expected {len(HEADER)} ({', '.join(HEADER)}). Look "
                            "for a missing or extra comma, or a quote that is not closed; pos_in_minimap needs its "
                            f"quotes, like {_POS_EXAMPLE}.")
        return None
    nodetype, pos_cell, *bool_cells = cells
    found: list[str] = []
    if nodetype not in NODETYPES:
        found.append(f"line {number}: nodetype is {nodetype!r}; it must be {BLUE_NODE} or {ORANGE_NODE}.")
    try:
        pos = pos_from_cell(pos_cell)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        pos = None
    if not is_pos(pos):
        found.append(f"line {number}: pos_in_minimap is {pos_cell!r}; it must be two whole numbers in quotes, like "
                     f"{_POS_EXAMPLE}.")
    for field, cell in zip(BOOL_FIELDS, bool_cells):
        if cell not in BOOL_CELLS:
            found.append(f"line {number}: {field} is {cell!r}; it must be {TRUE} or {FALSE} (capitals, no spaces).")
    if found or not is_pos(pos):
        problems.extend(found)
        return None
    can_fall, fall_dist, left_edge, right_edge = (bool_from_cell(cell) for cell in bool_cells)
    return MapRow(number, nodetype, pos, can_fall, fall_dist, left_edge, right_edge)


def problems_message(path: object, problems: list[str]) -> str:
    """The message the user sees for a file `read_rows` refused: the file, what to do, then the problems (at most
    MAX_LISTED_PROBLEMS of them)."""
    count = "the problem" if len(problems) == 1 else f"the {len(problems)} problems"
    shown = problems[:MAX_LISTED_PROBLEMS]
    if len(problems) > len(shown):
        shown = shown + [f"... and {len(problems) - len(shown)} more."]
    return (f"The map file {path} is not in the expected format, so it was not loaded. Fix {count} below in a text "
            "editor, then load it again.\n\n" + "\n".join(shown))


def not_found_message(path: object) -> str:
    return f"The map file {path} does not exist, so it was not loaded. Pick another file."


def no_nodes_message(path: object) -> str:
    """The message for a file `read_rows` accepted that has no node rows (decision H19). Readers return it when
    `read_rows` gives no problems and no rows; it is not a problem line, because it gives its own fix."""
    return (f"The map file {path} has no nodes, so it was not loaded. Place nodes in the map editor and save the map, "
            "then load it again.")


def unreadable_message(path: object, error: Exception) -> str:
    return f"The map file {path} could not be read, so it was not loaded: {error}"


def load_rows(
    path: str | Path,
    pre_check: Callable[[list[str]], str | None] | None,
    open_line_mode: str | None,
) -> Result[list[MapRow], str]:
    """Open a map file and check it with `read_rows`: its node rows, or the message the user sees (decisions H16, H19).

    A `Failure` holds `not_found_message`, `unreadable_message` (it cannot be opened or decoded), `problems_message`
    (`read_rows` found problems) or `no_nodes_message` (a header but no node rows). The messages print `path` as given,
    so the editor's `str` stays a `str` and the runtime's `Path` a `Path`.

    `open_line_mode` is `open`'s `newline` argument, which each reader keeps as it was: the runtime parser passes `None`
    (line ends become "\\n"), the editor `""` (line ends kept; `read_rows` strips them).

    `pre_check(lines)`, if given, runs on every line before `read_rows` and returns one problem line or None. A problem
    is reported alone, in `problems_message`'s wording (the editor's `# minimap_size=` check). With a `pre_check` the
    whole file is read first; without one `read_rows` takes the lines as it asks for them, so a bad header ends the
    read there, as the runtime parser always did.
    """
    if not Path(path).exists():
        return Failure(not_found_message(path))
    try:
        with open(Path(path), "r", newline=open_line_mode) as file:
            if pre_check is None:
                rows, problems = read_rows(file)
            else:
                lines = file.readlines()
                problem = pre_check(lines)
                if problem is not None:
                    return Failure(problems_message(path, [problem]))
                rows, problems = read_rows(lines)
    except (OSError, UnicodeDecodeError) as error:
        return Failure(unreadable_message(path, error))
    if problems:
        return Failure(problems_message(path, problems))
    if not rows:
        return Failure(no_nodes_message(path))  # a header (and #/blank lines) but no node rows (H19)
    return Success(rows)
