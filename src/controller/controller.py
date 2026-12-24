from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from src.controller.csv_parser import CSVParser
from returns.result import Failure, Success, Result
from returns.pipeline import is_successful
import networkx as nx
from src.controller.map_format import (BLUE_NODE, ORANGE_NODE, VERTICAL_LINK_PX, WALK_LINK_PX, OutlineGaps,
                                       read_outline_gaps, read_outline_kept)
from src.controller.outline import Completion, OutlineNode, Reach, RowRule, complete
from src.controller.rope_file import RopeMark, read_ropes, rope_file_for
from src.controller.path_graph import PathGraph
from src.controller.node import Node, CharacterNode
from src.classes.classes import CharacterClass
from enum import Enum


class BuildOutcome(Enum):
    """Payload of a Success result from setCharacterClass / loadMap.

    The graph requires BOTH a character class AND a CSV. Either setter
    can succeed with the graph built (BUILT) or succeed with the
    counterpart still missing (PENDING_*). A Failure result means a
    genuine error — parse, build, or bad path — not a missing counterpart."""
    BUILT = "built"
    PENDING_CHARACTER = "pending_character"
    PENDING_CSV = "pending_csv"



#thin facade over MapleAgent; the GUI also reaches controller.agent directly (src/gui/CLAUDE.md)
class Controller:

    def __init__(self, sharedInfo = None, CSV = None, characterClass = None):
        self.agent = MapleAgent(sharedInfo = sharedInfo, CSV = CSV, characterClass = characterClass)

    #raises AttributeError until a graph is built (a map and a character class are both set)
    def getGraph(self) -> nx.MultiDiGraph:
        return self.agent.pathGraph.graph

    def getNodeMap(self) -> dict[int, Node]:
        return self.agent.node_map

    def connectCharacterNode(self, char_node: CharacterNode = None) -> None:
        self.agent.connectCharacterNode(char_node)

    def deleteNode(self, node: Node) -> None:
        self.agent.deleteNode(node)

    def setCharacterClass(self, character_class: CharacterClass) -> Result[BuildOutcome, str]:
        return self.agent.setCharacterClass(character_class)

    def loadMap(self, csv_path) -> Result[BuildOutcome, str]:
        """Forwards to MapleAgent.loadMap — see there for behavior."""
        return self.agent.loadMap(csv_path)


class MapleAgent:
    def __init__(self, sharedInfo = None, CSV = None, characterClass = None, vertical_reach_px: int | None = None,
                 reach: Reach | None = None, row_rule: RowRule = RowRule(), portals: Sequence[tuple[int, int]] = (),
                 complete_outline: bool = True):
        self.characterClass = characterClass
        # The fill of an outlined map (outline.py): what the class reaches (None = its vertical number both ways), when two
        # points are level (its level_px is edge_y_tolerance_level), the portals no way may start beside, and whether to
        # fill at all (False: replaying a run folder, a map whose nodes were moved)
        self.reach = reach
        self.row_rule = row_rule
        self.portals = tuple(portals)
        self.complete_outline = complete_outline
        self.outlined_nodes: dict[int, Node] = {}  # the map file's nodes, in file order
        self.ropes: tuple[RopeMark, ...] = ()
        self.outline_gaps: frozenset | None = frozenset()  # pairs answered "gap"; None: the line can't be read
        self.outline_still_open: frozenset = frozenset()
        self.outline_kept: frozenset = frozenset()  # places of the points whose height the person chose himself
        self.completion: Completion | None = None
        self.vertical_reach_px = vertical_reach_px  # the run's own number (params.vertical_reach_px); None = the class's
        self.map_rotation_order = []
        self.sharedInfo = sharedInfo
        self.CSVParser = CSVParser(CSV = CSV)
        self.node_map: dict = {}
        self.pathGraph = None #deffered initialisation
        self.edge_y_tolerance_level = 2
        self.edge_x_tolerance_level = 2

    def _clearMapState(self) -> None:
        """Discard the current map's parsed data (node_map, map_rotation_order)
        and the graph built from it, so a new map can be loaded. Leaves the
        character class and CSV path untouched."""
        self.map_rotation_order = []
        self.node_map = {}
        self.pathGraph = None
        self.outlined_nodes = {}
        self.ropes = ()
        self.outline_gaps = frozenset()
        self.outline_still_open = frozenset()
        self.outline_kept = frozenset()
        self.completion = None


    def setCharacterClass(self, character_class: CharacterClass) -> Result[BuildOutcome, str]:
        self.characterClass = character_class

        # No valid map loaded yet — loadMap drops CSV_file on parse failure,
        # so CSV_file is the single source of truth for "a map is loaded."
        if not self.CSVParser.CSV_file:
            return Success(BuildOutcome.PENDING_CSV)

        res_agent_setup = self.setupAgent() #assumes map loaded
        if not is_successful(res_agent_setup):
            self.pathGraph = None
            return res_agent_setup
        return Success(BuildOutcome.BUILT)

    def loadMap(self, csv_path) -> Result[BuildOutcome, str]:
        self._clearMapState()
        self.setCSV(csv_path)

        res_parse = self.CSVParser.parseCSV(self.map_rotation_order, self.node_map)  # validate-then-parse is atomic (validation gates the mutation, so no half-parsed state); fills the freshly-cleared containers in-place
        if not is_successful(res_parse):
            self.setCSV(None)
            return res_parse

        # Parse succeeded -> node_map is populated and survives from here.
        self.outlined_nodes = dict(self.node_map)
        res_beside = self._readBesideMap(Path(csv_path))
        if not is_successful(res_beside):
            self.setCSV(None)
            self._clearMapState()
            return Failure(res_beside.failure())
        if self.characterClass is None:
            return Success(BuildOutcome.PENDING_CHARACTER)  # genuinely waiting for a character, not an error

        # Character present: any setupAgent failure is a real build error
        # (the no-character case is already handled above), so surface it as
        # Failure with its reason. Keep the parsed data; only drop the graph.
        res_agent_setup = self.setupAgent()
        if not is_successful(res_agent_setup):
            self.pathGraph = None
            return res_agent_setup
        return Success(BuildOutcome.BUILT)


    def setCSV(self, csv_path) -> None:
        """
        Set the CSV the agent loads from. Parsing and the graph rebuild are
        done by loadMap, not here.

        csv_path may be a str or a pathlib.Path. Stored as a Path so
        CSVParser._readRows's .exists() check works.
        """
        self.CSVParser.CSV_file = Path(csv_path) if csv_path is not None else None

    def _readBesideMap(self, path: Path) -> Result[None, str]:
        """The rope marks beside the map and its `# outline_gaps` and `# outline_kept` lines (OUTLINE spec 1 and 4). A rope
        file that cannot be read refuses the map; a gaps line that cannot be read only leaves every question open, and a
        kept line that cannot be read keeps no point."""
        roped = read_ropes(rope_file_for(path))
        if not is_successful(roped):
            return Failure(roped.failure())
        self.ropes = roped.unwrap().ropes
        positions = {node.minimap_position for node in self.outlined_nodes.values()}
        try:
            with open(path, "r") as file:
                lines = file.readlines()
            answers = read_outline_gaps(lines, positions)
            self.outline_kept, _ = read_outline_kept(lines, positions)
        except (OSError, UnicodeDecodeError):  # the parser has just read it: only a file changed in between
            answers = OutlineGaps(None, frozenset())
        self.outline_gaps = answers.gaps
        self.outline_still_open = answers.still_open
        return Success(None)

    def _fillOutline(self) -> None:
        """node_map becomes the map file's nodes, then the points this class needs (OUTLINE spec 1 and 2), so his nodes
        win every tie. The points added for a class before go; a node someone else put in (a character node) stays."""
        own = {key: node for key, node in self.outlined_nodes.items() if key in self.node_map}  # not the deleted ones
        others = {key: node for key, node in self.node_map.items() if key not in own and not node.added}
        self.node_map = dict(own)
        self.completion = None
        if self.complete_outline and own and self.characterClass is not None:
            reach = self.reach
            if reach is None:
                px = self.characterClass.max_vertical_traversal_dist
                reach = Reach(px, px)
            drawn = [OutlineNode(node.minimap_position, node.can_fall, node.is_left_platform_edge,
                                 node.is_right_platform_edge, node.nodetype == BLUE_NODE) for node in own.values()]
            self.completion = complete(drawn, self.ropes, reach,
                                       replace(self.row_rule, level_px=self.edge_y_tolerance_level),
                                       self.outline_gaps, self.portals, self.outline_still_open)
            for point in self.completion.added:
                node = Node(ORANGE_NODE, point.pos, point.can_fall, False, False, False, added=True)
                self.node_map[node.uuid] = node
        self.node_map.update(others)

    def setupAgent(self) -> Result[None, str]:
        self._fillOutline()
        # STEP 1: Initialize PathGraph with references to MapleAgent's data containers + populate self.pathGraph with a functional pathgraph object
        setup_path_graph_res = self._setupPathGraph()
        if not is_successful(setup_path_graph_res):
            return setup_path_graph_res

        # STEP 2: Build graph edges using the pathgraph object
        create_edges_res = self.pathGraph.buildGraph()
        if not is_successful(create_edges_res):
            return create_edges_res

        return Success(None)


    def connectCharacterNode(self, char_node: CharacterNode) -> None:
        self.pathGraph.connectCharacterNode(char_node)

    def deleteNode(self, node: Node) -> None:
        self.pathGraph.deleteNode(node)

    def buildPathGraphFor(self, node_map) -> Result[PathGraph, str]:
        """Single construction site for PathGraph. Returns Failure when no
        character class is selected — PathGraph requires the character's
        vertical reach, which we cannot synthesize.

        Used by both runtime (_setupPathGraph) and the Map Editor preview
        (MapEditor._buildPreviewGraph). Keeps PathGraph unaware of
        CharacterClass — it consumes the ints directly.

        Horizontally it links nodes as maps are drawn (WALK_LINK_PX, the same
        for every class). Vertically it looks as far as the class or the run
        reaches, and never less than VERTICAL_LINK_PX; the route graph then
        drops the links that the class cannot make."""
        if self.characterClass is None:
            return Failure(
                "No character selected. Pick a character in the main window "
                "before building the path graph."
            )
        reach_v = self.vertical_reach_px
        if reach_v is None:
            reach_v = self.characterClass.max_vertical_traversal_dist
        return Success(PathGraph(
            node_map=node_map,
            edge_y_alignment_allowance=self.edge_y_tolerance_level,
            edge_x_alignment_allowance=self.edge_x_tolerance_level,
            max_horizontal_traversal_dist=WALK_LINK_PX,
            max_vertical_traversal_dist=max(VERTICAL_LINK_PX, reach_v),
        ))

    def _setupPathGraph(self) -> Result[None, str]:
        res = self.buildPathGraphFor(self.node_map)
        if not is_successful(res):
            return res
        self.pathGraph = res.unwrap()
        return Success(None)