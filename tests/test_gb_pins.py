"""England and Wales, Planning Inspectorate major projects (owner, 2026-11-30)."""
from datetime import date

from mpf.sources.gb_pins import CREDIT, GBPINSSource, keep, parse_csv

HEAD = ('"Project reference","Project name","Applicant name","Application type","Region","Location",'
        '"Grid reference - Easting","Grid reference - Northing:","GPS co-ordinates","Stage","Description",'
        '"Anticipated submission period","Date of application","Date application accepted","Date Examination started",'
        '"Examining Authority\'s anticipated close of examination","Date Examination closed","Date of recommendation",'
        '"Date of decision","Date withdrawn"\n')
CSV = HEAD + (
    '"EN0210009","Tarchon Interconnector Project","Tarchon Energy","EN02 - Electric Lines","Eastern","Landfall near '
    'Bawdsey",,,"\'1.40, 52.0","Pre-application","A subsea HVDC interconnector between Great Britain and Germany.",'
    '"2027",,,,"",,,,\n'
    '"EN010999","Inland Solar Farm","Sun Ltd","EN01 - Generating Stations","East Midlands","Farmland",,,"",'
    '"Pre-application","A solar farm on farmland.","2027",,,,"",,,,\n'
    '"EN020099","Old Offshore Link","Old Ltd","EN02 - Electric Lines","Wales","Offshore",,,"","Post-decision",'
    '"An offshore cable.",,2015-01-01,,,"",,,2016-05-01,\n'
    '"EN020098","Withdrawn Offshore Link","W Ltd","EN02 - Electric Lines","Eastern","Offshore",,,"","Withdrawn",'
    '"An offshore cable.",,,,,"",,,,2024-01-01\n')


def test_keeps_open_marine_projects_only():
    rows = parse_csv(CSV)
    kept = [r["Project reference"] for r in rows if keep(r, date(2026, 11, 30))]
    assert kept == ["EN0210009"]          # not inland solar, not decided ten years ago, not withdrawn


def test_card_has_link_credit_no_quotes_and_major_projects_note():
    row = parse_csv(CSV)[0]
    it = GBPINSSource.make_item(GBPINSSource.__new__(GBPINSSource), row)
    assert it.url.endswith("/projects/EN0210009") and it.country == "GB" and it.province == "England"
    assert it.extra["quotes"] is False and it.extra["credit"] == CREDIT and it.extra["major_projects_only"]
    assert it.lat == 52.0 and it.lon == 1.40
    assert "pre-application" in it.status_raw
