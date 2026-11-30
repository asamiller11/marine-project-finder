"""Hudson, Gulf and Great Lakes rules, repair-in-kind and soft-habitat caps (owner, 2026-11-29)."""
from mpf import ai, ai_sort, assess
from mpf.config import load_scoring
from mpf.profiles import is_freshwater

SC = load_scoring()
FW, AS = SC["freshwater"], SC["assessment"]


def fresh(text, province="New York"):
    return is_freshwater({"full_text": text, "province": province}, FW)


def test_hudson_is_tidal_up_to_troy_and_fresh_above():
    assert not fresh("Bulkhead on the Hudson River at Troy, downstream of the Federal Dam.")
    assert not fresh("New revetment on the Hudson River at Yonkers.")
    assert fresh("Riverbank riprap on the upper Hudson River at Fort Edward.")
    assert fresh("Work on the Hudson River upstream of the Federal Dam at Troy.")


def test_great_lakes_stay_fresh_even_when_marine_is_said():
    assert fresh("Marina breakwater on Lake Erie; the marine contractor works from a barge.", "Ohio")
    assert not fresh("A tidal estuary pier near the Atlantic Ocean.", "Maine")


def test_tidal_gulf_lakes_and_bayous_are_marine():
    assert not fresh("New rock breakwater along Lake Pontchartrain at Mandeville.", "Louisiana")
    assert not fresh("A surge barrier between Calcasieu Lake and the Gulf.", "Louisiana")
    import re
    assert any(re.search(p, "a new bulkhead on Bayou Lafourche", re.I) for p in SC["marine_context"])


def caps(title, text, groups=()):
    return [t for t, _ in assess.caps({"title": title, "full_text": text}, set(groups), AS)]


def test_repair_in_kind_is_capped_at_possible_but_bigger_rebuilds_are_not():
    assert "possible" in caps("Wharf Reconstruction at Harbour Breton",
                              "Wharf Reconstruction at Harbour Breton\nThis will be a like-for-like replacement, "
                              "with the new wharf being constructed with similar dimensions.")
    assert "possible" in caps("Repair of the east breakwater", "Repair of the east breakwater\nRock is replaced.")
    assert "possible" not in caps("Reconstruction of Marginal Wharf", "Reconstruction of Marginal Wharf\n"
                                  "An enlarged replacement wharf and launchway.")
    assert "possible" not in caps("Raising of the COOP Wharf", "Raising of the COOP Wharf\nThe wharf must be "
                                  "reconstructed and raised.")


def test_soft_habitat_without_structure_is_never_strong():
    assert "possible" in caps("Marsh creation", "Marsh creation\nThe project will create intertidal marsh with "
                              "dredged sediment. No breakwater or rock is proposed.")
    assert "weak" in caps("Wetland Mitigation Bank", "Wetland Mitigation Bank\nReplanting bottomland hardwood on "
                          "farmland; mitigation credits will be sold.")
    assert not caps("Living shoreline", "Living shoreline\nMarsh creation behind an oyster reef living shoreline.")
    assert not caps("Marsh creation", "Marsh creation\nCreate marsh behind a new rock breakwater.",
                    groups=("breakwater_jetty",))


def test_ai_cannot_lift_above_a_rule_cap_and_owner_rating_wins():
    row = {"title": "Wharf Reconstruction", "full_text": "Like-for-like replacement of the wharf."}
    rec = {"id": "k1", "tier": "possible", "tier_label": "x", "assess": {"max_tier": "possible"},
           "profiles": {"hard-structure": {"tier": "possible", "score": 50}}}
    ans = {"k1": {"hash": ai.text_hash(ai_sort.notice_text(row)), "v": ai_sort.PROMPT_VERSION, "model": "m",
                  "answer": {"rating": "strong", "marine": "yes", "verified": True, "stage": "under review",
                             "reason": "r", "quote": "Like-for-like replacement of the wharf"}}}
    ai_sort.apply_saved(rec, row, ans, {})
    assert rec["profiles"]["hard-structure"]["tier"] == "possible"
    rec2 = {"id": "g1", "profiles": {"hard-structure": {"tier": "weak", "score": 30}}}
    ai_sort.apply_owner_rating(rec2, {"g1": "possible"}, {})
    assert rec2["profiles"]["hard-structure"]["tier"] == "possible"


def test_test_notices_never_reach_the_real_database():
    import sqlite3
    from mpf import golden
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE items (key TEXT PRIMARY KEY, source TEXT, item_id TEXT, url TEXT, title TEXT, "
                 "language TEXT, country TEXT, province TEXT, water_body TEXT, full_text TEXT, status_raw TEXT, "
                 "is_test_set INT, extra TEXT, first_seen TEXT, last_seen TEXT, raw_path TEXT)")
    n = golden.add_test_notices(conn)
    assert n >= 11
    assert all(t.startswith("TEST NOTICE") for (t,) in conn.execute("SELECT title FROM items"))


def test_golden_test_notices_file_is_well_formed():
    """review/golden_test_notices.yaml: every made-up notice has a test: key, a TEST NOTICE title and text."""
    import yaml
    from mpf import golden
    items = yaml.safe_load((golden.ROOT / "review/golden_test_notices.yaml").read_text(encoding="utf-8"))
    assert len(items) >= 11
    for it in items:
        assert it["key"].startswith("test:") and it["title"].startswith("TEST NOTICE") and len(it["text"]) > 80


def test_review_self_audit_and_duplicate_files_keep_their_columns():
    import csv
    import pytest
    from mpf import golden
    for name, first in (("review/self_audit.csv", "week"), ("review/duplicate_pairs.csv", "key_a"),
                        ("review/candidates_to_review.csv", "found")):
        path = golden.ROOT / name
        if not path.exists():
            pytest.skip("not run yet")
        with path.open(encoding="utf-8") as f:
            header = next(csv.reader(f))
        assert header[0] == first and header[-1] in ("your_call", "approve")


def test_owner_rating_can_set_the_full_list_too():
    # Gold Coast Oceanway (owner, 2026-11-29): Possible on hard-structure AND on the full list, even though a
    # profile would lift it to Strong. A plain value stays hard-structure only.
    ratings = {"g1": {"hard-structure": "possible", "all": "possible"}, "g2": "possible"}
    rec = {"id": "g1", "tier": "strong", "tier_label": "x", "score": 68, "tier_reason": "Best fit: Living shoreline",
           "profiles": {"hard-structure": {"tier": "weak", "score": 30}}}
    ai_sort.apply_owner_rating(rec, ratings, {})
    ai_sort.apply_owner_rating_all(rec, ratings, {})
    assert rec["profiles"]["hard-structure"]["tier"] == "possible" and rec["tier"] == "possible"
    assert 35 <= rec["score"] < 60 and "Owner's rating" in rec["tier_reason"]
    rec2 = {"id": "g2", "tier": "strong", "score": 70, "profiles": {"hard-structure": {"tier": "weak", "score": 30}}}
    ai_sort.apply_owner_rating_all(rec2, ratings, {})
    assert rec2["tier"] == "strong"
    from mpf.config import load_scoring
    real = load_scoring()["owner_ratings"]
    assert ai_sort.owner_rating_for(real, "au_epbc:2026-10673", "all") == "possible"
    assert ai_sort.owner_rating_for(real, "bc_eao:5f7229183f4bc0002165e839", "hard-structure") == "strong"


def test_public_coverage_note_names_hudson_and_gulf_and_what_is_not_covered():
    # Owner, 2026-11-30: New York (tidal Hudson) and Louisiana (Gulf) sources are on; the Great Lakes are not.
    from mpf import site
    for word in ("Hudson River (tidal", "Gulf (Louisiana)", "Great Lakes", "upstream freshwater", "not covered yet"):
        assert word in site.WHAT_WE_COVER
    assert "limited" not in site.WHAT_WE_COVER
