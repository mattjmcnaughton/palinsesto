"""Order checks and the order drafted without the Producer."""

from datetime import date

from palinsesto.domains import candidates as r
from palinsesto.domains import order as ordering


def album(id_, genre, artist=None, year=2000):
    return r.Album(id_, id_.title(), (artist or id_,), date(year, 1, 1), 2400, genre)


def check(order, opener=None, closer=None):
    return {c.id: (c.ok, c.value) for c in ordering.checks(order, opener, closer)}


def test_a_third_album_of_a_genre_in_a_row_trips_the_run_check():
    two = [album("a", "rock"), album("b", "jazz"), album("c", "jazz")]
    two.append(album("d", "rock"))
    assert check(two)["run"] == (True, "")
    three = [album("a", "rock"), *(album(x, "jazz") for x in "bcd"), album("e", "rock")]
    assert check(three)["run"] == (False, "Jazz, 2 to 4")


def test_unsorted_never_counts_toward_a_run_and_breaks_one():
    broken = [album("a", "jazz"), album("b", "jazz"), album("u", "unsorted")]
    broken.append(album("c", "jazz"))
    assert check(broken)["run"] == (True, "1 Unsorted")
    untagged = [album(x, "unsorted") for x in "abcd"]
    assert check(untagged)["run"] == (True, "4 Unsorted")


def test_opener_and_closer_checks_follow_their_pins():
    order = [album("a", "jazz"), album("b", "rock"), album("c", "folk")]
    assert check(order, "a", "c") == {
        "run": (True, ""),
        "opener": (True, "A"),
        "closer": (True, "C"),
    }
    moved = check(order, "b", "a")
    assert moved["opener"] == (False, "B at 2")
    assert moved["closer"] == (False, "A at 1")
    # A pin whose album left the order is no pin.
    assert check(order, "gone", None)["opener"] == (False, "Not set")
    assert ordering.checks([], "a", "b") == []


def test_the_rules_draft_keeps_pins_and_breaks_up_runs_and_artists():
    order = [
        album("j1", "jazz", "miles"),
        album("j2", "jazz", "miles"),
        album("j3", "jazz"),
        album("r1", "rock"),
        album("f1", "folk"),
        album("end", "ambient"),
    ]
    drafted = ordering.rules_draft(order, opener="j2", closer="j1")
    ids = [s.album_id for s in drafted]
    assert ids[0] == "j2"
    assert ids[-1] == "j1"
    assert sorted(ids) == sorted(a.id for a in order)
    by_id = {a.id: a for a in order}
    placed = [by_id[i] for i in ids]
    assert check(placed, "j2", "j1")["run"][0]
    assert drafted[0].segue is None
    assert all(s.segue and s.energy is None for s in drafted[1:])


def test_the_rules_draft_leaves_an_order_alone_when_nothing_can_improve():
    order = [album(x, "jazz") for x in "abcd"]
    assert [s.album_id for s in ordering.rules_draft(order, None, None)] == list("abcd")


def test_segues_say_what_changes():
    old = album("a", "jazz", year=1959)
    new = album("b", "electronic", year=1999)
    assert ordering.segue(old, new) == "Jazz into Electronic. Forward 40 years."
    assert ordering.segue(new, album("c", "electronic", year=1994)) == (
        "Stays in Electronic. Both from the 1990s."
    )
    assert ordering.segue(old, album("u", "unsorted", year=1965)).startswith(
        "Genre unknown"
    )


def test_the_rules_draft_moves_a_feature_as_one_unit_in_its_order():
    # Splitting the jazz Feature would fix the run, but a Feature stays whole.
    order = [
        album("j1", "jazz"),
        album("r1", "rock"),
        album("j2", "jazz"),
        album("j3", "jazz"),
        album("j4", "jazz"),
        album("f1", "folk"),
    ]
    feature = {"j4": "Blue Note hour", "j2": "Blue Note hour", "j3": "Blue Note hour"}
    ids = [a.id for a in ordering.rules_order(order, None, "j3", feature)]
    assert sorted(ids) == sorted(a.id for a in order)
    # The closer's Feature plays last, its albums in the order given.
    assert ids[-3:] == ["j2", "j3", "j4"]
    assert ids[:3] == ["j1", "r1", "f1"]
    units = ordering.units(order, feature)
    assert [[a.id for a in u] for u in units] == [
        ["j1"],
        ["r1"],
        ["j2", "j3", "j4"],
        ["f1"],
    ]
