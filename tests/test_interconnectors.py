"""Subsea power cables and interconnectors (owner, 2026-11-30): own project type, landfall and cable-protection clues,
and the false positives to keep out (telecom cables, pipelines, road "interconnects", onshore converter stations)."""
from mpf.config import load_scoring
from mpf.score import score_text

R = load_scoring()


def types(text):
    return set(score_text(text, R)["facts"]["types"])


def clues(text):
    return set(score_text(text, R)["facts"]["habitat_clues"])


def test_interconnector_needs_a_power_word_in_the_sentence():
    assert "subsea_cable" in types("AQUIND Interconnector with a nominal net capacity of 2000MW between Great Britain and France.")
    assert "subsea_cable" in types("LionLink is a proposed electricity link between Great Britain and the Netherlands.")
    assert "subsea_cable" in types("The interconnector would use subsea HVDC cables.")
    assert "subsea_cable" not in types("The Kingston Bridge interconnector carries traffic over the river.")
    assert "subsea_cable" not in types("A new road interconnect will link the harbour road to the bypass.")
    assert "subsea_cable" not in types("The gas interconnector pipeline crosses the sea to Ireland.")


def test_interconnectors_are_not_labelled_offshore_wind():
    t = types("The applicant proposes a 1.4 GW HVDC interconnector with two subsea cables across the North Sea.")
    assert "subsea_cable" in t and "offshore_wind" not in t


def test_hvdc_counts_only_near_the_sea():
    assert "subsea_cable" in types("Two HVDC cables would be laid on the seabed.")
    assert "subsea_cable" not in types("A new HVDC converter station with underground onshore cables to the substation.")


def test_telecom_cables_do_not_count():
    text = ("A new fibre optic submarine telecommunications cable will land at the beach. Concrete mattresses "
            "protect the cable at crossings, and it comes ashore by horizontal directional drilling under the foreshore.")
    assert "subsea_cable" not in types(text)
    assert not clues(text) & {"cable_protection", "cable_landfall"}


def test_drilling_and_corridors_count_only_with_a_landfall_beach_foreshore_or_seabed():
    assert "cable_landfall" in clues("The export cables come ashore by horizontal directional drilling beneath the beach.")
    assert "cable_landfall" in clues("The cable corridor crosses the foreshore to the landfall.")
    alberta = ("The company proposes to install a natural gas pipeline under the North Saskatchewan River by horizontal "
               "directional drilling. The pipeline follows an existing cable corridor across farmland.")
    assert "cable_landfall" not in clues(alberta)


def test_cable_protection_words_score_in_cable_notices_only():
    assert "cable_protection" in clues("Concrete mattresses will protect the subsea cable where it crosses pipelines.")
    assert "cable_protection" in clues("Rock placement will be used for crossing protection of the export cables.")
    # A wharf with a rock mattress and no cable is scour protection, not cable protection.
    wharf = "A new rock mattress and scour protection will be installed around the wharf."
    assert "cable_protection" not in clues(wharf) and "scour_protection" in clues(wharf)


def test_carbon_capture_with_a_backup_cable_is_not_a_cable_project():
    text = ("Carbon capture and storage project with a CO2 pipeline to the storage formation. To provide redundancy, a "
            "back-up cable may also be installed through the shore crossing and within the harbour.")
    assert "subsea_cable" not in types(text)
    assert not clues(text) & {"cable_protection", "cable_landfall"}
