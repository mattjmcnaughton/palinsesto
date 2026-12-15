from datetime import UTC, datetime

from palinsesto.domains import spotify_budget as budget

NOW = datetime(2026, 12, 15, 10, 30, tzinfo=UTC)


def test_hours_older_than_a_day_stop_counting():
    spent = {"2026-12-14T10": 50, "2026-12-14T11": 7, "2026-12-15T10": 3}
    assert budget.used(spent, NOW) == 10
    assert budget.charged(spent, NOW) == {"2026-12-14T11": 7, "2026-12-15T10": 4}


def test_a_full_budget_frees_when_enough_old_hours_age_out():
    # 300 used: the 02:00 hour must age out (at 02:00 tomorrow) before one
    # more fits under 296; the 01:00 hour alone is not enough.
    spent = {"2026-12-15T01": 2, "2026-12-15T02": 200, "2026-12-15T09": 98}
    assert budget.frees_in(spent, NOW, 301) == 0
    wait = budget.frees_in(spent, NOW, 296)
    assert wait == (datetime(2026, 12, 16, 2, tzinfo=UTC) - NOW).total_seconds()


def test_the_owner_keeps_a_reserve_background_jobs_cannot_spend():
    assert budget.limit(background=True) + budget.OWNER_RESERVE == budget.limit(
        background=False
    )
    assert budget.limit(background=False) < 700
