from datetime import date

from palinsesto.domains.show_sheet import DESCRIPTION_LIMIT, Slot, day_story, week_story


def test_week_story_tells_the_week_in_air_order():
    slots = [
        Slot("Night Ferry", "Saltmarsh", "unsorted", 2400, "first"),
        Slot("Low Orbit", "Kite Hill", "reggae", 1800, "gold"),
        Slot("Brass Weather", "Ada Vane, Tom Ro", "jazz", 3000, "current"),
        Slot("Tidal Lamps", "Pier", "jazz", 600, "manual"),
    ]
    # The week crosses a month, and the brief has no full stop.
    story = week_story(date(2026, 12, 28), slots, " long drives,\nnothing after 1990 ")
    assert story == (
        "Week 53, 28 Dec–3 Jan. Long drives, nothing after 1990. "
        "4 whole albums, 2 h 10 min, from Night Ferry by Saltmarsh to "
        "Tidal Lamps by Pier. Genres: Jazz, Reggae. "
        "1 Current, 1 First play, 1 Gold. Programmed in Palinsesto."
    )


def test_week_story_drops_detail_before_the_brief_to_fit_spotify():
    long = "A" * 120
    slots = [Slot(long, long, "jazz", 3600, "gold"), Slot(long, long, "dub", 60)]
    story = week_story(date(2026, 12, 14), slots, "B" * 200)
    assert story == (
        f"Week 51, 14–20 Dec. {'B' * 200}. 2 whole albums, 1 h 01 min. "
        "Programmed in Palinsesto."
    )
    assert len(story) <= DESCRIPTION_LIMIT


def test_day_story_names_a_single_album():
    story = day_story(date(2026, 12, 14), [Slot("Low Orbit", "", "reggae", 2700)])
    assert story == (
        "Monday 14 Dec. 1 whole album, 45 min: Low Orbit. Genres: Reggae. "
        "Programmed in Palinsesto."
    )
