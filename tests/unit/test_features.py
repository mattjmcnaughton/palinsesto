"""Features stay whole on the lineup."""

from palinsesto.domains import features as f

ORDER = ["a", "b", "c", "d", "e"]
# b and c are the "Blue Note, 1965" Feature.
FEATURE = {"b": "Blue Note, 1965", "c": "Blue Note, 1965"}


def test_a_new_order_gathers_a_feature_where_its_first_album_lands():
    assert f.keep_blocks(["c", "a", "d", "b", "e"], FEATURE) == [
        "c",
        "b",
        "a",
        "d",
        "e",
    ]
    assert f.keep_blocks(ORDER, {}) == ORDER


def test_moving_an_album_in_a_feature_moves_the_block_past_its_neighbour():
    # Down from the last album of the block: the block jumps below d.
    assert f.move(ORDER, FEATURE, "c", 3) == ["a", "d", "b", "c", "e"]
    # Up from the first album: the block jumps above a.
    assert f.move(ORDER, FEATURE, "b", 0) == ["b", "c", "a", "d", "e"]
    # Inside the block: an ordinary swap.
    assert f.move(ORDER, FEATURE, "b", 2) == ["a", "c", "b", "d", "e"]
    # Another album moving into the block's place lands beside it, not inside.
    assert f.move(ORDER, FEATURE, "d", 1) == ["a", "d", "b", "c", "e"]
    assert f.move(ORDER, FEATURE, "e", 2) == ["a", "b", "c", "e", "d"]


def test_a_feature_with_one_album_left_is_an_orphan():
    assert f.orphans({"b": "X", "c": None, "d": "Y", "e": "Y"}) == ["b"]
