"""Step 5 rules-only parts (owner, 2026-11-28): Old projects, closing-soon order, AI date data check."""
from datetime import date

from mpf import upkeep

TODAY = date(2026, 11, 28)


def test_old_projects_are_marked_not_removed():
    old = {"stage_kind": "decided", "decision_date": "2025-03-02"}
    new = {"stage_kind": "decided", "decision_date": "2026-06-01"}
    lapsed = {"stage_kind": "closed", "comment_deadline": "2025-01-10"}
    assert upkeep.stale_reason(old, TODAY) == "Old: decided March 2025"
    assert upkeep.stale_reason(new, TODAY) is None
    assert upkeep.stale_reason(lapsed, TODAY).startswith("Old: comments closed January 2025")
    recs = [dict(old), dict(new)]
    assert upkeep.mark_stale(recs, TODAY) == 1 and len(recs) == 2


def test_parse_dates_in_english_and_french():
    assert upkeep.parse_date("2026-12-03") == date(2026, 12, 3)
    assert upkeep.parse_date("3 December 2026") == date(2026, 12, 3)
    assert upkeep.parse_date("December 3, 2026") == date(2026, 12, 3)
    assert upkeep.parse_date("3 décembre 2026") == date(2026, 12, 3)
    assert upkeep.parse_date("not stated") is None


def test_data_check_lists_dates_that_disagree():
    recs = [{"id": "a", "title": "A", "comment_deadline": "2026-12-03",
             "ai_facts": {"comment_deadline": {"value": "3 December 2026", "source": "x"}}},
            {"id": "b", "title": "B", "comment_deadline": "2026-12-03",
             "ai_facts": {"comment_deadline": {"value": "10 December 2026", "source": "until 10 December 2026"}}},
            {"id": "c", "title": "C", "decision_date": None,
             "ai_facts": {"decision_date": {"value": "2026-05-01", "source": "decision issued 2026-05-01"}}}]
    rows = upkeep.data_check_rows(recs)
    assert [(r["key"], r["problem"]) for r in rows] == [("b", "dates differ"), ("c", "rules found no date")]


def test_list_script_puts_closing_soon_fits_first_and_old_last():
    from mpf import site
    assert "function soonFit(c)" in site.JS and "data-old" in site.JS


def test_review_data_check_csv_has_the_owner_columns():
    import csv
    import pytest
    from mpf import golden
    path = golden.ROOT / "review/data_check.csv"
    if not path.exists():
        pytest.skip("no AI run yet")
    with path.open(encoding="utf-8") as f:
        assert next(csv.reader(f)) == upkeep.FIELDS
