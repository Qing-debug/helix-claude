"""The before/after dump tool `tools/route_dump.py` (DES-B10, proof 3). No game, no board, no window."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))  # the tool is a script, not a package

import route_dump  # noqa: E402

# two floors 20 px apart, the lower one split by a marked gap that only a teleport link crosses, both ways
MAP = """# minimap_size=100,80
nodetype,pos_in_minimap,can_fall,fall_dist_exceeds_vertical_tp,is_left_platform_edge,is_right_platform_edge
blue_node,"(20, 60)",FALSE,FALSE,FALSE,FALSE
orange_node,"(32, 60)",FALSE,FALSE,FALSE,TRUE
orange_node,"(44, 57)",FALSE,FALSE,TRUE,FALSE
blue_node,"(54, 57)",FALSE,FALSE,FALSE,FALSE
blue_node,"(20, 40)",TRUE,FALSE,FALSE,FALSE
"""


def _map(folder: Path) -> Path:
    path = folder / "small.csv"
    path.write_text(MAP, encoding="utf-8")
    return path


def test_every_part_of_the_answer_is_in_the_dump(tmp_path):
    dump = route_dump.dump_map(_map(tmp_path))
    assert dump["platforms"] == [[(20, 60), (32, 60)], [(44, 57), (54, 57)], [(20, 40)]]
    assert dump["teleport_links"] == [[(32, 60), (44, 57)], [(44, 57), (32, 60)]]
    assert dump["split_ends"] == [(0, 1), (1, -1)]
    assert [pos for pos, _ in dump["nodes"]] == [(20, 60), (32, 60), (44, 57), (54, 57), (20, 40)]
    assert dict(dump["nodes"])[(44, 57)] == [(54, 57), (32, 60)]
    assert [(20, 60), (20, 40), "up", "0.55"] in dump["edges"]
    assert len(dump["first_moves"]) == 3
    # every x of every platform and 22 px past both ends, for each of the 3 stops
    assert len(dump["moves"]) == 3 * ((13 + 44) + (11 + 44) + (1 + 44))


@pytest.mark.slow
def test_two_processes_give_the_same_bytes(tmp_path):
    csv = _map(tmp_path)
    outs = [tmp_path / "a.json", tmp_path / "b.json"]
    printed = [
        subprocess.run([sys.executable, str(REPO / "tools" / "route_dump.py"), str(csv), "--out", str(out)],
                       cwd=REPO, env={**os.environ, "HELIX_NO_ELEVATE": "1"}, capture_output=True, text=True, check=True).stdout
        for out in outs
    ]
    assert printed[0] == printed[1]
    assert outs[0].read_bytes() == outs[1].read_bytes()
    assert list(json.loads(outs[0].read_text(encoding="utf-8"))) == [csv.as_posix()]


def test_a_map_that_does_not_load_exits_2(tmp_path, capsys):
    out = tmp_path / "out.json"
    assert route_dump.main([str(tmp_path / "none.csv"), "--out", str(out)]) == 2
    assert "cannot load map" in capsys.readouterr().err
    assert not out.exists()
