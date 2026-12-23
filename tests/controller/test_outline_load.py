"""Loading a map drawn as platform outlines through the controller (OUTLINE spec 1): the fill of `outline.py` is added
in memory for the class, the file's nodes stay first and unchanged."""
from returns.pipeline import is_successful

from src.classes.classes import Kanna
from src.controller.controller import BuildOutcome, MapleAgent
from src.controller.map_format import HEADER, ORANGE_NODE

# two floors 20 px apart, each drawn as its two ends: 90 px of floor with no point between
ROWS = ('blue_node,"(10, 40)",TRUE,FALSE,TRUE,FALSE',
        'orange_node,"(100, 40)",TRUE,FALSE,FALSE,TRUE',
        'orange_node,"(10, 60)",FALSE,FALSE,TRUE,FALSE',
        'blue_node,"(100, 60)",FALSE,FALSE,FALSE,TRUE')
HIS = [(10, 40), (100, 40), (10, 60), (100, 60)]


class Walker(Kanna):
    """No way up or down but walking."""
    max_vertical_traversal_dist = 0


def write_outline(folder, *comments):
    path = folder / "outline.csv"
    path.write_text("\n".join(("# minimap_size=130,100", *comments, ",".join(HEADER), *ROWS)) + "\n")
    return path


def load(path, character=None, **agent_args):
    agent = MapleAgent(characterClass=character or Kanna(), **agent_args)
    assert agent.loadMap(path).unwrap() is BuildOutcome.BUILT
    return agent


def places(agent):
    return [node.minimap_position for node in agent.node_map.values()]


def test_his_nodes_come_first_and_the_added_ones_close_the_floors(tmp_path):
    agent = load(write_outline(tmp_path))
    nodes = list(agent.node_map.values())
    assert places(agent)[:4] == HIS and not any(node.added for node in nodes[:4])
    added = nodes[4:]
    assert added and all(node.added and node.nodetype == ORANGE_NODE for node in added)
    assert not any(node.is_left_platform_edge or node.is_right_platform_edge for node in added)
    assert [node.minimap_position for node in agent.map_rotation_order] == [(10, 40), (100, 60)]
    for y in (40, 60):
        xs = sorted(x for x, at in places(agent) if at == y)
        assert max(b - a for a, b in zip(xs, xs[1:])) <= 19, (y, xs)


def test_a_change_of_class_replaces_the_added_nodes(tmp_path):
    agent = load(write_outline(tmp_path))
    first = places(agent)
    for character in (Walker(), Kanna()):
        assert is_successful(agent.setCharacterClass(character))
        assert len(places(agent)) == len(set(places(agent)))  # the old class's points went first
    assert places(agent) == first


def test_without_the_fill_the_map_holds_only_the_files_nodes(tmp_path):
    agent = load(write_outline(tmp_path), complete_outline=False)
    assert places(agent) == HIS


def test_a_gap_answered_in_the_file_gets_no_points(tmp_path):
    agent = load(write_outline(tmp_path, "# outline_gaps=(10, 40)-(100, 40)"))
    assert [x for x, y in places(agent) if y == 40] == [10, 100]
    assert len([x for x, y in places(agent) if y == 60]) > 2


def test_an_unreadable_gaps_line_leaves_the_places_open(tmp_path):
    agent = load(write_outline(tmp_path, "# outline_gaps=(10, 40)"))
    assert agent.outline_gaps is None
    assert set(agent.completion.open_pairs) == {((10, 40), (100, 40)), ((10, 60), (100, 60))}


def test_a_bad_rope_file_refuses_the_map(tmp_path):
    path = write_outline(tmp_path)
    (tmp_path / "outline.ropes.json").write_text("nope")
    agent = MapleAgent(characterClass=Kanna())
    result = agent.loadMap(path)
    assert not is_successful(result) and "outline.ropes.json" in result.failure()
    assert agent.CSVParser.CSV_file is None and agent.node_map == {}
