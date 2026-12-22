"""Tests for src.rune_solver.rune_book (DES-B5b unit V1): which sighting of the watch is the same rune.

The sightings are built by hand: the watch gives a new number after three absent looks or for a new place, and the
book says whether that new number is a rune it knows.
"""
from src.rune_solver.rune_book import SAME_RUNE_PX, SAME_RUNE_S, RuneBook, RuneEntry
from src.rune_solver.watch import RuneSighting

NS = 1_000_000_000
ANSWER = (("UP", "LEFT", "DOWN", "UP"), ("UP", "LEFT", "DOWN", "UP"))
PLACE = (81, 12)


def _sighting(rune, pos, first_s, last_s=None, present=True) -> RuneSighting:
    last_s = first_s if last_s is None else last_s
    return RuneSighting(rune, pos, round(first_s * NS), round(last_s * NS), present, 0 if present else 1, None)


def test_the_two_limits():
    assert (SAME_RUNE_PX, SAME_RUNE_S) == (4, 600.0)


def test_a_first_sighting_is_a_new_entry():
    entry = RuneBook().see(_sighting(1, PLACE, 10, 12))
    assert entry == RuneEntry(1, PLACE, 10 * NS, 12 * NS)
    assert (entry.failed, entry.solved, entry.visits, entry.tries, entry.last_visit_end_ns,
            entry.last_outcome) == (frozenset(), None, 0, 0, None, None)


def test_a_known_number_keeps_its_entry_and_follows():
    book = RuneBook()
    entry = book.see(_sighting(1, PLACE, 10))
    assert book.see(_sighting(1, (83, 13), 10, 30)) is entry
    assert (entry.pos, entry.first_seen_ns, entry.last_seen_ns) == ((83, 13), 10 * NS, 30 * NS)


def test_same_place_new_number_is_the_same_rune():
    book = RuneBook()
    entry = book.see(_sighting(1, PLACE, 10, 50))
    entry.visits, entry.tries = 1, 4
    again = book.see(_sighting(2, (85, 8), 70))
    assert again is entry
    assert (again.rune, again.first_seen_ns, again.visits, again.tries) == (1, 10 * NS, 1, 4)
    assert (again.pos, again.last_seen_ns) == ((85, 8), 70 * NS)
    assert book.see(_sighting(2, (85, 8), 70, 80)) is entry


def test_5_px_away_is_another_rune():
    for pos in ((86, 12), (76, 12), (81, 17), (81, 7), (86, 17)):
        book = RuneBook()
        entry = book.see(_sighting(1, PLACE, 10, 50))
        other = book.see(_sighting(2, pos, 70))
        assert other is not entry, pos
        assert (other.rune, other.first_seen_ns) == (2, 70 * NS)


def test_same_place_after_15_minutes_is_new():
    book = RuneBook()
    entry = book.see(_sighting(1, PLACE, 10, 50))
    next_rune = book.see(_sighting(2, PLACE, 50 + 15 * 60))
    assert next_rune is not entry
    assert (next_rune.rune, next_rune.first_seen_ns) == (2, (50 + 15 * 60) * NS)


def test_the_10_minutes_count_from_the_last_sight_of_it():
    book = RuneBook()
    entry = book.see(_sighting(1, PLACE, 0, 1000))
    assert book.see(_sighting(2, PLACE, 1000 + SAME_RUNE_S - 1)) is entry
    book = RuneBook()
    entry = book.see(_sighting(1, PLACE, 0, 1000))
    assert book.see(_sighting(2, PLACE, 1000 + SAME_RUNE_S)) is not entry


def test_a_false_sighting_between_does_not_split_it():
    book = RuneBook()
    entry = book.see(_sighting(1, PLACE, 10, 50))
    false = book.see(_sighting(2, (40, 12), 90))
    assert false is not entry
    assert book.see(_sighting(3, (81, 13), 120)) is entry


def test_the_newest_rune_at_a_place_is_the_one_matched():
    book = RuneBook()
    old = book.see(_sighting(1, PLACE, 0, 10))
    new = book.see(_sighting(2, PLACE, 10 + SAME_RUNE_S))
    assert new is not old
    assert book.see(_sighting(3, PLACE, 10 + SAME_RUNE_S + 60)) is new


def test_seen_after_solved_makes_the_answer_failed():
    book = RuneBook()
    entry = book.see(_sighting(1, PLACE, 10, 55))
    entry.solved = (ANSWER, 60 * NS)
    assert book.see(_sighting(1, PLACE, 10, 63)) is entry
    assert (entry.failed, entry.solved) == (frozenset({ANSWER}), None)

    other = (("DOWN",) * 4, ("DOWN",) * 4)
    entry.solved = (other, 100 * NS)
    assert book.see(_sighting(2, PLACE, 110)) is entry  # seen again under a new number
    assert (entry.failed, entry.solved) == (frozenset({ANSWER, other}), None)


def test_seen_after_solved_without_an_answer_adds_nothing():
    """The arrows were cut off, so nothing is known to be wrong (B5a 2.2); the rune is still not solved."""
    book = RuneBook()
    entry = book.see(_sighting(1, PLACE, 10, 55))
    entry.solved = (None, 60 * NS)
    book.see(_sighting(1, PLACE, 10, 63))
    assert (entry.failed, entry.solved) == (frozenset(), None)


def test_an_old_look_after_solved_changes_nothing():
    """The watch's newest sighting of a solved rune is from before the end of the round."""
    book = RuneBook()
    entry = book.see(_sighting(1, PLACE, 10, 55))
    entry.solved = (ANSWER, 60 * NS)
    for last_s in (55, 60):
        assert book.see(_sighting(1, PLACE, 10, last_s, present=False)) is entry
        assert (entry.failed, entry.solved) == (frozenset(), (ANSWER, 60 * NS))


def test_between_two_known_runes_the_newest_is_matched():
    book = RuneBook()
    old = book.see(_sighting(1, PLACE, 10, 50))
    new = book.see(_sighting(2, (86, 12), 60, 70))
    assert new is not old
    assert book.see(_sighting(3, (84, 12), 90)) is new  # within 4 px of both


def test_a_known_number_keeps_its_entry_however_far_it_moved():
    """The watch follows a rune look by look; `see` may be asked only after several of them."""
    book = RuneBook()
    entry = book.see(_sighting(1, PLACE, 10))
    assert book.see(_sighting(1, (89, 12), 10, 30)) is entry
