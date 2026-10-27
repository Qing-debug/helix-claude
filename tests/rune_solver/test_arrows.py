import dataclasses
import subprocess
import sys
from pathlib import Path

import pytest
from returns.pipeline import is_successful

from src.input.protocol import Key
from src.rune_solver.arrows import (
    DIRECTIONS,
    PANEL_ARROWS,
    Arrow,
    ArrowBox,
    PanelRead,
    keys_for,
    order_left_to_right,
    to_key,
)

REPO = Path(__file__).resolve().parents[2]


def _box(cls: Arrow, x1: float, x2: float, y1: float = 0.0, conf: float = 0.9) -> ArrowBox:
    return ArrowBox(cls=cls, conf=conf, xyxy=(x1, y1, x2, y1 + 10.0))


def test_1_arrow_values_directions_and_panel_size():
    assert Arrow.UP == 0
    assert Arrow.DOWN == 1
    assert Arrow.LEFT == 2
    assert Arrow.RIGHT == 3
    assert Arrow.SPINNING == 4
    assert DIRECTIONS == (Arrow.UP, Arrow.DOWN, Arrow.LEFT, Arrow.RIGHT)
    assert PANEL_ARROWS == 4


def test_2_to_key_maps_each_direction_and_fails_for_spinning():
    assert is_successful(to_key(Arrow.UP)) and to_key(Arrow.UP).unwrap() == Key.UP
    assert is_successful(to_key(Arrow.DOWN)) and to_key(Arrow.DOWN).unwrap() == Key.DOWN
    assert is_successful(to_key(Arrow.LEFT)) and to_key(Arrow.LEFT).unwrap() == Key.LEFT
    assert is_successful(to_key(Arrow.RIGHT)) and to_key(Arrow.RIGHT).unwrap() == Key.RIGHT
    spinning = to_key(Arrow.SPINNING)
    assert not is_successful(spinning)
    assert "spinning" in spinning.failure()


def test_3_keys_for_keeps_order():
    result = keys_for([Arrow.UP, Arrow.DOWN, Arrow.LEFT, Arrow.RIGHT])
    assert is_successful(result)
    assert result.unwrap() == (Key.UP, Key.DOWN, Key.LEFT, Key.RIGHT)


@pytest.mark.parametrize("arrows, expected_fragment", [
    ([Arrow.UP, Arrow.DOWN, Arrow.LEFT], "got 3"),
    ([Arrow.UP, Arrow.DOWN, Arrow.LEFT, Arrow.RIGHT, Arrow.UP], "got 5"),
])
def test_4_keys_for_wrong_count_fails_naming_the_count(arrows, expected_fragment):
    result = keys_for(arrows)
    assert not is_successful(result)
    assert expected_fragment in result.failure()


def test_4_keys_for_spinning_arrow_fails_naming_its_index():
    result = keys_for([Arrow.UP, Arrow.DOWN, Arrow.SPINNING, Arrow.RIGHT])
    assert not is_successful(result)
    assert "arrow 2" in result.failure()
    assert "spinning" in result.failure()


def test_5_keys_for_never_raises_on_a_non_arrow_value():
    result = keys_for([Arrow.UP, Arrow.DOWN, Arrow.LEFT, 7])  # pyright: ignore[reportArgumentType]
    assert not is_successful(result)
    assert "arrow 3" in result.failure()


def test_6_order_left_to_right_sorts_by_x1_then_x2_then_cls_without_mutating():
    right_most = _box(Arrow.RIGHT, x1=30.0, x2=40.0)
    tie_wide = _box(Arrow.DOWN, x1=10.0, x2=25.0)
    tie_narrow = _box(Arrow.UP, x1=10.0, x2=18.0)
    tie_same_x2_a = _box(Arrow.RIGHT, x1=20.0, x2=28.0)
    tie_same_x2_b = _box(Arrow.LEFT, x1=20.0, x2=28.0)
    boxes = [right_most, tie_wide, tie_narrow, tie_same_x2_a, tie_same_x2_b]
    snapshot = list(boxes)

    ordered = order_left_to_right(boxes)

    assert ordered == (tie_narrow, tie_wide, tie_same_x2_b, tie_same_x2_a, right_most)
    assert boxes == snapshot
    assert order_left_to_right([]) == ()


def test_6_order_x1_outranks_x2():
    # x1 order and x2 order disagree: only the x1-first key puts `wide_left` before `narrow_right`.
    wide_left = _box(Arrow.UP, x1=10.0, x2=50.0)
    narrow_right = _box(Arrow.DOWN, x1=20.0, x2=30.0)

    assert order_left_to_right([narrow_right, wide_left]) == (wide_left, narrow_right)


def test_6_order_x2_outranks_cls_when_x1_ties():
    # Same x1; the narrower box has the higher cls, so only x2-before-cls puts it first.
    narrow_high_cls = _box(Arrow.RIGHT, x1=10.0, x2=15.0)
    wide_low_cls = _box(Arrow.UP, x1=10.0, x2=20.0)

    assert order_left_to_right([wide_low_cls, narrow_high_cls]) == (narrow_high_cls, wide_low_cls)


def test_6_order_cls_breaks_a_tie_on_x1_and_x2():
    high = _box(Arrow.RIGHT, x1=10.0, x2=20.0)
    low = _box(Arrow.UP, x1=10.0, x2=20.0)

    assert order_left_to_right([high, low]) == (low, high)


@pytest.mark.parametrize("raw", [0, 1, 2, 3, 4, 7])
def test_5_to_key_rejects_a_raw_int_class_id(raw):
    # Callers pass Arrow(i); a bare int, even a valid class id, is a Failure and never a key.
    result = to_key(raw)  # type: ignore[arg-type]
    assert not is_successful(result)
    assert "not an Arrow" in result.failure()


def test_5_keys_for_rejects_raw_int_class_ids():
    result = keys_for([0, 1, 2, 3])  # type: ignore[list-item]
    assert not is_successful(result)
    assert "arrow 0" in result.failure()
    assert "not an Arrow" in result.failure()


@pytest.mark.parametrize("not_a_sequence", [None, 5])
def test_5_keys_for_never_raises_on_a_non_iterable(not_a_sequence):
    result = keys_for(not_a_sequence)  # type: ignore[arg-type]
    assert not is_successful(result)
    assert "sequence" in result.failure()


def test_7_arrow_box_and_panel_read_are_frozen():
    box = _box(Arrow.UP, x1=0.0, x2=5.0)
    with pytest.raises(dataclasses.FrozenInstanceError):
        box.conf = 0.1  # type: ignore[misc]
    panel = PanelRead(panel_xyxy=(0, 0, 10, 10), arrows=(box,), t_ns=1)
    with pytest.raises(dataclasses.FrozenInstanceError):
        panel.t_ns = 2  # type: ignore[misc]


@pytest.mark.slow
def test_8_importing_arrows_never_imports_ultralytics_torch_or_src_vision():
    code = (
        "import sys; sys.path.insert(0, '.')\n"
        "import src.rune_solver.arrows\n"
        "print(any(m in sys.modules for m in ('ultralytics', 'torch', 'src.vision')))\n")
    done = subprocess.run([sys.executable, "-I", "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "False"
