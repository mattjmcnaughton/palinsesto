from datetime import UTC, datetime

from palinsesto.domains import spotify_budget as budget

NOW = datetime(2026, 12, 15, 10, 30, tzinfo=UTC)


def test_hours_older_than_a_day_stop_counting():
    spent = {
        "automated": {"2026-12-14T10": 50, "2026-12-14T11": 7, "2026-12-15T10": 3},
        "manual": {"2026-12-14T09": 4, "2026-12-15T09": 2},
    }
    assert budget.used(spent, True, NOW) == 10
    assert budget.used(spent, False, NOW) == 2
    assert budget.charged(spent, True, NOW) == {
        "automated": {"2026-12-14T11": 7, "2026-12-15T10": 4},
        "manual": {"2026-12-15T09": 2},
    }


def test_the_caps_never_share():
    # Automated work at its cap leaves every manual request, and the reverse.
    hour = "2026-12-15T09"
    full = {"automated": {hour: budget.AUTOMATED}, "manual": {hour: budget.MANUAL}}
    assert budget.frees_in({"automated": full["automated"]}, False, NOW) == 0
    assert budget.frees_in({"manual": full["manual"]}, True, NOW) == 0
    assert budget.frees_in(full, True, NOW) > 0
    assert budget.frees_in(full, False, NOW) > 0
    assert budget.AUTOMATED + budget.MANUAL < 700


def test_a_full_cap_frees_when_enough_old_hours_age_out():
    # 301 automated: the 02:00 hour must age out (at 02:00 tomorrow) before
    # one more fits under 300; the 01:00 hour alone is not enough.
    hours = {"2026-12-15T01": 1, "2026-12-15T02": 200, "2026-12-15T09": 100}
    wait = budget.frees_in({"automated": hours}, True, NOW)
    assert wait == (datetime(2026, 12, 16, 2, tzinfo=UTC) - NOW).total_seconds()
    hours["2026-12-15T09"] = 98
    assert budget.frees_in({"automated": hours}, True, NOW) == 0


def test_counts_stored_before_the_split_count_in_neither_cap():
    spent = {"2026-12-15T09": 399}
    assert budget.used(spent, True, NOW) == budget.used(spent, False, NOW) == 0
    assert budget.charged(spent, False, NOW) == {
        "automated": {},
        "manual": {"2026-12-15T10": 1},
    }
