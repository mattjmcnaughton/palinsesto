"""Order checks and the order drafted without the Maestro."""

from datetime import date

from palinsesto.domains import candidates as r
from palinsesto.domains import order as ordering


def album(id_, genre, artist=None, year=2000):
    return r.Album(id_, id_.title(), (artist or id_,), date(year, 1, 1), 2400, genre)


def check(order):
    return {c.id: (c.ok, c.value) for c in ordering.checks(order)}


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


def test_pinned_albums_go_back_to_their_places_and_the_last_stays_last():
    before = list("abcdef")
    spot = ordering.spots(before, {"b", "f"})
    assert spot == {"b": 1, "f": -1}
    # A shorter or longer lineup: b keeps its index, f stays last, the rest
    # keep their order around them.
    assert ordering.place(list("fxyb"), spot) == list("xbyf")
    assert ordering.place(list("bfvwxyz"), spot) == list("vbwxyzf")
    # A pin whose album left is ignored; two pins wanting one place share it out.
    assert ordering.place(list("xy"), {"gone": 0}) == ["x", "y"]
    assert ordering.place(list("pqx"), {"p": 0, "q": 0}) == list("pqx")
    assert ordering.checks([]) == []


def test_the_rules_draft_keeps_pins_and_breaks_up_runs_and_artists():
    order = [
        album("j1", "jazz", "miles"),
        album("j2", "jazz", "miles"),
        album("j3", "jazz"),
        album("r1", "rock"),
        album("f1", "folk"),
        album("end", "ambient"),
    ]
    # j2 pinned third and j3 pinned last stay there.
    spot = {"j2": 2, "j3": -1}
    drafted = ordering.rules_draft(order, spot)
    ids = [s.album_id for s in drafted]
    assert (ids[2], ids[-1]) == ("j2", "j3")
    assert sorted(ids) == sorted(a.id for a in order)
    by_id = {a.id: a for a in order}
    placed = [by_id[i] for i in ids]
    assert check(placed)["run"][0]
    assert drafted[0].segue is None
    assert all(s.segue and s.energy is None for s in drafted[1:])


def test_the_rules_draft_leaves_an_order_alone_when_nothing_can_improve():
    order = [album(x, "jazz") for x in "abcd"]
    assert [s.album_id for s in ordering.rules_draft(order)] == list("abcd")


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
    ids = [a.id for a in ordering.rules_order(order, None, feature)]
    assert sorted(ids) == sorted(a.id for a in order)
    # The Feature plays together, its albums in the order given.
    at = ids.index("j2")
    assert ids[at : at + 3] == ["j2", "j3", "j4"]
    units = ordering.units(order, feature)
    assert [[a.id for a in u] for u in units] == [
        ["j1"],
        ["r1"],
        ["j2", "j3", "j4"],
        ["f1"],
    ]
