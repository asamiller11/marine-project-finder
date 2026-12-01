"""Sorting v3 (owner, 2026-11-28): marine gate, caps, floors, stage words, sizes, floating wind, components, golden set."""
from mpf import golden, winnability
from mpf.assess import caps, floor_reason, marine_gate
from mpf.config import load_scoring
from mpf.profiles import ProfileScorer, split_components
from mpf.score import score_text, size_in_context

R = load_scoring()
A = R["assessment"]
TIERS = {"strong_min": 60, "possible_min": 35, "weak_min": 20}


def test_st_lawrence_upstream_of_trois_rivieres_fails_the_gate_and_becancour_passes():
    sorel = {"title": "Projet de terminal portuaire à Sorel-Tracy", "province": "Quebec", "full_text": "Quai sur le fleuve."}
    becancour = {"title": "Prolongement des postes à quai au port de Bécancour", "province": "Quebec", "full_text": "Quai."}
    assert "tidal limit" in marine_gate(sorel, R)
    assert marine_gate(becancour, R) is None


def test_inland_town_named_cove_is_not_a_marine_setting():
    text = ("The project will place rip rap on the repaired levee embankments, benefiting all residents of the "
            "City of Orange Cove by ensuring continued operation of the wastewater treatment plant.")
    s = score_text(text, R)
    assert s["facts"]["marine_context"] is None and s["score"] <= R["caps"]["no_marine_context_max"]


def test_survey_only_title_caps_at_weak_but_a_structure_title_does_not():
    assert ("weak", "surveys or test drilling only, nothing built yet") in caps(
        {"title": "Offshore Wind Farm Geophysical and Geotechnical Investigations", "full_text": ""}, set(), A)
    assert not caps({"title": "Breakwater construction and geotechnical investigation", "full_text": ""}, set(), A)


def test_retroactive_and_cables_only_cap_at_possible():
    after = {"title": "Revetment", "full_text": "Application for after-the-fact approval of a rock revetment."}
    assert [t for t, _ in caps(after, {"armour_riprap"}, A)] == ["possible"]
    cables = {"title": "Export cables", "full_text": "If cables cannot be buried, rock armouring will be installed."}
    assert [t for t, _ in caps(cables, set(), A)] == ["possible"]
    # With wind foundations in the same notice, the cable wording does not cap it.
    assert not caps(cables, {"wind_farm", "scour_protection"}, A)


def test_cable_notices_naming_protection_or_landfall_are_not_capped():
    """Owner, 2026-11-30: cable protection, mattresses, rock placement or landfall works lift the cables-only caps;
    plain cable laying stays at Possible or below."""
    cables = {"title": "Export cables", "full_text": "If cables cannot be buried, rock armouring will be installed."}
    assert not caps(cables, {"cable_protection"}, A)
    assert not caps(cables, {"cable_landfall"}, A)
    plain = {"title": "Subsea power cable", "full_text": "A 33 kV subsea power cable will be laid and buried."}
    assert [t for t, _ in caps(plain, {"subsea_cable"}, A)] == ["possible"]
    assert not caps(plain, {"subsea_cable", "cable_protection"}, A)
    assert not caps(plain, {"subsea_cable", "cable_landfall"}, A)
    assert not caps(plain, {"subsea_cable", "breakwater_jetty"}, A)


def test_change_to_an_approved_project_caps_at_possible():
    row = {"title": "Monopile Variation Application", "full_text": "Scottish Ministers granted consent in July 2025."}
    assert [t for t, _ in caps(row, set(), A)] == ["possible"]


def test_floors_for_wind_foundations_breakwaters_and_new_berths():
    assert floor_reason({"full_text": ""}, {"wind_farm", "wind_fixed"}, A).startswith("offshore wind")
    assert floor_reason({"full_text": ""}, {"wind_floating"}, A) is None
    assert floor_reason({"full_text": ""}, {"breakwater_jetty"}, A) == "a breakwater or jetty"
    assert floor_reason({"full_text": "Construction of a second berth.", "title": ""}, {"wharf_dock"}, A) == "a new quay or berth"
    assert floor_reason({"full_text": "Prolongement des postes à quai.", "title": ""}, {"wharf_dock"}, A) is None


def test_under_construction_counts_only_for_this_project():
    other = "Tier 1: projects that are already operating, under construction, consented or awaiting decision."
    assert not winnability._UNDER_CONSTRUCTION_TEXT.search(other)
    for text in ("The proponent is building the export facility.", "The main contract has been awarded.",
                 "The contractor has been appointed.", "Construction has commenced on the terminal."):
        assert winnability._UNDER_CONSTRUCTION_TEXT.search(text), text


def test_tank_volumes_and_depths_are_not_sizes_of_the_works():
    sc = R["size_context"]
    tank = {"kind": "volume_m3", "matched": "578,000 cubic metres", "quote": ""}
    assert not size_in_context(tank, sc, "store up to a combined total of 578,000 cubic metres of liquid petroleum gas")
    rock = {"kind": "volume_m3", "matched": "45,000 m³", "quote": ""}
    assert size_in_context(rock, sc, "placement of 45,000 m³ of armour stone along the breakwater")
    ft = {"kind": "length_m", "matched": "2,000 ft", "quote": "expansion of an approximately 2,000 ft."}
    assert size_in_context(ft, sc, "expansion of an approximately 2,000 ft. long rock revetment")
    marsh = {"kind": "area_m2", "matched": "3.87 acres", "quote": ""}
    assert size_in_context(marsh, sc, "will impact approximately 3.87 acres of salt marsh habitat")


def test_floating_wind_needs_floating_foundations_and_no_fixed_ones():
    P = ProfileScorer(R)
    hs = P.profiles["hard-structure"]["rules"]
    target = ("The strategy aims for 50 GW of offshore wind including 5 GW of floating offshore wind. "
              "Berwick Bank Wind Farm will now use monopile foundations.")
    s = score_text(target, hs, negated=P.negated, size_ok=P.size_ok)
    assert "wind_floating" not in s["facts"]["types"] and "wind_fixed" in s["facts"]["habitat_clues"]


def test_separate_referral_drops_wind_points_and_onshore_sentences_are_left_out():
    conf = R["profiles"]["hard-structure"]["components"]
    text = ("The turbines and foundations are covered by a separate referral. Export cables would be buried in the seabed. "
            "The onshore substation and access road would be built on farmland.")
    kept, other, notes = split_components(text, conf)
    assert other and "substation" not in kept and "seabed" in kept and len(notes) == 2


def test_golden_rules():
    assert golden.ok("listed", "weak") and not golden.ok("listed", "exclude")
    assert golden.ok("weak_or_off", "exclude") and not golden.ok("strong", "possible")
    rows = golden.load()
    assert rows and all(r["expected"] in golden.EXPECTED for r in rows)
    assert all(r["note"] for r in rows)


def test_golden_file_is_well_formed():
    """review/golden.csv: every row has a key, a known rating and a note, and no check appears twice."""
    rows = golden.load(golden.ROOT / "review/golden.csv")
    assert len(rows) >= 44
    seen = set()
    for r in rows:
        assert r["key"] and r["note"], r
        assert r["expected"] in golden.EXPECTED, r
        assert (r["key"], r["profile"]) not in seen, r["key"]
        seen.add((r["key"], r["profile"]))
    sorel = next(r for r in rows if r["key"] == "qc_ree:3211-04-070")
    assert sorel["expected"] == "exclude"        # owner, 2026-11-28: projects failing the marine gate stay off


def test_golden_baseline_matches_known_ratings():
    base = golden.load_baseline(golden.ROOT / "review/golden_baseline.json")
    assert base and all(v in golden.RATINGS for v in base.values() if isinstance(v, str))


def test_survey_cap_reads_the_first_paragraph_not_the_whole_notice():
    """Owner, 2026-11-28: survey wording counts in the title or the first paragraph (500 characters at most)."""
    from mpf import assess
    conf = {"survey_title": r"\b(geophysical|geotechnical|site investigations?|surveys?)\b",
            "survey_title_structure": r"\b(breakwater|wharf|construction)\b"}
    lead_survey = {"title": "Bunbury Offshore Wind Project",
                   "full_text": "Bunbury Offshore Wind Project. Geophysical and geotechnical site investigations are "
                                "required.\nLater the wind farm construction will need consent."}
    assert ("weak", "surveys or test drilling only, nothing built yet") in assess.caps(lead_survey, set(), conf)
    later = {"title": "Harbour works", "full_text": "Harbour works\nDredging of the inner harbour.\n" + "x " * 400
             + "A geophysical survey was done in 2019."}
    assert not assess.caps(later, set(), conf)
    built = {"title": "Geotechnical survey and breakwater", "full_text": ""}
    assert not assess.caps(built, set(), conf)


def test_additional_berths_plural_is_a_floor():
    import re
    from mpf.config import load_scoring
    pat = load_scoring()["assessment"]["floors"]["new_berth"]
    assert re.search(pat, "construction of a new marine lift and additional berths", re.I)
    assert re.search(pat, "an additional berth", re.I)


def test_louisiana_titles_naming_pier_bulkhead_shoreline_or_dredging_list_at_weak_at_least():
    # Owner, 2026-11-30: Louisiana list titles are short, so they score low. Named works list at Weak at least.
    from mpf.assess import source_floor
    conf = A
    tiers = {"strong_min": 57, "possible_min": 35, "weak_min": 20}

    def rec(score):
        return {"score": score, "tier": "notrel", "profiles": {"hard-structure": {"score": 12, "tier": "notrel"}}}

    for title, hs in [("Lower Lafitte Playground Pier Repairs", True), ("11406 LA-14 Pier and Bulkhead Additions", True),
                      ("Laketown Shoreline Protection", True), ("Bayou St. Vincent Dredging", False)]:
        r = rec(12)
        source_floor(r, {"source": "la_coastal", "title": title}, conf, tiers, [])
        assert (r["score"], r["tier"]) == (20, "weak"), title
        assert (r["profiles"]["hard-structure"]["tier"] == "weak") is hs, title
    # Not named, another source, a higher score, or withdrawn: unchanged.
    for row, start in [({"source": "la_coastal", "title": "Amite River Sediment Removal Project"}, 0),
                       ({"source": "ceqanet", "title": "Marina Pier Repairs"}, 5),
                       ({"source": "la_coastal", "title": "Dulac Fishing Pier", "stage": "withdrawn"}, 15)]:
        r = rec(start)
        source_floor(r, row, conf, tiers, [])
        assert r["tier"] == "notrel" and r["score"] == start, row
    r = rec(40)
    r["tier"] = "possible"
    source_floor(r, {"source": "la_coastal", "title": "Bayou St. Vincent Dredging"}, conf, tiers, [])
    assert (r["score"], r["tier"]) == (40, "possible")
