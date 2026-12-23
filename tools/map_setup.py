"""Sets a new farming map up from pictures and a hand-written draft (DES-B8 §2.4 to §2.6). No subcommand sends a key
or opens a window.

    python tools/map_setup.py look --pictures <folder or file> [--trace <recording>] --out <draft folder>
                              check <draft>
                              build <draft> --class <key> [--level N]
                              prove <draft> [--seeds 8] [--laps 125] [--jobs 12]
                              install <draft> [--replace]
                              farm --map <csv> --class <key>
                              restamp --map <csv> --class <key>

`<draft>` is a `draft.json` or its folder; the files made from it lie beside it. Exit 0 done, 1 a check failed, 2 usage.
`install` copies only what `prove` passed, and only a proof of at least `MIN_SEEDS` seeds of `MIN_LAPS` laps counts.
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import astuple, dataclass, replace
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:  # run as a script, sys.path[0] is tools/; imports are rooted at `src.`
    sys.path.insert(0, str(REPO))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from returns.pipeline import is_successful  # noqa: E402
from returns.result import Failure, Result, Success  # noqa: E402

from src.classes.kit import rows_for  # noqa: E402
from src.classes.moves import moves_for  # noqa: E402
from src.classes.table import CLASS_TABLE  # noqa: E402
from src.controller.controller import BuildOutcome, MapleAgent  # noqa: E402
from src.controller.map_csv import EditorNode, read_editor_nodes, write_editor_nodes  # noqa: E402
from src.controller.map_format import WALK_LINK_PX  # noqa: E402
from src.controller.node import Node  # noqa: E402
from src.controller.path_graph import PathGraph  # noqa: E402
from src.controller.rope_file import (ON_ROPE_DX, RopeFile, RopeMark, near_rope_end, read_ropes,  # noqa: E402
                                      rope_file_for, write_ropes)
from src.controller.rope_finder import find_ropes  # noqa: E402
from src.farm.map_draft import (BLUE_NODE, DraftNode, MapDraft, Surface, coverage_gaps, load_draft,  # noqa: E402
                                nodes_for, open_gaps, spawn_points_for)
from src.farm.needs_look import STATE_DIR  # noqa: E402
from src.farm.plan import (FARM_SUFFIX, FarmPlan, csv_sha256, default_plan, farm_notes, farm_path_for,  # noqa: E402
                           load_farm_file, read_farm_file, restamp, save_farm_file, validate_farm)
from src.farm.plan_score import score_plan  # noqa: E402
from src.input.protocol import Key  # noqa: E402
from src.profile.active_kit import NOT_BUILT, ActiveKit, kit_for  # noqa: E402
from src.profile.profile import SkillSetting, new_profile  # noqa: E402
from src.route.character import CharacterLocator  # noqa: E402
from src.route.params import MovementParams, params_for, vertical_reach_px  # noqa: E402
from src.route.position import DOT_TO_FOOT_PX  # noqa: E402
from src.route.ropes import RopeZones  # noqa: E402
from src.route.route_graph import RouteGraph  # noqa: E402
from src.route.sim.run import run_sim  # noqa: E402
from src.screen.record import load_pictures  # noqa: E402

MAPS_DIR = STATE_DIR.parent.parent / "maps"   # of the main checkout, whatever worktree runs this
SPACING_PX = WALK_LINK_PX - 1   # PathGraph links two nodes of a floor only up to WALK_LINK_PX apart
REACH_PX = 19          # minimap px an attack reaches to either side [first value, not measured]
BRIGHT_GREY = 115      # a platform's rows are at least this grey in the median picture; the background is 75 to 90
STAY_PICTURES, STAY_STEP_PX = 6, 3   # standing or walking: so many pictures on one row, so few px between two
SHIFT_SEEDS, SHIFT_LAPS = (0, 1, 2), 20   # every surface and node is tried 1 px off with these
MIN_SEEDS, MIN_LAPS = 8, 125              # a smaller long run is no proof that `install` takes
LOCK_S, TARGETS, HITS_TO_KILL = 0.7, 6.0, 2.0   # guesses for the score, which only ranks plans for one map
PASS_FILE = "prove_pass.json"
_UP_TO_PICTURES = 200  # in the median


# --- look: what the pictures show -----------------------------------------------------------------------------------

def stays_of(feet: Iterable[tuple[int, int] | None]) -> list[tuple[int, int, int, int]]:
    """(y, smallest x, largest x, pictures) of every time she stood or walked on one row; None = she was not found."""
    stays: list[tuple[int, int, int, int]] = []
    run: list[tuple[int, int]] = []
    for foot in [*feet, None]:
        if foot is not None and run and foot[1] == run[-1][1] and abs(foot[0] - run[-1][0]) <= STAY_STEP_PX:
            run.append(foot)
            continue
        if len(run) >= STAY_PICTURES:
            stays.append((run[0][1], min(x for x, _ in run), max(x for x, _ in run), len(run)))
        run = [] if foot is None else [foot]
    return stays


def _minimaps(source: Path) -> Iterator[np.ndarray]:
    """The minimap pictures (BGR) of one PNG, a folder of minimap PNGs or a screen recording, in the order of time."""
    # a run folder holds its recording in pictures/ and, beside it, one minimap.png of its own
    recorded = (source / "pictures").is_dir() or any(source.glob("*.hxp"))
    files = [source] if source.is_file() else [] if recorded else sorted(source.glob("*.png"))
    for file in files:
        picture = cv2.imread(str(file), cv2.IMREAD_COLOR)
        if picture is not None:
            yield picture
    if recorded:
        for frame in load_pictures(source):
            if frame.minimap_box is not None:
                x1, y1, x2, y2 = frame.minimap_box
                yield frame.bgr[y1:y2, x1:x2].copy()   # a view would keep the whole picture, 3 MB, in memory


def _median(pictures: Iterable[np.ndarray]) -> tuple[np.ndarray | None, int, int]:
    """(the median, pictures of its size, pictures of another size, which are left out). It is taken of pictures spread
    evenly over all, every one of the size of the first."""
    kept: list[np.ndarray] = []
    step, seen, other = 1, 0, 0
    for picture in pictures:
        if kept and picture.shape != kept[0].shape:
            other += 1
            continue
        if seen % step == 0:
            kept.append(picture)
            if len(kept) > _UP_TO_PICTURES:
                kept, step = kept[::2], step * 2
        seen += 1
    return (np.median(np.stack(kept), axis=0).astype(np.uint8) if kept else None), seen, other


def _enlarged(picture: np.ndarray) -> np.ndarray:
    """8 times as large, a line at every px edge, a brighter one with its number at every 10th px."""
    big = cv2.resize(picture, None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST)
    for size, axis in ((picture.shape[1], 1), (picture.shape[0], 0)):
        for at in range(size):
            line = big[:, at * 8] if axis == 1 else big[at * 8, :]
            line[:] = (200, 200, 200) if at % 10 == 0 else line // 2
            if at % 10 == 0:
                place = (at * 8 + 1, 9) if axis == 1 else (1, at * 8 + 9)
                cv2.putText(big, str(at), place, cv2.FONT_HERSHEY_PLAIN, 0.7, (0, 255, 255))
    return big


def look(pictures: Path, trace: Path | None, out: Path) -> int:
    for source in (pictures, trace):
        if source is not None and not source.exists():
            print(f"{source} does not exist")
            return 1
    median, used, other = _median(_minimaps(pictures))
    if median is None:
        print(f"{pictures}: no picture could be read")
        return 1
    out.mkdir(parents=True, exist_ok=True)
    ropes = find_ropes(cv2.cvtColor(median, cv2.COLOR_BGR2RGB))
    cv2.imwrite(str(out / "minimap.png"), median)
    cv2.imwrite(str(out / "minimap_8x.png"), _enlarged(median))
    found = [[rope.x, rope.top_y, rope.bottom_y] for rope in ropes]
    _write(out / "ropes_found.json", json.dumps(found))
    print(f"wrote minimap.png ({median.shape[1]}x{median.shape[0]}), minimap_8x.png and ropes_found.json into {out}")
    print(f"made from {used} pictures" + (f"; {other} of another size left out: is it one map only?" if other else ""))
    print(f"ropes found: {found or 'none, which does not mean there are none: look at the picture'}")
    if trace is None:
        return 0
    built = CharacterLocator.from_files(REPO / "assets" / "chr" / "chr.png", REPO / "assets" / "chr" / "chr_mask.png")
    if not is_successful(built):
        print(built.failure())
        return 1
    locator = built.unwrap()

    others = 0

    def foot(picture: np.ndarray) -> tuple[int, int] | None:
        nonlocal others
        if picture.shape != median.shape:   # another map, or the minimap at another size: its rows are not this map's
            others += 1
            return None
        dot = locator.locate(cv2.cvtColor(picture, cv2.COLOR_BGR2RGB))
        return (dot.unwrap()[0], dot.unwrap()[1] + DOT_TO_FOOT_PX) if is_successful(dot) else None

    stays = stays_of(foot(picture) for picture in _minimaps(trace))
    _write(out / "trace.json", json.dumps({"stays": stays}))
    print(f"wrote trace.json: {len(stays)} stays; per row (x from, x to, pictures):")
    if others:
        print(f"  {others} pictures of the trace have another size than minimap.png and were left out")
    for row in sorted({stay[0] for stay in stays}):
        here = [stay for stay in stays if stay[0] == row]
        print(f"  y {row}: {min(s[1] for s in here)} to {max(s[2] for s in here)}, {sum(s[3] for s in here)}")
    return 0


# --- check: the draft against the trace and the picture -------------------------------------------------------------

def _row(surface: Surface, x: int) -> int | None:
    """The node row of the surface at x; None off it."""
    xs, ys = [p[0] for p in surface.points], [p[1] for p in surface.points]
    return round(float(np.interp(x, xs, ys))) if xs[0] <= x <= xs[-1] else None


def _blocked_by(draft: MapDraft) -> tuple[tuple[RopeMark, ...], Callable[[int, int], bool]]:
    """The draft's ropes, and whether a node at (x, y) would be too near one of them."""
    ropes = tuple(RopeMark(*rope) for rope in draft.ropes)
    return ropes, lambda x, y: near_rope_end((x, y), ropes) is not None


def trace_rows(draft: MapDraft, stays: Sequence[Sequence[int]]) -> tuple[list[str], list[str]]:
    """(rows the trace contradicts, stays seen only once): at least two stays on one other row, 1 to 3 px from the
    surface and within 3 px of each other. A stay on a rope, or on a row the draft has there, says nothing."""
    near: dict[tuple[str, int], list[tuple[int, int, int]]] = {}   # surface, the other row -> x from, x to, its row
    for y, first, last, _ in stays:
        on_rope = any(top < y < bottom and x + ON_ROPE_DX - 1 <= first and last <= x + ON_ROPE_DX + 1
                      for x, top, bottom in draft.ropes)
        if on_rope or any(_row(s, x) == y for s in draft.surfaces for x in range(first - 1, last + 2)):
            continue
        for surface in draft.surfaces:
            rows = [row for x in range(first, last + 1) if (row := _row(surface, x)) is not None and abs(row - y) <= 3]
            if rows:
                near.setdefault((surface.name, y), []).append((first, last, rows[0]))
    wrong: list[str] = []
    once: list[str] = []
    for (name, other), ranges in near.items():
        places: list[list[tuple[int, int, int]]] = []   # the stays within 3 px of each other
        for stay in sorted(ranges):
            if places and stay[0] - max(last for _, last, _ in places[-1]) <= 3:
                places[-1].append(stay)
            else:
                places.append([stay])
        for stays_there in places:
            line = (f'surface "{name}" at y {stays_there[0][2]}: she stood on y {other} at x {stays_there[0][0]} to '
                    f"{max(last for _, last, _ in stays_there)}")
            if len(stays_there) > 1:
                wrong.append(f"{line} ({len(stays_there)} stays)")
            else:
                once.append(f"{line}, seen once")
    return wrong, once


def lost_stays(draft: MapDraft, stays: Sequence[Sequence[int]]) -> list[str]:
    """The stays with no surface of the draft within 3 px above or below and no rope: a surface may be missing there."""
    return [f"she stood on y {y} at x {first} to {last}, where the draft has no surface" for y, first, last, _ in stays
            if not any(top < y < bottom and x + ON_ROPE_DX - 1 <= first and last <= x + ON_ROPE_DX + 1
                       for x, top, bottom in draft.ropes)
            and not any((row := _row(s, x)) is not None and abs(row - y) <= 3
                        for s in draft.surfaces for x in range(first - 1, last + 2))]


def picture_rows(draft: MapDraft, picture: np.ndarray) -> tuple[list[str], list[str]]:
    """(surfaces the picture contradicts, surfaces it does not show at their row). A ground row is the node row + 3, the
    first bright row of its band. Contradicted: more than 1 px elsewhere at half of the surface's x or more. Not shown:
    a bright row within 1 px at fewer than a third of its x, so the row may be read wrongly or the picture be useless."""
    grey = cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY)
    height, width = grey.shape
    wrong: list[str] = []
    unseen: list[str] = []
    for surface in draft.surfaces:
        offsets: list[int] = []
        xs = range(surface.points[0][0], min(surface.points[-1][0], width - 1) + 1)
        for x in xs:
            row = _row(surface, x)
            assert row is not None
            ground = row + DOT_TO_FOOT_PX
            starts = [r - ground for r in range(max(ground - 4, 1), min(ground + 5, height))
                      if grey[r, x] >= BRIGHT_GREY > grey[r - 1, x]]
            if starts:
                offsets.append(min(starts, key=abs))
        off, count = Counter(offsets).most_common(1)[0] if offsets else (0, 0)
        shown = sum(abs(offset) <= 1 for offset in offsets)
        if abs(off) > 1 and count >= max(3, len(xs) / 2):
            wrong.append(f'surface "{surface.name}": the picture shows its node row {abs(off)} px '
                         f"{'lower' if off > 0 else 'higher'} than drawn, at {count} of {len(xs)} x")
        elif shown < len(xs) / 3:
            unseen.append(f'surface "{surface.name}": the picture shows its row at only {shown} of {len(xs)} x: look at '
                          "it again in check.png")
    return wrong, unseen


def _overlay(draft: MapDraft, nodes: Sequence[DraftNode], picture: np.ndarray) -> np.ndarray:
    big = _enlarged(picture)

    def at(x: int, y: int) -> tuple[int, int]:
        return x * 8 + 4, y * 8 + 4

    for surface in draft.surfaces:
        for (x0, y0), (x1, y1) in zip(surface.points, surface.points[1:]):
            cv2.line(big, at(x0, y0 + DOT_TO_FOOT_PX), at(x1, y1 + DOT_TO_FOOT_PX), (0, 255, 0), 1)
        cv2.putText(big, surface.name, at(*surface.points[0]), cv2.FONT_HERSHEY_PLAIN, 0.7, (0, 255, 0))
    for x, top, bottom in draft.ropes:
        cv2.line(big, at(x, top), at(x, bottom), (255, 0, 255), 2)
    for portal in draft.portals:
        cv2.circle(big, at(*portal), 10, (255, 255, 0), 2)
    for node in nodes:
        x, y = at(*node.pos)
        colour = (255, 0, 0) if node.nodetype == BLUE_NODE else (0, 165, 255)
        cv2.rectangle(big, (x - 3, y - 3), (x + 3, y + 3), colour, -1)
    return big


def _gaps(draft: MapDraft, nodes: Sequence[DraftNode]) -> tuple[list[str], list[str]]:
    """(surfaces without a node, those of them that lie wholly in a rope's keep-out, where none may be)."""
    _, blocked = _blocked_by(draft)
    open_ones: list[str] = []
    ropes_only: list[str] = []
    for name in coverage_gaps(draft, nodes):
        surface = next(s for s in draft.surfaces if s.name == name)
        xs = range(surface.points[0][0], surface.points[-1][0] + 1)
        if all((row := _row(surface, x)) is not None and blocked(x, row) for x in xs):
            ropes_only.append(f'surface "{name}" has no node: all of it is in a rope\'s keep-out')
        else:
            open_ones.append(f'surface "{name}" has no node: she is off the map when she lands there')
    return open_ones, ropes_only


def check(draft_file: Path) -> int:
    loaded = load_draft(draft_file)
    if not is_successful(loaded):
        print(loaded.failure())
        return 1
    draft = loaded.unwrap()
    made = nodes_for(draft, SPACING_PX, _blocked_by(draft)[1])
    if not is_successful(made):
        print(made.failure())
        return 1
    nodes = made.unwrap()
    folder = draft_file.parent
    wrong, notes = _gaps(draft, nodes)
    picture = cv2.imread(str(folder / "minimap.png"), cv2.IMREAD_COLOR)
    if picture is None:
        print(f"no minimap.png in {folder} (`look` makes it): the picture is not compared")
        picture = np.zeros((draft.minimap_size[1], draft.minimap_size[0], 3), np.uint8)
    elif (picture.shape[1], picture.shape[0]) != draft.minimap_size:
        wrong.append(f"minimap.png is {picture.shape[1]}x{picture.shape[0]}, the draft says "
                     f"{draft.minimap_size[0]}x{draft.minimap_size[1]}: the picture is not compared")
    else:
        contradicted, unseen = picture_rows(draft, picture)
        wrong += contradicted
        notes += unseen
    trace = folder / "trace.json"
    if trace.is_file():
        stays = json.loads(trace.read_text(encoding="utf-8"))["stays"]
        contradicted, once = trace_rows(draft, stays)
        wrong += contradicted
        notes += once + lost_stays(draft, stays)
    else:
        print("no trace.json: the rows are not compared with a recording")
    cv2.imwrite(str(folder / "check.png"), _overlay(draft, nodes, picture))
    print(f"wrote {folder / 'check.png'}: {len(nodes)} nodes")
    for line in [*wrong, *(f"note: {note}" for note in notes)]:   # a note fails nothing, but wants a look
        print(line)
    return 1 if wrong else 0


# --- build, farm, restamp: the files of a map ------------------------------------------------------------------------

def _write(path: Path, content: str | bytes) -> None:
    """Whole or not at all."""
    part = path.with_name(path.name + ".part")
    part.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
    os.replace(part, path)


def _keep_copy(path: Path) -> None:
    """A copy of a file about to be replaced, so that nothing written by hand is lost. No copy is overwritten."""
    number = 1
    while (copy := path.with_name(f"{path.name}.old{number}")).exists():
        number += 1
    _write(copy, path.read_bytes())
    print(f"kept the old {path.name} as {copy.name}")


def _ground(draft: MapDraft) -> dict[str, object]:
    """The simulator's ground file."""
    return {"minimap_size": list(draft.minimap_size),
            "platforms": [{"name": s.name, "droppable": s.droppable, "points": [list(p) for p in s.points]}
                          for s in draft.surfaces]}


def _load_map(csv: Path, class_key: str, level: int | None) -> Result[tuple[PathGraph, MovementParams], str]:
    """The map as a run of this class loads it."""
    data = CLASS_TABLE[class_key]
    moves = moves_for(data, level, {})
    if not is_successful(moves):
        return Failure(moves.failure())
    params = params_for(moves.unwrap())
    if not is_successful(params):
        return Failure(f"{data.name}: {params.failure()}")
    agent = MapleAgent(characterClass=data.character(), vertical_reach_px=vertical_reach_px(params.unwrap()))
    with contextlib.redirect_stdout(io.StringIO()):
        loaded = agent.loadMap(csv)
    if not is_successful(loaded) or loaded.unwrap() is not BuildOutcome.BUILT or agent.pathGraph is None:
        return Failure(f"{csv} cannot be loaded: {loaded.failure() if not is_successful(loaded) else 'no graph'}")
    return Success((agent.pathGraph, params.unwrap()))


def build(draft_file: Path, class_key: str, level: int | None) -> int:
    """CSV, rope file, ground file and farm file beside the draft. A farm file with the same stops keeps its facings,
    attacks and scale."""
    if draft_file.parent.resolve() == MAPS_DIR.resolve():
        print(f"{draft_file} lies among the maps, where `build` would write over a map: give the draft its own folder")
        return 1
    loaded = load_draft(draft_file)
    if not is_successful(loaded):
        print(loaded.failure())
        return 1
    draft = loaded.unwrap()
    ropes, blocked = _blocked_by(draft)
    made = nodes_for(draft, SPACING_PX, blocked)
    if not is_successful(made):
        print(made.failure())
        return 1
    nodes = made.unwrap()
    folder = draft_file.parent
    csv = folder / f"{draft.stem}.csv"
    editor = {i: EditorNode(i, n.nodetype, n.pos, n.can_fall, False, n.is_left_platform_edge, n.is_right_platform_edge)
              for i, n in enumerate(nodes)}
    rotation = [i for i, n in enumerate(nodes) if n.nodetype == BLUE_NODE]
    written = write_editor_nodes(str(csv), editor, rotation, draft.minimap_size)
    if is_successful(written):
        written = write_ropes(rope_file_for(csv), RopeFile(ropes, draft.minimap_size, {}))
    if not is_successful(written):
        print(written.failure())
        return 1
    _write(folder / f"{draft.stem}.ground.json", json.dumps(_ground(draft), indent=1))

    mapped = _load_map(csv, class_key, level)
    if not is_successful(mapped):
        print(mapped.failure())
        return 1
    spawns = spawn_points_for(draft, REACH_PX)
    sha = csv_sha256(csv)
    plan = default_plan(csv.name, sha, draft.minimap_size, class_key, draft.stops, spawns, draft.portals)
    farm = farm_path_for(csv, class_key)
    if farm.exists():
        old = read_farm_file(farm, class_key).bind(
            lambda was: restamp(was, mapped.unwrap()[0].node_map, sha))
        if is_successful(old):
            stops = tuple(replace(s, spawn_points=n) for s, n in zip(old.unwrap().stops, spawns, strict=True))
            plan = replace(old.unwrap(), stops=stops, portals=plan.portals, minimap_size=plan.minimap_size)
        else:
            print(f"{old.failure()}\nso a new default farm file is made")
            _keep_copy(farm)
    saved = save_farm_file(plan, farm)
    if not is_successful(saved):
        print(saved.failure())
        return 1
    print(f"wrote {csv.name} ({len(nodes)} nodes, {len(rotation)} stops), {rope_file_for(csv).name} "
          f"({len(ropes)} ropes), {draft.stem}.ground.json and {farm.name} into {folder}")
    return 0


def _map_file(csv: Path) -> Result[tuple[list[tuple[int, int]], tuple[int, int]], str]:
    """(the stops of a map CSV in order, its minimap size)."""
    read = read_editor_nodes(str(csv))
    if not is_successful(read):
        return Failure(read.failure())
    nodes, rotation, metadata = read.unwrap()
    if "minimap_size" not in metadata:
        return Failure(f"{csv} has no '# minimap_size=' line: open it in the map editor and save it")
    by_id = {node.local_id: node for node in nodes}
    width, height = metadata["minimap_size"]
    return Success(([by_id[i].pos for i in rotation], (width, height)))


def farm(csv: Path, class_key: str) -> int:
    """A default farm file for a map made in the editor."""
    read = _map_file(csv)
    if not is_successful(read):
        print(read.failure())
        return 1
    stops, size = read.unwrap()
    path = farm_path_for(csv, class_key)
    if path.exists():
        _keep_copy(path)
    saved = save_farm_file(default_plan(csv.name, csv_sha256(csv), size, class_key, stops), path)
    if not is_successful(saved):
        print(saved.failure())
        return 1
    print(f"wrote {path}: {len(stops)} stops, two attacks each")
    return 0


def _moved(was: FarmPlan, now: FarmPlan, nodes: Iterable[Node]) -> list[str]:
    """What `restamp` changed, and what it cannot follow."""
    lines = [f"stop {old.index + 1} moved from {old.pos} to {new.pos} with the floor"
             for old, new in zip(was.stops, now.stops, strict=True) if old.pos != new.pos]
    if now.safe_spot != was.safe_spot:
        lines.append(f"the safe spot moved from {was.safe_spot} to {now.safe_spot} with the floor")
    elif now.safe_spot is not None and all(node.added or node.minimap_position != now.safe_spot for node in nodes):
        lines.append(f"the safe spot {now.safe_spot} is no node of the map any more: no run starts until it is set anew")
    if now.portals:
        lines.append(f"the portals stay at {', '.join(map(str, now.portals))}: check that each lies on the row of its "
                     "floor (about 4 px below the middle of its green rings), else Helix may press Up next to it")
    return lines


def restamp_file(csv: Path, class_key: str) -> int:
    path = farm_path_for(csv, class_key)
    plan = read_farm_file(path, class_key)
    read = _map_file(csv)
    mapped = _load_map(csv, class_key, None)
    for step in (plan, read, mapped):
        if not is_successful(step):
            print(step.failure())
            return 1
    size = read.unwrap()[1]
    was = plan.unwrap().minimap_size
    if size != was:
        print(f"{path} is for a {was[0]}x{was[1]} minimap, {csv.name} was saved for {size[0]}x{size[1]}: its points "
              f"may be anywhere now. Make the farm file again with `farm`. Nothing was written.")
        return 1
    stamped = restamp(plan.unwrap(), mapped.unwrap()[0].node_map, csv_sha256(csv))
    saved = stamped.bind(lambda new: save_farm_file(new, path))
    if not is_successful(saved):
        print(saved.failure())
        return 1
    print(f"wrote {path}: the farm points are kept")
    for line in _moved(plan.unwrap(), stamped.unwrap(), mapped.unwrap()[0].node_map.values()):
        print(line)
    return 0


# --- prove: the simulator on the draft's own ground (§2.6 A) ---------------------------------------------------------

@dataclass(frozen=True)
class Walk:
    """One simulator run."""
    csv: Path
    ground: Path
    class_key: str
    level: int | None
    laps: int
    seed: int


@dataclass(frozen=True)
class Leg:
    lap: int
    dst: tuple[int, int]
    seconds: float
    outcome: str
    moves: int


@dataclass(frozen=True)
class Walked:
    laps_done: int
    off_map: int
    timeouts: int
    legs: tuple[Leg, ...]
    error: str = ""   # the run could not be made
    stalls: int = 0


class _Legs:
    """The walk's legs, as the walker reports them."""

    def __init__(self) -> None:
        self.legs: list[Leg] = []
        self._began = (0, 0, (0, 0))
        self._moves = 0

    def leg(self, t_ns: int, lap: int, leg: int, src: tuple[int, int] | None, dst: tuple[int, int]) -> None:
        self._began, self._moves = (t_ns, lap, dst), 0

    def sent(self, t_ns: int, input_name: str, reaction_ms: float | None, waited_ms: float | None,
             keys: tuple[tuple[int, int], ...]) -> None:
        self._moves += 1

    def leg_end(self, t_ns: int, outcome: str, misses: int, off_graph: int, stalls: int) -> None:
        began, lap, dst = self._began
        self.legs.append(Leg(lap, dst, (t_ns - began) / 1e9, outcome, self._moves))

    def read_failed(self, t_ns: int, why: str) -> None: ...

    def no_plan(self, t_ns: int, pos: tuple[int, int], why: str) -> None: ...

    def reached(self, t_ns: int, pos: tuple[int, int]) -> None: ...

    def stall(self, t_ns: int, best_cost_s: float) -> None: ...

    def planned(self, t_ns: int, pos: tuple[int, int], kind: str, direction: str | None, walk_ms: float | None,
                cost_to_go_s: float, toward: tuple[int, int] | None) -> None: ...

    def settled(self, t_ns: int, pos: tuple[int, int] | None, stopped: bool) -> None: ...


def _walk(walk: Walk) -> Walked:
    data = CLASS_TABLE[walk.class_key]
    params = moves_for(data, walk.level, {}).bind(params_for).unwrap()   # `_load_map` has seen that both succeed
    heard = _Legs()
    quiet = io.StringIO()   # the walker's console lines, of hundreds of runs
    with contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
        ran = run_sim(walk.csv, walk.ground, walk.laps, walk.seed, params=params, character=data.character(),
                      observer=heard)
    if not is_successful(ran):
        return Walked(0, 0, 0, (), ran.failure())
    report = ran.unwrap()
    return Walked(report.laps_completed, report.off_map, report.timeouts, tuple(heard.legs),
                  stalls=report.stalls)


def _walks(walks: Sequence[Walk], jobs: int) -> list[Walked]:
    if jobs <= 1 or len(walks) <= 1:
        return [_walk(walk) for walk in walks]
    with ProcessPoolExecutor(max_workers=min(jobs, len(walks))) as pool:
        return list(pool.map(_walk, walks))


def _stop_number(draft: MapDraft, pos: tuple[int, int]) -> int:
    """From 1; the nearest stop, because a node shift may move the stop itself."""
    return 1 + min(range(len(draft.stops)), key=lambda i: abs(draft.stops[i][0] - pos[0])
                   + abs(draft.stops[i][1] - pos[1]))


def _ended(walked: Walked, laps: int) -> bool:
    return bool(walked.error) or walked.laps_done < laps or walked.off_map > 0


def _end_stop(draft: MapDraft, walked: Walked) -> int:
    """The stop that the leg on which the run ended walked to; 0 when there was no leg."""
    if not walked.legs:
        return 0
    off = next((leg for leg in walked.legs if leg.outcome == "off_map"), walked.legs[-1])
    return _stop_number(draft, off.dst)


def long_run_problems(draft: MapDraft, walks: Sequence[Walk], results: Sequence[Walked]) -> list[str]:
    """Each seed: every lap finished, nobody off the map, at most one timed-out leg."""
    problems: list[str] = []
    for walk, walked in zip(walks, results, strict=True):
        if walked.error:
            problems.append(f"seed {walk.seed}: the run could not be made: {walked.error}")
        elif _ended(walked, walk.laps):
            problems.append(f"seed {walk.seed}: the run ended after {walked.laps_done} of {walk.laps} laps on the leg "
                            f"to stop {_end_stop(draft, walked)} ({walked.off_map} off_map)")
        elif walked.timeouts > 1:
            problems.append(f"seed {walk.seed}: {walked.timeouts} legs timed out, at most one is allowed")
    return problems


def surface_runs(draft: MapDraft, base: Walk, temp: Path, jobs: int, names: Sequence[str] | None = None,
                 shifts: Sequence[int] = (-1, 1), seeds: Sequence[int] = SHIFT_SEEDS) -> list[tuple[bool, str]]:
    """(does it fail the draft, line) for every surface that ends a run when its ground is 1 px off: fatal when only a
    picture showed the surface."""
    cases: list[tuple[Surface, int]] = []
    walks: list[Walk] = []
    for number, surface in enumerate(draft.surfaces):
        if names is not None and surface.name not in names:
            continue
        for shift in shifts:
            moved = replace(surface, points=tuple((x, y + shift) for x, y in surface.points))
            surfaces = (*draft.surfaces[:number], moved, *draft.surfaces[number + 1:])
            ground = temp / f"ground_{number}_{shift}.json"
            _write(ground, json.dumps(_ground(replace(draft, surfaces=surfaces))))
            cases += [(surface, shift)] * len(seeds)
            walks += [replace(base, ground=ground, laps=SHIFT_LAPS, seed=seed) for seed in seeds]
    lines: dict[str, tuple[bool, str]] = {}
    for (surface, shift), walked in zip(cases, _walks(walks, jobs), strict=True):
        if surface.name in lines or not _ended(walked, SHIFT_LAPS):
            continue
        if walked.error:
            lines[surface.name] = (True, f"With the surface {surface.name} 1 px {'higher' if shift < 0 else 'lower'} "
                                         f"the run could not be made: {walked.error}")
            continue
        stop = _end_stop(draft, walked)
        ys = sorted({y for _, y in surface.points})
        row = f"y {ys[0]}" if len(ys) == 1 else f"y {ys[0]} to {ys[-1]}"
        lines[surface.name] = (surface.seen == "picture", (
            f"The leg from stop {(stop - 2) % len(draft.stops) + 1} to stop {stop} only works if the surface "
            f"{surface.name} is exactly at {row} (seed tried 1 px {'higher' if shift < 0 else 'lower'}; seen: "
            f"{surface.seen})."))
    return list(lines.values())


def node_runs(draft: MapDraft, base: Walk, temp: Path, jobs: int, at: Sequence[tuple[int, int]] | None = None,
              shifts: Sequence[tuple[int, int]] = ((0, -1), (0, 1), (-1, 0), (1, 0)),
              seeds: Sequence[int] = SHIFT_SEEDS) -> list[str]:
    """A line for every node that ends a run when it is marked 1 px off, the ground unchanged."""
    nodes, rotation, _ = read_editor_nodes(str(base.csv)).unwrap()
    by_id = {node.local_id: node for node in nodes}
    cases: list[str] = []
    walks: list[Walk] = []
    for node in nodes:
        if at is not None and node.pos not in at:
            continue
        for dx, dy in shifts:
            folder = temp / f"node_{node.local_id}_{dx}_{dy}"
            moved = {**by_id, node.local_id: replace(node, pos=(node.pos[0] + dx, node.pos[1] + dy))}
            written = write_editor_nodes(str(folder / base.csv.name), moved, rotation, draft.minimap_size)
            _write(rope_file_for(folder / base.csv.name), rope_file_for(base.csv).read_bytes())
            way = {(0, -1): "up", (0, 1): "down", (-1, 0): "left", (1, 0): "right"}[(dx, dy)]
            case = f"With the node {node.pos} moved 1 px {way}"
            if not is_successful(written):
                return [f"{case} the map cannot be written: {written.failure()}"]
            cases += [case] * len(seeds)
            walks += [replace(base, csv=folder / base.csv.name, laps=SHIFT_LAPS, seed=seed) for seed in seeds]
    lines: dict[str, str] = {}
    for case, walked in zip(cases, _walks(walks, jobs), strict=True):
        if case not in lines and _ended(walked, SHIFT_LAPS):
            lines[case] = (f"{case} the run could not be made: {walked.error}" if walked.error else
                           f"{case} the run ends on the leg to stop {_end_stop(draft, walked)}.")
    return list(lines.values())


def _kit(class_key: str, level: int | None) -> Result[ActiveKit, str]:
    """Without a level nothing is cast, so `validate_farm` skips its attack and `place` checks. With one, every skill of
    the class at that level counts as having a key, save those the engine cannot use yet."""
    if level is None:
        return Success(ActiveKit(0, (), ()))
    made = new_profile(class_key, "map setup", level)
    if not is_successful(made):
        return Failure(made.failure())
    profile = made.unwrap()
    taken = {*astuple(profile.move_keys), profile.interact_key, Key.LEFT, Key.RIGHT, Key.UP, Key.DOWN}
    skills = rows_for(CLASS_TABLE[class_key].kit, level)
    keys = dict(zip((skill.id for skill in skills), (key for key in Key if key not in taken)))
    settings = {skill.id: SkillSetting(on=not any(test(skill) for _, test in NOT_BUILT)) for skill in skills}
    return kit_for(CLASS_TABLE[class_key].kit, replace(profile, keys=keys, skills=settings))


def _prove_farm(draft: MapDraft, nodes: Sequence[DraftNode], csv: Path, farm_file: Path, class_key: str,
                level: int | None, seeds: int, laps: int, jobs: int, temp: Path) -> list[str]:
    """Every reason why this map and farm file fail, after printing the report."""
    mapped = _load_map(csv, class_key, level)
    if not is_successful(mapped):
        return [mapped.failure()]
    path_graph, params = mapped.unwrap()
    built = RouteGraph.build(path_graph, params)
    ropes = read_ropes(rope_file_for(csv))
    plan = load_farm_file(farm_file, path_graph.node_map, class_key)
    kit = _kit(class_key, level)
    for step in (built, ropes, plan, kit):
        if not is_successful(step):
            return [step.failure()]
    graph, loaded = built.unwrap(), plan.unwrap()
    if (set(loaded.portals) != set(draft.portals) or loaded.minimap_size != draft.minimap_size
            or tuple(stop.spawn_points for stop in loaded.stops) != spawn_points_for(draft, REACH_PX)):
        return [f"{farm_file.name} has other portals, spawn points or another minimap size than the draft: "
                "run `build` again"]
    found = validate_farm(loaded, graph, RopeZones.build(ropes.unwrap().ropes, params), kit.unwrap())
    if found:
        return [f"{problem.where}: {problem.text}" for problem in found]
    for note in farm_notes(loaded, graph, kit.unwrap()):
        print(f"note: {note}")

    problems, explained = _gaps(draft, nodes)
    for line in problems + explained:
        print(line)
    for name, a, b in open_gaps(draft, nodes, SPACING_PX):
        print(f'surface "{name}": no node between x {a} and {b}; the walk decides whether that is enough')

    ground = temp / "ground.json"
    _write(ground, json.dumps(_ground(draft)))
    base = Walk(csv, ground, class_key, level, laps, 0)
    walks = [replace(base, seed=seed) for seed in range(seeds)]
    results = _walks(walks, jobs)
    failed = long_run_problems(draft, walks, results)
    print(f"long run, {seeds} seeds of {laps} laps: {'FAIL' if failed else 'PASS'}")
    for line in failed:
        print(f"  {line}")
    print(f"  {sum(walked.timeouts for walked in results)} timed-out legs, {sum(walked.stalls for walked in results)} "
          "stalls")
    problems += failed

    legs = [leg for walked in results for leg in walked.legs if leg.lap > 0]
    moves_to: list[float] = []
    for number in range(1, len(draft.stops) + 1):
        here = [leg for leg in legs if _stop_number(draft, leg.dst) == number]
        moves_to.append(sum(leg.moves for leg in here) / len(here) if here else 1.0)
        if here:
            print(f"  leg to stop {number}: mean {sum(leg.seconds for leg in here) / len(here):.1f} s, longest "
                  f"{max(leg.seconds for leg in here):.1f} s")

    for fatal, line in surface_runs(draft, base, temp, jobs):
        print(f"{'FAIL' if fatal else 'note'}: {line}")
        if fatal:
            problems.append(line)
    shifted = node_runs(draft, base, temp, jobs)
    for line in shifted:
        print(f"FAIL: {line}")
    problems += shifted

    laps_done = sum(walked.laps_done for walked in results)
    if laps_done:
        score = score_plan(loaded, draft, sum(leg.seconds for leg in legs) / laps_done, LOCK_S, TARGETS, HITS_TO_KILL,
                           moves_to=moves_to)
        print(f"score {score.score:.2f} (guessed: {LOCK_S} s an attack, {TARGETS:.0f} targets, {HITS_TO_KILL:.0f} "
              f"attacks a kill): lap {score.lap_s:.1f} s, coverage {score.coverage:.2f}, "
              f"{score.kills_per_hour:.0f} of {score.ceiling:.0f} kills an hour")
    return problems


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def prove(draft_file: Path, level: int | None = None, seeds: int = MIN_SEEDS, laps: int = MIN_LAPS,
          jobs: int = 12) -> int:
    """Every farm file beside the draft; `prove_pass.json` records the bytes that passed, the draft's too."""
    draft_sha = _sha(draft_file)   # before it is read, so that a change during the walks is seen by `install`
    loaded = load_draft(draft_file)
    if not is_successful(loaded):
        print(loaded.failure())
        return 1
    draft = loaded.unwrap()
    folder = draft_file.parent
    record = folder / PASS_FILE
    _write(record, json.dumps({"passed": False}))   # an earlier pass does not outlive this attempt
    csv = folder / f"{draft.stem}.csv"
    ropes_file = rope_file_for(csv)
    farms = sorted(folder.glob(f"{draft.stem}.*{FARM_SUFFIX}"))
    missing = [path.name for path in (csv, *([ropes_file] if draft.ropes else [])) if not path.is_file()]
    if missing or not farms:
        print(f"{', '.join(missing) or 'the farm file'} is missing in {folder}: run `build` first")
        return 1
    ropes, blocked = _blocked_by(draft)
    made = nodes_for(draft, SPACING_PX, blocked)
    if not is_successful(made):
        print(made.failure())
        return 1
    nodes = made.unwrap()
    read = read_editor_nodes(str(csv))
    marks = read_ropes(ropes_file)
    if not is_successful(read) or not is_successful(marks):
        print((read if not is_successful(read) else marks).failure())
        return 1
    # in their order: the stops' is the route, and the others' decides ties between links
    in_csv = [(n.nodetype, n.pos, n.can_fall, n.is_left_platform_edge, n.is_right_platform_edge)
              for n in read.unwrap()[0]]
    in_draft = [(n.nodetype, n.pos, n.can_fall, n.is_left_platform_edge, n.is_right_platform_edge) for n in nodes]
    if (in_csv != in_draft or read.unwrap()[2].get("minimap_size") != draft.minimap_size
            or set(marks.unwrap().ropes) != set(ropes)):
        print(f"{csv.name} or its rope file is not what the draft gives now: run `build` again")
        return 1

    problems: list[str] = []
    files = [csv, *([ropes_file] if ropes_file.is_file() else []), *farms]
    hashes = {path.name: _sha(path) for path in files}   # before the walks: a file changed meanwhile is not proven
    for farm_file in farms:
        class_key = farm_file.name[len(draft.stem) + 1:-len(FARM_SUFFIX)]
        if class_key not in CLASS_TABLE:
            problems.append(f"{farm_file.name}: there is no class {class_key}")
            continue
        print(f"--- {farm_file.name}")
        with tempfile.TemporaryDirectory(prefix="map_setup_") as temp:
            problems += _prove_farm(draft, nodes, csv, farm_file, class_key, level, seeds, laps, jobs, Path(temp))
    if problems:
        print(f"FAIL ({len(problems)}):")
        for problem in problems:
            print(f"  {problem}")
        return 1
    if seeds < MIN_SEEDS or laps < MIN_LAPS:
        print(f"PASS, but not recorded: `install` wants at least {MIN_SEEDS} seeds of {MIN_LAPS} laps")
        return 0
    _write(record, json.dumps({"passed": True, "draft": draft_sha, "files": hashes}, indent=1))
    print("PASS")
    return 0


def install(draft_file: Path, replace_old: bool) -> int:
    """CSV, rope file and farm files into `maps/`, when `prove` passed for exactly these bytes and this draft."""
    folder = draft_file.parent
    try:
        record = json.loads((folder / PASS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = {}
    if not record.get("passed"):
        print(f"no passed proof in {folder}: run `prove` first")
        return 1
    files: dict[str, str] = record["files"]
    changed = [name for name, sha in files.items() if _sha(folder / name) != sha]
    if record.get("draft") != _sha(draft_file):   # the files would be a map that the draft no longer describes
        changed.append(draft_file.name)
    if changed:
        print(f"changed since `prove` passed: {', '.join(changed)}. Run `prove` again.")
        return 1
    others = [name for name, sha in files.items() if (MAPS_DIR / name).exists() and _sha(MAPS_DIR / name) != sha]
    if others and not replace_old:
        print(f"{MAPS_DIR} already has another {', '.join(others)}: nothing was copied. --replace overwrites.")
        return 1
    MAPS_DIR.mkdir(parents=True, exist_ok=True)
    for name in others:
        _keep_copy(MAPS_DIR / name)
    for name in files:
        _write(MAPS_DIR / name, (folder / name).read_bytes())
    print(f"copied {', '.join(files)} into {MAPS_DIR}")
    return 0


def _count(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def _draft_file(text: str) -> Path:
    path = Path(text)
    return path / "draft.json" if path.is_dir() else path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python tools/map_setup.py",
                                     description="Set a farming map up from pictures and a draft. Sends no key.")
    commands = parser.add_subparsers(dest="command", required=True)
    looking = commands.add_parser("look", help="median minimap, ropes and, with --trace, the rows stood on")
    looking.add_argument("--pictures", type=Path, required=True)
    looking.add_argument("--trace", type=Path)
    looking.add_argument("--out", type=Path, required=True)
    check_, build_, prove_, install_ = (commands.add_parser(name) for name in ("check", "build", "prove", "install"))
    for command in (check_, build_, prove_, install_):
        command.add_argument("draft", type=_draft_file)
    build_.add_argument("--level", type=_count, help="check the attacks against the skills of this level")
    prove_.add_argument("--seeds", type=_count, default=MIN_SEEDS)
    prove_.add_argument("--laps", type=_count, default=MIN_LAPS)
    prove_.add_argument("--jobs", type=_count, default=12)
    install_.add_argument("--replace", action="store_true")
    farm_, restamp_ = commands.add_parser("farm"), commands.add_parser("restamp")
    for command in (farm_, restamp_):
        command.add_argument("--map", type=Path, required=True)
    for command in (build_, farm_, restamp_):
        command.add_argument("--class", dest="class_key", required=True, choices=sorted(CLASS_TABLE))
    args = parser.parse_args(argv)

    if args.command == "look":
        return look(args.pictures, args.trace, args.out)
    if args.command == "check":
        return check(args.draft)
    if args.command == "build":
        return build(args.draft, args.class_key, args.level) or prove(args.draft, args.level)
    if args.command == "prove":
        return prove(args.draft, None, args.seeds, args.laps, args.jobs)
    if args.command == "install":
        return install(args.draft, args.replace)
    return (farm if args.command == "farm" else restamp_file)(args.map, args.class_key)


if __name__ == "__main__":
    sys.exit(main())
