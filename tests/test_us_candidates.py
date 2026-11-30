"""New York and Gulf candidate sources (owner, 2026-11-29): ny_dos and la_coastal, OFF by default.

The pages below are small made-up copies of each site's layout (no real private person's name is kept in the repo).
"""
from mpf.config import load_settings
from mpf.sources import CHECK_URLS, LIVE_SOURCES, SOURCES
from mpf.sources import la_coastal, ny_dos

LA_PAGE = """<html><body>
<div class="clps"><button class="clps-trigger chevron">Coastal Use Permit</button><div class="clps-body">
<p><strong><a href="https://sonlite.example/ords/f?p=1:P20260001">P20260001</a>, </strong>Example Parish Government,
<a href="https://sonlite.dnr.state.la.us/dnrservices/redirectUrl.jsp?dID=1">Lakefront Shoreline Protection</a>,
<strong>Jefferson Parish</strong>, Notice Date <strong>11/03/2026</strong>, <a href="x">submit comments</a> until <strong>11/28/2026</strong>.</p>
<p><a href="https://sonlite.example/2"><strong>P20260002</strong></a><strong>, </strong>Mr. Alex Sample,
<a href="https://sonlite.dnr.state.la.us/dnrservices/redirectUrl.jsp?dID=2">Sample Boat House</a>, <strong>Calcasieu Parish</strong>,
Notice Date <strong>11/11/2026</strong>, submit comments until <strong>12/06/2026</strong>.</p>
<p><a href="https://sonlite.example/3">P20260003</a>, Example Oil &amp; Gas, LLC, <a href="https://sonlite.dnr.state.la.us/dnrservices/redirectUrl.jsp?dID=3">SL 123 No. 1 Well Flowline Removal</a>,
<strong>Saint Bernard Parish</strong>, Notice Date <strong>11/07/2026</strong>, submit comments until <strong>12/02/2026</strong>.</p>
<p><a href="https://sonlite.example/4">P20260004</a>, Example Landfill, LLC, Borrow Pit Restoration, Cameron Parish, Notice Date 11/12/2026, submit comments until 12/07/2026.</p>
</div></div>
<div class="clps"><button class="clps-trigger chevron">Public Hearings</button><div class="clps-body"><p>None</p></div></div>
</body></html>"""

NY_PAGE = """<html><body>
<section><h2>Overview</h2><p>Public Notice – F-2026-9999 should not be read from here.</p></section>
<section><h2>Consistency Review</h2><div>
<p><strong><u>Public Notice – F-2026-0001</u></strong></p><p><strong><u>Date of Issuance – November 18, 2026</u></strong></p>
<p>In F-2026-0001, Incorporated Village of Example c/o Jane Q. Sample, is proposing to remove and reconstruct 525 linear
feet of bulkhead in-place and 18” higher. Located at the harbor, Town of Hempstead, Nassau County.</p>
<p>The applicant’s consistency certification and supporting information are available for review at: https://dos.ny.gov/f-2026-0001</p>
<p>comments, in writing, no later than 4:30 p.m., 30 days from the date of publication of this notice, or December 18, 2026.</p>
<p><strong><u>Public Notice – F-2026-0002</u></strong></p><p><strong><u>Date of Issuance – November 4, 2026</u></strong></p>
<p>In F-2026-0002, Alex Sample is proposing to install a 4-foot by 100-foot pier. The proposed project is for the owner’s
property at 1 Example Lane, Town of Southampton, Suffolk County.</p>
<p>The applicant’s consistency certification and supporting information are available.</p>
</div></section></body></html>"""


class _Client:
    def __init__(self, html):
        self.html = html

    def get(self, url, list_page=False):
        return self.html.encode("utf-8")


def test_new_york_and_louisiana_sources_each_have_their_own_switch_and_run_weekly():
    # Owner, 2026-11-30: NYSDEC ENB, Army Corps New York District and Louisiana are on; NY DOS stays off.
    settings = load_settings()
    assert "ny_dos" in SOURCES and "ny_dos" not in LIVE_SOURCES and settings["sources"]["ny_dos"]["enabled"] is False
    for name in ("nysdec_enb", "usace_nan", "la_coastal"):
        conf = settings["sources"][name]
        assert name in SOURCES and name in LIVE_SOURCES and conf["enabled"] is True
        assert int(conf["min_days_between_reads"]) >= 6                 # weekly
        assert "{contact}" in conf["user_agent"] and conf["user_agent"].startswith("MarineProjectFinder/")
        assert settings["http"]["host_delays"][CHECK_URLS[name].split("/")[2]] >= 5   # one request at a time, slowly
    assert "usace.army.mil" not in settings["http"]["never_fetch"]
    # No Great Lakes (Buffalo District) reader.
    assert not any("lrb" in u or "buffalo" in u.lower() for u in CHECK_URLS.values())
    assert not any("buffalo" in n or "lrb" in n for n in SOURCES)


def test_louisiana_list_keeps_public_works_and_drops_private_and_oil_lines():
    rows = la_coastal.parse_page(LA_PAGE)
    assert [r["permit"] for r in rows] == ["P20260001", "P20260002", "P20260003", "P20260004"]
    assert rows[3]["applicant"] == "Example Landfill, LLC" and rows[3]["title"] == "Borrow Pit Restoration"
    src = la_coastal.LACoastalSource(_Client(LA_PAGE), {}, {})
    items = list(src.fetch())
    assert [i.item_id for i in items] == ["P20260001", "P20260004"]
    a = items[0]
    assert a.title == "Lakefront Shoreline Protection" and a.province == "Louisiana"
    assert a.comment_deadline == "2026-11-28" and a.date_posted == "2026-11-03"
    assert "sonlite.dnr.state.la.us" in a.url          # linked for people, never fetched
    assert "Sample" not in " ".join(i.full_text + i.proponent for i in items)
    assert "1 private" in src.log[0] and "1 oil and gas" in src.log[0]


def test_new_york_consistency_notices_drop_private_works_and_contact_names():
    rows = ny_dos.parse_page(NY_PAGE)
    assert [r["file"] for r in rows] == ["F-2026-0001", "F-2026-0002"]    # only the Consistency Review section
    assert rows[0]["comment_deadline"] == "2026-12-18" and rows[0]["issued"] == "2026-11-18"
    items = list(ny_dos.NYDOSSource(_Client(NY_PAGE), {}, {}).fetch())
    assert [i.item_id for i in items] == ["F-2026-0001"]
    assert "Jane" not in items[0].full_text and "Sample" not in items[0].proponent
    assert items[0].proponent == "Incorporated Village of Example"
    assert items[0].url == "https://dos.ny.gov/f-2026-0001" and "Nassau County" in items[0].title


def test_private_person_test():
    pp = la_coastal.private_person
    for name in ("Mr. Alex Sample", "Kim Sample", "Alex REA"):
        assert pp(name), name
    for name in ("Green Wave Robotics", "Example Landfill, LLC", "USAG-West Point", "Terrebonne Port Commission",
                 "Assumption Parish Police Jury", "Hampton Oyster Company LLC", "Warren Paving, Inc."):
        assert not pp(name), name


def test_louisiana_doc_link_must_be_https_sonris():
    assert la_coastal.safe_doc_url("javascript:alert(1)") == ""
    assert la_coastal.safe_doc_url("https://evil.example/redirectUrl.jsp") == ""
    assert la_coastal.safe_doc_url("https://sonlite.dnr.state.la.us/dnrservices/redirectUrl.jsp?dID=1").startswith("https://sonlite")
