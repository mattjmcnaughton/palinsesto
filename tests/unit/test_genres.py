"""MusicBrainz genre names folding into Palinsesto genres."""

import pytest

from palinsesto.domains.genres import family, genre_from, slug


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("roots reggae", "reggae"),
        ("dub", "reggae"),
        ("lovers rock", "reggae"),  # not rock: the head-word rule is wrong here
        ("dub techno", "electronic"),  # headed by techno, not dub
        ("garage rock", "rock"),
        ("jazz rap", "hiphop"),
        ("hip hop", "hiphop"),
        ("trip hop", "electronic"),
        ("spiritual jazz", "jazz"),
        ("synth-punk", "rock"),
        ("Neo Soul", "rnb"),
        ("afrobeat", "afrobeat"),  # the list grows
        ("city pop", "city-pop"),
        ("drum and bass", "electronic"),
        ("rock & roll", "rock-and-roll"),
    ],
)
def test_family(name, expected):
    assert family(name) == expected


def test_votes_add_up_within_a_family():
    # Mezzanine on MusicBrainz: trip hop 18 and electronic 11 are one family.
    voted = [("art rock", 1), ("downtempo", 4), ("electronic", 11), ("trip hop", 18)]
    assert genre_from(voted) == "electronic"
    # Three reggae subgenres outvote one larger jazz tag.
    assert genre_from([("jazz", 5), ("dub", 2), ("ska", 2), ("roots reggae", 2)]) == (
        "reggae"
    )


def test_a_tie_goes_to_the_most_voted_name():
    # jazz 2 + bebop 2 ties rock 4, and rock is the single most-voted name.
    assert genre_from([("jazz", 2), ("rock", 4), ("bebop", 2)]) == "rock"
    assert genre_from([("dub", 2), ("ambient", 2)]) == "reggae"


def test_no_votes_no_genre():
    assert genre_from([]) is None
    assert genre_from([("jazz", 0)]) is None
    assert genre_from([("!!!", 9)]) is None


def test_slugs_fit_the_album_genre_check():
    assert slug("Música Popular Brasileira") == "musica-popular-brasileira"
    assert slug("8-bit") is None  # must start with a letter
    assert slug("x" * 41) is None
