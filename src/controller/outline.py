"""Completes an outlined map in memory: from the points a person set at the ends of the platforms to the points the
walker needs (H213). `complete` finds the platforms (F1), the places nobody answered yet, the points on long floors (F2)
and the ways up and down that are missing (F0, F3). `mark_gap` says what a "No, a gap" writes. The rules and their names
are in the OUTLINE spec, section 2.

Pure: no Tk, and no `src.route` import (import-linter contract c), so what the class can do (`Reach`) and what the walker
takes as level (`RowRule`) come in as arguments. The copies of the walker's own numbers below are compared with their
sources in `tests/controller/test_outline.py`. Positions are minimap pixels, y grows downward."""
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field, replace

from src.controller.map_format import WALK_LINK_PX
from src.controller.rope_file import KEEP_OUT_X_PX, ON_ROPE_DX, RopeMark, near_rope_end

Pos = tuple[int, int]
Pair = tuple[Pos, Pos]  # the left point first

SPACING_PX = 18         # wanted distance of the points on a floor; WALK_LINK_PX where this does not work out
WAY_EVERY_PX = 38       # each stretch of this length of an overlap gets a way [first value]
WAY_NEAR_X_PX = 5       # two nodes this near in x are above each other (`MovementParams.near_x_px`)
END_MARGIN_PX = 3       # a way stands this far inside both floors: `MovementParams.arrive_px` + 1
PORTAL_PX = 10          # no way up starts this near a portal, Up would enter it (H234) [first value]


@dataclass(frozen=True)
class OutlineNode:
    """One point of the map file. `left_end`: the floor ends at this pixel on the left side."""
    pos: Pos
    can_fall: bool
    left_end: bool
    right_end: bool
    stop: bool


@dataclass(frozen=True)
class Reach:
    """How far the class gets up, and down by teleport; 0 = not at all."""
    up_px: int
    down_px: int


@dataclass(frozen=True)
class RowRule:
    """When two points are level: `level_px` apart in height, or `slope_px` over a long enough way. The walker's rule
    (`terrain._walk_links`)."""
    level_px: int = 2
    slope_px: int = 6
    slope_grade: float = 0.5

    def level(self, a: Pos, b: Pos) -> bool:
        dy = abs(a[1] - b[1])
        return dy <= self.level_px or (dy <= self.slope_px and dy <= self.slope_grade * abs(a[0] - b[0]))


@dataclass(frozen=True)
class Added:
    """A point the program adds. `platform` is its place in `Completion.platforms`."""
    pos: Pos
    can_fall: bool
    platform: int


@dataclass(frozen=True)
class Note:
    """`kind`: "single" (a platform of one point), "hole" (a floor with no room for its points), "tight" (a way nearer
    than END_MARGIN_PX to an end) or "no_way" (a missing way with no room for it). `args` are the values in `text`."""
    kind: str
    place: Pos
    text: str
    args: tuple[Pos | str, ...]


@dataclass(frozen=True)
class Completion:
    """`added` in the order they go behind the person's nodes; `platforms` as indices of the person's nodes, left to
    right, in the order of their first node; `open_pairs` from left to right."""
    added: tuple[Added, ...]
    platforms: tuple[tuple[int, ...], ...]
    open_pairs: tuple[Pair, ...]
    notes: tuple[Note, ...]


@dataclass(frozen=True)
class GapAnswer:
    """The nodes to tick as right end and as left end (None: no mark), then all pairs answered "gap" and all pairs that
    stay open in spite of their marks, both after the answer."""
    right_end: int | None
    left_end: int | None
    gaps: tuple[Pair, ...]
    still_open: tuple[Pair, ...]


def complete(
    nodes: Sequence[OutlineNode],
    ropes: Sequence[RopeMark],
    reach: Reach,
    rule: RowRule = RowRule(),
    gaps: Collection[Pair] | None = (),
    portals: Sequence[Pos] = (),
    still_open: Collection[Pair] = (),
) -> Completion:
    """What the map needs for a class with this reach. `gaps`: the pairs answered "gap", None = that line of the file
    cannot be read. Never changes or refuses `nodes`; the same input gives the same output."""
    rows = find_rows(nodes, rule, gaps, still_open)
    fill = _Fill(nodes, rows, ropes, reach, rule, portals)
    fill.name_single_points()
    fill.add_ways()
    fill.fill_floors()
    added = sorted(fill.added, key=lambda a: (a.platform, a.pos))
    return Completion(tuple(added), rows.platforms, tuple(sorted(rows.open_pairs)), tuple(fill.notes))


def mark_gap(
    nodes: Sequence[OutlineNode],
    pair: Pair,
    gaps: Collection[Pair],
    rule: RowRule = RowRule(),
    still_open: Collection[Pair] = (),
) -> GapAnswer:
    """What to write when the person answers "No, a gap" for `pair`, two points of the map, left one first. A short pair
    the walker would link gets the two end marks, any other an entry. An answer closes only its own pair: a pair that is
    no floor now and that the new marks would make floor (row 3) goes into `still_open`."""
    left, right = pair
    gaps_after = set(gaps) - {pair}
    open_after = set(still_open) - {pair}
    if right[0] - left[0] > WALK_LINK_PX or not rule.level(left, right):
        return GapAnswer(None, None, tuple(sorted(gaps_after | {pair})), tuple(sorted(open_after)))
    places = [node.pos for node in nodes]
    right_end, left_end = places.index(left), places.index(right)
    marked = list(nodes)
    for index, ends in ((right_end, (nodes[right_end].left_end, True)), (left_end, (True, nodes[left_end].right_end))):
        node = nodes[index]
        marked[index] = OutlineNode(node.pos, node.can_fall, ends[0], ends[1], node.stop)
    floor_now = find_rows(nodes, rule, gaps_after, open_after).floors
    floors = find_rows(marked, rule, gaps_after, open_after).floors
    open_after |= {(nodes[a].pos, nodes[b].pos) for a, b in floors if (a, b) not in floor_now}
    return GapAnswer(right_end, left_end, tuple(sorted(gaps_after)), tuple(sorted(open_after)))


def bare(nodes: Iterable[OutlineNode]) -> list[OutlineNode]:
    """The nodes without their end marks."""
    return [replace(node, left_end=False, right_end=False) for node in nodes]


def is_pair(nodes: Sequence[OutlineNode], pair: Pair, rule: RowRule) -> bool:
    """Whether no other point stands between the two on their row: the fill takes them as a pair (spec 2 F1), whatever
    their marks say. Two points he moved to heights that are no pair any more (their answer stays, spec 4) have a row too:
    the box around them."""
    rows = find_rows(bare(nodes), rule, (), (pair,))
    if pair in rows.open_pairs or any((nodes[a].pos, nodes[b].pos) == pair for a, b in rows.floors):
        return True
    (ax, ay), (bx, by) = pair
    low, high = min(ay, by) - rule.level_px, max(ay, by) + rule.level_px
    return not rule.level(*pair) and not any(ax < n.pos[0] < bx and low <= n.pos[1] <= high for n in nodes)


def floor_points(nodes: Sequence[OutlineNode], pair: Pair, ropes: Sequence[RopeMark], rule: RowRule, gaps: Collection[Pair],
                 still_open: Collection[Pair]) -> list[Pos] | None:
    """The points F2 places between the two when there is floor; None when there is no room for them (a `hole`)."""
    first = dict[Pos, int]()
    for k, node in enumerate(nodes):
        first.setdefault(node.pos, k)
    floors = tuple(dict.fromkeys((*find_rows(nodes, rule, gaps, still_open).floors, (first[pair[0]], first[pair[1]]))))
    fill = _Fill(nodes, Rows(floors, (), _platforms(nodes, first, floors)), ropes, Reach(0, 0), rule, ())
    fill.stretches = [stretch for stretch in fill.stretches if (stretch.left, stretch.right) == pair]
    fill.fill_floors()
    return None if fill.notes else sorted(added.pos for added in fill.added)


# --- F1: which neighbours share a floor -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Rows:
    floors: tuple[tuple[int, int], ...]  # pairs of node indices, the left one first
    open_pairs: tuple[Pair, ...]
    platforms: tuple[tuple[int, ...], ...]


def find_rows(
    nodes: Sequence[OutlineNode], rule: RowRule, gaps: Collection[Pair] | None, still_open: Collection[Pair]
) -> Rows:
    first: dict[Pos, int] = {}  # of two nodes at one place the first counts
    for i, node in enumerate(nodes):
        first.setdefault(node.pos, i)
    used = list(first.values())
    floors: list[tuple[int, int]] = []
    open_pairs: list[Pair] = []
    wide: list[tuple[int, int]] = []  # over WALK_LINK_PX and not floor: asked, unless the floor goes on flat
    neighbours = _level_neighbours(nodes, used, rule)
    for a, b in neighbours:
        left, right = nodes[a], nodes[b]
        pair = (left.pos, right.pos)
        if left.right_end or right.left_end or (gaps is not None and pair in gaps):
            continue
        if right.pos[0] - left.pos[0] <= WALK_LINK_PX:
            floors.append((a, b))
        elif left.left_end and right.right_end and gaps is not None and pair not in still_open:
            floors.append((a, b))
        else:
            wide.append((a, b))
    # A pair is not asked when floor goes on flat from one of its points towards the other: that floor does not end there,
    # so the question belongs to where it does end. A neighbour higher than that can be a low box on the floor. A pair
    # that waits for the person's answer is always asked.
    flat = [(a, b) for a, b in floors if abs(nodes[a].pos[1] - nodes[b].pos[1]) <= rule.level_px]
    goes_on_right, goes_on_left = {a for a, _ in flat}, {b for _, b in flat}
    for a, b in wide:
        pair = (nodes[a].pos, nodes[b].pos)
        if pair in still_open or (a not in goes_on_right and b not in goes_on_left):
            open_pairs.append(pair)
    open_pairs += [pair for pair in _long_slopes(nodes, used, rule, floors, neighbours) if not gaps or pair not in gaps]
    return Rows(tuple(floors), tuple(open_pairs), _platforms(nodes, first, floors))


def _level_neighbours(nodes: Sequence[OutlineNode], used: Sequence[int], rule: RowRule) -> list[tuple[int, int]]:
    """Every node with its nearest level node on each side, at any distance; the left one first, no pair twice."""
    pairs: dict[tuple[int, int], None] = {}
    for a in used:
        for side in (-1, 1):
            best: tuple[int, int] | None = None
            for b in used:
                away = side * (nodes[b].pos[0] - nodes[a].pos[0])
                if away > 0 and (best is None or away < best[0]) and rule.level(nodes[a].pos, nodes[b].pos):
                    best = (away, b)
            if best is not None:
                pairs[(a, best[1]) if side > 0 else (best[1], a)] = None
    return list(pairs)


def _long_slopes(
    nodes: Sequence[OutlineNode], used: Sequence[int], rule: RowRule, floors: Iterable[tuple[int, int]],
    neighbours: Iterable[tuple[int, int]],
) -> list[Pair]:
    """Row 5: two platform ends facing each other, too far apart in height to be level but no steeper than a slope, with
    no other point between them."""
    has_right = {a for a, _ in floors}
    has_left = {b for _, b in floors}
    level_right = dict[int, int]()  # the x of a node's nearest level node on the right
    level_left = dict[int, int]()
    for a, b in neighbours:
        level_right[a] = min(nodes[b].pos[0], level_right.get(a, nodes[b].pos[0]))
        level_left[b] = max(nodes[a].pos[0], level_left.get(b, nodes[a].pos[0]))
    found: dict[int, tuple[int, int]] = {}  # left node -> (distance, right node)
    for a in used:
        if a in has_right or nodes[a].right_end:
            continue
        ax, ay = nodes[a].pos
        for b in used:
            bx, by = nodes[b].pos
            if b in has_left or nodes[b].left_end or bx <= ax:
                continue
            dy = abs(by - ay)
            if dy <= rule.slope_px or dy > rule.slope_grade * (bx - ax):
                continue
            if level_right.get(a, bx) < bx or level_left.get(b, ax) > ax:
                continue
            low, high = min(ay, by), max(ay, by)
            if any(ax <= nodes[c].pos[0] <= bx and low <= nodes[c].pos[1] <= high for c in used if c not in (a, b)):
                continue
            if a not in found or bx - ax < found[a][0]:
                found[a] = (bx - ax, b)
    nearest_left: dict[int, tuple[int, int]] = {}
    for a, (away, b) in found.items():
        if b not in nearest_left or away < nearest_left[b][0]:
            nearest_left[b] = (away, a)
    return [(nodes[a].pos, nodes[b].pos) for b, (_, a) in nearest_left.items()]


def _platforms(
    nodes: Sequence[OutlineNode], first: dict[Pos, int], floors: Iterable[tuple[int, int]]
) -> tuple[tuple[int, ...], ...]:
    """The chains of nodes joined by floor. A second node at one place belongs to the platform of the first."""
    root = [first[node.pos] for node in nodes]

    def find(i: int) -> int:
        while root[i] != i:
            i = root[i]
        return i

    for a, b in floors:
        ra, rb = find(a), find(b)
        root[max(ra, rb)] = min(ra, rb)
    groups: dict[int, list[int]] = {}
    for i in range(len(nodes)):
        groups.setdefault(find(i), []).append(i)
    return tuple(tuple(sorted(groups[r], key=lambda i: (nodes[i].pos[0], i))) for r in sorted(groups))


# --- F0, F2, F3, F4: the points -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Seat:
    """A node as the walker sees it: the person's in file order, then the added ones."""
    pos: Pos
    platform: int
    can_fall: bool
    left_end: bool = False
    right_end: bool = False

    def ends_towards(self, side: int) -> bool:
        return self.right_end if side > 0 else self.left_end


@dataclass(frozen=True)
class _Stretch:
    """The floor between two neighbours."""
    left: Pos
    right: Pos
    platform: int
    can_fall: bool

    def y(self, x: int) -> int:
        """The height of the straight line at x, rounded half up."""
        (ax, ay), (bx, by) = self.left, self.right
        width = bx - ax
        return (2 * (ay * width + (by - ay) * (x - ax)) + width) // (2 * width)


@dataclass(frozen=True)
class _Place:
    """A possible way at x between two floors, and the directions of it that are missing."""
    x: int
    upper: _Seat
    lower: _Seat
    ways: frozenset[str]

    @property
    def middle(self) -> Pos:
        return self.x, (self.upper.pos[1] + self.lower.pos[1]) // 2


@dataclass
class _Fill:
    nodes: Sequence[OutlineNode]
    rows: Rows
    ropes: Sequence[RopeMark]
    reach: Reach
    rule: RowRule
    portals: Sequence[Pos]
    notes: list[Note] = field(default_factory=list)
    added: list[Added] = field(default_factory=list)

    def __post_init__(self) -> None:
        platform_of = {i: k for k, members in enumerate(self.rows.platforms) for i in members}
        self.seats = [_Seat(n.pos, platform_of[i], n.can_fall, n.left_end, n.right_end) for i, n in enumerate(self.nodes)]
        self.stretches: list[_Stretch] = []
        for a, b in self.rows.floors:
            left, right = self.nodes[a], self.nodes[b]
            self.stretches.append(_Stretch(left.pos, right.pos, platform_of[a], left.can_fall and right.can_fall))
        self.xs = [[self.nodes[i].pos[0] for i in members] for members in self.rows.platforms]  # left to right
        self.holes: set[_Stretch] = set()

    def name_single_points(self) -> None:
        for members in self.rows.platforms:
            places = {self.nodes[i].pos for i in members}
            if len(places) == 1:
                place = places.pop()
                self.notes.append(Note("single", place, "This platform has only one point. Put one on each end.", (place,)))

    # --- floors ---

    def fill_floors(self) -> None:
        """F2: the points on every floor the walker cannot cross yet, between the ways that stand on it by now."""
        for stretch in self.stretches:
            xs = self._points_on(stretch, self._standing_on(stretch))
            if xs is None:
                left, right = stretch.left, stretch.right
                place = ((left[0] + right[0]) // 2, stretch.y((left[0] + right[0]) // 2))
                text = (f"No points fit between {left} and {right} (a rope or a portal is too near, or the slope is too "
                        "steep for single steps), so she can't walk across there.")
                self.notes.append(Note("hole", place, text, (left, right)))
                continue
            for x in xs:
                self._add(self._seat_on(stretch, x))

    def _standing_on(self, stretch: _Stretch) -> list[int]:
        """Where ways were put on this floor."""
        return sorted(a.pos[0] for a in self.added if a.platform == stretch.platform
                      and stretch.left[0] < a.pos[0] < stretch.right[0] and a.pos[1] == stretch.y(a.pos[0]))

    def _points_on(self, stretch: _Stretch, standing: Sequence[int]) -> list[int] | None:
        """The x's to add so that the walker can cross, None when it cannot be done."""
        stops = [stretch.left[0], *standing, stretch.right[0]]
        out: list[int] = []
        for a, b in zip(stops, stops[1:]):
            points = self._steps(stretch, a, b)
            if points is None:
                return None
            out += points
        return out

    def _steps(self, stretch: _Stretch, start: int, end: int) -> tuple[int, ...] | None:
        """The fewest x's between two points of a floor, then the most even ones, then the leftmost."""
        low, high = sorted((stretch.left[1], stretch.right[1]))
        tolerance = max(self.rule.level_px, self.rule.slope_px)
        others = [seat.pos for seat in self.seats if seat.platform != stretch.platform and start < seat.pos[0] < end
                  and low - tolerance <= seat.pos[1] <= high + tolerance]  # those that can be level with a point here
        if end - start <= WALK_LINK_PX and self._linked(stretch, start, end, others):
            return ()
        free = [x for x in range(start + 1, end) if self._free(self._seat_on(stretch, x))]
        for longest in (SPACING_PX, WALK_LINK_PX):
            best: dict[int, tuple[int, int, tuple[int, ...]]] = {start: (0, 0, ())}
            for x in (*free, end):
                routes = sorted((best[last][0] + 1, best[last][1] + (x - last) ** 2, best[last][2], last)
                                for last in range(max(start, x - longest), x) if last in best)
                for count, uneven, path, last in routes:
                    if self._linked(stretch, last, x, others):
                        best[x] = count, uneven, (*path, x)
                        break
            if end in best:
                return best[end][2][:-1]
        return None

    def _linked(self, stretch: _Stretch, a: int, b: int, others: Sequence[Pos]) -> bool:
        """The walker links two neighbouring points of a floor, seen from both: they are level and it finds none of
        `others`, the nodes of other floors, first."""
        left, right = (a, stretch.y(a)), (b, stretch.y(b))
        return self.rule.level(left, right) and not any(
            a < pos[0] < b and (self.rule.level(left, pos) or self.rule.level(pos, right)) for pos in others)

    def _seat_on(self, stretch: _Stretch, x: int) -> _Seat:
        return _Seat((x, stretch.y(x)), stretch.platform, stretch.can_fall)

    def _add(self, seat: _Seat) -> None:
        self.seats.append(seat)
        self.added.append(Added(seat.pos, seat.can_fall, seat.platform))

    # --- where a point may stand ---

    def _free(self, seat: _Seat) -> bool:
        return (near_rope_end(seat.pos, self.ropes) is None and not self._joins(seat) and not self._breaks(seat)
                and not self._lifts_at_a_portal(seat))

    def _joins(self, seat: _Seat) -> bool:
        """F4: the walker would walk between this point and a node of another platform."""
        for side in (-1, 1):
            near = self._level_beside(seat.pos, side)
            if near is not None and near.platform != seat.platform and not near.ends_towards(-side):
                return True
        for other in self.seats:
            away = seat.pos[0] - other.pos[0]
            if other.platform == seat.platform or not 0 < abs(away) <= WALK_LINK_PX or not self.rule.level(other.pos, seat.pos):
                continue
            side = 1 if away > 0 else -1
            nearest = self._level_beside(other.pos, side)
            if not other.ends_towards(side) and (nearest is None or abs(away) < abs(nearest.pos[0] - other.pos[0])):
                return True
        return False

    def _level_beside(self, pos: Pos, side: int) -> _Seat | None:
        """The node the walker takes as the floor neighbour on this side (`terrain._walk_links`)."""
        best: _Seat | None = None
        for seat in self.seats:
            away = side * (seat.pos[0] - pos[0])
            if 0 < away <= WALK_LINK_PX and (best is None or away < abs(best.pos[0] - pos[0])) and self.rule.level(pos, seat.pos):
                best = seat
        return best

    def _breaks(self, new: _Seat) -> bool:
        """With this point the walker would no longer see a way up or down that stands: it looks only at the nearest
        node above and below."""
        around = [seat for seat in self.seats if abs(seat.pos[0] - new.pos[0]) <= 2 * WAY_NEAR_X_PX]
        for seat in around:
            if abs(seat.pos[0] - new.pos[0]) > WAY_NEAR_X_PX:
                continue
            for up in (True, False):
                goal = self._way_from(seat, up, around)
                if goal is not None and goal != new.platform and self._way_from(seat, up, [*around, new]) != goal:
                    return True
        return False

    def _lifts_at_a_portal(self, new: _Seat) -> bool:
        """With this point an up move could start beside a portal: from the point itself, or from a node below it. The farm
        check refuses the map for that (`farm/plan.py`), and an added point is not his to move. Any node above counts, also
        one the walker would not take."""
        for seat in self.seats:
            low, high = (new.pos, seat.pos) if seat.pos[1] < new.pos[1] else (seat.pos, new.pos)
            if abs(low[0] - high[0]) <= WAY_NEAR_X_PX and 0 < low[1] - high[1] <= self.reach.up_px and self._at_portal(low):
                return True
        return False

    def _at_portal(self, pos: Pos) -> bool:
        return any(abs(pos[0] - x) <= PORTAL_PX and abs(pos[1] - y) <= self.rule.slope_px for x, y in self.portals)

    # --- ways ---

    def _way_from(self, seat: _Seat, up: bool, seats: Iterable[_Seat]) -> int | None:
        """The platform the walker gets to from this node straight up or down, as `terrain._vertical_links` finds it."""
        x, y = seat.pos
        best: tuple[int, int] | None = None
        goal: _Seat | None = None
        for other in seats:
            height = y - other.pos[1] if up else other.pos[1] - y
            key = (height, abs(other.pos[0] - x))
            if key[1] > WAY_NEAR_X_PX or height <= 0 or (best is not None and key >= best):
                continue
            if height <= (self.reach.up_px if up else self.reach.down_px) or (not up and seat.can_fall):
                best, goal = key, other
        if goal is None or goal.platform == seat.platform:
            return None
        if (goal.left_end or goal.right_end) and not (goal.left_end and x >= goal.pos[0]
                                                      or goal.right_end and x <= goal.pos[0]):
            return None  # `PathGraph._isVerticalEdgeValid`
        low, high = sorted((y, goal.pos[1]))
        for stretch in self.stretches:
            if stretch.platform not in (seat.platform, goal.platform) and stretch.left[0] <= x <= stretch.right[0] \
                    and low < _height(stretch.left, stretch.right, x) < high:
                return None  # a floor between
        return goal.platform

    def add_ways(self) -> None:
        """F0 and F3. Which ways are missing is judged on the person's nodes alone."""
        self.holes = {s for s in self.stretches if self._points_on(s, ()) is None}
        leads_to = self._leads_to()
        between = self._overlaps()
        for upper, lower in sorted(between):
            missing = frozenset(way for way, start, end in (("up", lower, upper), ("down", upper, lower))
                                if end not in leads_to[start])
            places = [_Place(p.x, p.upper, p.lower, p.ways & missing) for p in between[upper, lower]]
            places = [p for p in places if p.ways]
            if places:
                self._add_ways_between(places)

    def _leads_to(self) -> list[set[int]]:
        """For each platform the platforms the ways between the person's own nodes lead to, over others too."""
        direct: list[set[int]] = [set() for _ in self.rows.platforms]
        for seat in self.seats:
            for up in (True, False):
                goal = self._way_from(seat, up, self.seats)
                if goal is not None:
                    direct[seat.platform].add(goal)
        out = []
        for start in range(len(direct)):
            seen, todo = {start}, [start]
            while todo:
                new = direct[todo.pop()] - seen
                seen |= new
                todo += new
            out.append(seen)
        return out

    def _overlaps(self) -> dict[tuple[int, int], list[_Place]]:
        """Per platform and the next one below it: every x where they lie over each other, with the ways the class has."""
        out: dict[tuple[int, int], list[_Place]] = {}
        everywhere = [x for xs in self.xs for x in xs]
        for x in range(min(everywhere, default=0), max(everywhere, default=-1) + 1):
            stack = [seat for k in range(len(self.xs)) if (seat := self._floor_at(k, x)) is not None]
            stack.sort(key=lambda seat: seat.pos[1])
            for upper, lower in zip(stack, stack[1:]):
                height = lower.pos[1] - upper.pos[1]
                ways = {way for way, works in (("up", 0 < height <= self.reach.up_px),
                                               ("down", height > 0 and (height <= self.reach.down_px or upper.can_fall)))
                        if works}
                if ways:
                    out.setdefault((upper.platform, lower.platform), []).append(_Place(x, upper, lower, frozenset(ways)))
        return out

    def _floor_at(self, platform: int, x: int) -> _Seat | None:
        """The platform's floor at x: the person's node, else the point between its two neighbours."""
        if not self.xs[platform][0] <= x <= self.xs[platform][-1]:
            return None
        for i in self.rows.platforms[platform]:
            if self.nodes[i].pos[0] == x:
                return self.seats[i]
        over = [s for s in self.stretches if s.platform == platform and s.left[0] < x < s.right[0]]
        return self._seat_on(min(over, key=lambda s: s.right[0] - s.left[0]), x) if over else None

    def _add_ways_between(self, places: list[_Place]) -> None:
        """One way in each part of the overlap of at most WAY_EVERY_PX, then one for a direction that has none yet."""
        room = [p for p in places if self._has_room(p)]
        inside = [p for p in room if self._margin(p) >= END_MARGIN_PX]
        first, last = places[0].x, places[-1].x
        parts = max(1, -(-(last - first) // WAY_EVERY_PX))
        done: set[str] = set()
        for part in range(parts):
            start, end = first + (last - first) * part / parts, first + (last - first) * (part + 1) / parts
            choice = [p for p in inside if start <= p.x < end or p.x == last == end]
            done |= self._add_best(choice, (start + end) / 2)
        nowhere: list[str] = []
        for way in ("up", "down"):
            if way in done or not any(way in p.ways for p in places):
                continue
            choice = [p for p in inside if way in p.ways]
            got = self._add_best(choice, (first + last) / 2)
            if not got:
                left = [p for p in room if way in p.ways]
                got = self._add_best(left, left[(len(left) - 1) // 2].x, tight=True) if left else set()
            if not got:
                nowhere.append(way)
            done |= got
        if nowhere:
            self._note_no_way([p for p in places if nowhere[0] in p.ways], " or ".join(nowhere))

    def _add_best(self, choice: Iterable[_Place], middle: float, tight: bool = False) -> frozenset[str] | set[str]:
        """Adds the best place that works and returns the directions it gives."""
        def rank(place: _Place) -> tuple[int, int, float, int]:
            own = 0 if tight or self._is_own(place.upper) else 1 if self._is_own(place.lower) else 2
            return -len(place.ways), own, abs(place.x - middle), place.x

        for place in sorted(choice, key=rank):
            if not self._has_room(place) or not self._leaves_floors_whole(place):
                continue
            for seat in (place.upper, place.lower):
                if not self._stands(seat):
                    self._add(seat)
            if tight:
                ends = place.upper.pos, place.lower.pos
                self.notes.append(Note("tight", place.middle, f"The way between {ends[0]} and {ends[1]} has little room: it is "
                                       f"less than {END_MARGIN_PX} px from the end of a platform, so she may miss it.", ends))
            return place.ways
        return set()

    def _note_no_way(self, places: Sequence[_Place], way: str) -> None:
        place = places[len(places) // 2]
        ends = place.upper.pos, place.lower.pos
        text = (f"There is no room for a way {way} between the platforms at {ends[0]} and {ends[1]}: a rope, a portal, an "
                "open question or another platform is too near everywhere.")
        self.notes.append(Note("no_way", place.middle, text, (*ends, way)))

    def _is_own(self, seat: _Seat) -> bool:
        return any(node.pos == seat.pos for node in self.nodes)

    def _stands(self, seat: _Seat) -> bool:
        return any(other.pos == seat.pos for other in self.seats)

    def _margin(self, place: _Place) -> int:
        """How far the place is inside the nearer end of its two floors."""
        ends = (self.xs[place.upper.platform], self.xs[place.lower.platform])
        return min(min(place.x - xs[0], xs[-1] - place.x) for xs in ends)

    def _has_room(self, place: _Place) -> bool:
        """The rules for the x of a way that do not depend on what the floors still get."""
        x, (_, top), (_, bottom) = place.x, place.upper.pos, place.lower.pos
        for rope in self.ropes:
            if abs(x - (rope.x + ON_ROPE_DX)) <= KEEP_OUT_X_PX and rope.top_y < bottom and rope.bottom_y > top:
                return False
        for left, right in self.rows.open_pairs:
            if left[0] < x < right[0] and top < _height(left, right, x) < bottom:
                return False
        if self._at_portal(place.lower.pos):
            return False
        new = [seat for seat in (place.upper, place.lower) if not self._stands(seat)]
        if any(near_rope_end(seat.pos, self.ropes) is not None for seat in (place.upper, place.lower)):
            return False
        if not all(self._free(seat) for seat in new):
            return False
        seats = [*self.seats, *new]
        return all(self._way_from(start, way == "up", seats) == goal.platform
                   for way, start, goal in (("up", place.lower, place.upper), ("down", place.upper, place.lower))
                   if way in place.ways)

    def _leaves_floors_whole(self, place: _Place) -> bool:
        """The floors can still be filled with the way's points on them."""
        for seat in (place.upper, place.lower):
            if self._stands(seat):
                continue
            for stretch in self.stretches:
                if stretch.platform != seat.platform or not stretch.left[0] < place.x < stretch.right[0] \
                        or stretch.y(place.x) != seat.pos[1]:
                    continue
                if stretch in self.holes or self._points_on(stretch, sorted({*self._standing_on(stretch), place.x})) is None:
                    return False
        return True


def _height(left: Pos, right: Pos, x: int) -> float:
    """The straight line between two points, at x."""
    return left[1] + (right[1] - left[1]) * (x - left[0]) / (right[0] - left[0])
