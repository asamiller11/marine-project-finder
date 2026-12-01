"""New York and Louisiana sources and the 2026-11-30 fixes (owner): status words, small works, upstream streams,
safe links, per-source quotes, User-Agent contact, web search limits and partial results. All offline."""
import json
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest

from mpf import ai, ai_search
from mpf.assess import small_works, works_sizes
from mpf.config import load_scoring
from mpf.profiles import is_freshwater
from mpf.site import quotes_allowed, safe_href, source_conf, source_display_name
from mpf.sources import nysdec_enb, usace_nan
from mpf.timing import compute
from tests.test_ai import _msg, _search_settings, fake_client, settings  # noqa: F401  (pytest fixture)

TODAY = date(2026, 11, 30)


# --- status words (Outardes case) --------------------------------------------------------------------------
@pytest.mark.parametrize("status,stage", [
    ("Décision rendue", "decision made"), ("Autorisé", "decision made"), ("Approved with Conditions", "decision made"),
    ("Post Decision - Pre-Construction", "decision made"), ("En évaluation", "under assessment"),
    ("Withdrawal", "withdrawn or rejected"), ("Withdrawn", "withdrawn or rejected"), ("Expired", "withdrawn or rejected"),
    ("Retiré", "withdrawn or rejected"), ("Not approved", "withdrawn or rejected"),
    ("comment period expired", "registered"), ("Awaiting approval", "registered"), ("comments closed", "registered"),
    ("public notice: application under review", "under assessment"),
])
def test_status_words_are_read_correctly(status, stage):
    assert compute({"status_raw": status, "date_posted": "2026-01-01"}, TODAY)["stage"] == stage


def test_follow_up_reports_on_built_phases_mean_under_construction():
    from mpf.winnability import win_stage
    row = {"status_raw": "Décision rendue", "stage": "decision made", "title": "Programme de protection des berges",
           "full_text": "PR13.1 - MTQ. Suivi 1 de la phase II de l'enrochement - Rapport d'activité 2020."}
    assert win_stage(row, "decided", None, TODAY) == "under_construction"


# --- small works (Tobermory) ----------------------------------------------------------------------------------
def test_small_local_works_are_at_most_possible_and_distances_and_thresholds_do_not_count():
    sc = load_scoring()
    conf = sc["assessment"]
    text = ("The structure will be up to 120 m in length. A strip of land with an area of 350m² will be reclaimed. "
            "The footprint of the works does not exceed 1 hectare.\n" + "Table 5-2 lists the designated features near the "
            "site and how far each one lies from the site boundary, as listed below.\n"
            "Marine Features Kelp Bed 1.9 km Pink Sea Fingers 1 km Burrowed Mud 0.8 km.")
    kinds = sorted((s["kind"], s["value"]) for s in works_sizes(text, sc))
    assert kinds == [("area_m2", 350.0), ("length_m", 120.0)]
    assert "small local works" in small_works({"full_text": text}, sc, conf)
    big = "A new 450 m breakwater will be built with 60,000 m3 of rock."
    assert small_works({"full_text": big}, sc, conf) is None
    assert small_works({"full_text": "A new breakwater will be built."}, sc, conf) is None     # no size: not small


# --- upstream streams (West Point) ------------------------------------------------------------------------------
def test_stream_above_the_tide_is_freshwater_but_hudson_shore_work_is_not():
    fw = load_scoring()["freshwater"]
    brook = {"title": "Stream bank restoration on Sinclair Brook, West Point",
             "full_text": "Restore stream beds and banks along Sinclair Brook and two intermittent tributaries. "
                          "West Point is on the west bank of the Hudson River."}
    dock = {"title": "South Dock wharf rebuild, West Point, Hudson River",
            "full_text": "Rebuild the South Dock wharf on the Hudson River below the high tide line. The Hudson is tidal here."}
    tidal_creek = {"title": "Bulkhead on Mill Creek", "full_text": "A bulkhead on a tidal stream off Jamaica Bay."}
    assert is_freshwater(brook, fw) is True
    assert is_freshwater(dock, fw) is False
    assert is_freshwater(tidal_creek, fw) is False


# --- safe links -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("url", ["javascript:alert(1)", "JavaScript:alert(1)", " javascript:alert(1)",
                                 "data:text/html,<script>x</script>", "vbscript:x", "/relative/path", "ftp://x.org/a",
                                 "https://", "https://ex ample.org", "https://example.org/\nx", "", None])
def test_unsafe_links_become_a_hash(url):
    assert safe_href(url) == "#"


def test_safe_links_are_escaped_and_every_outside_link_has_noreferrer():
    assert safe_href('https://example.org/a?b=1&c="x"') == "https://example.org/a?b=1&amp;c=&quot;x&quot;"
    import mpf.site as site
    src = open(site.__file__, encoding="utf-8").read()
    assert 'rel="noopener"' not in src and 'href="{escape(' not in src
    assert '+ escape(e["source"]) +' not in src and '"noopener" + chr(34)' not in src


# --- sources: credit lines, quotes, switches --------------------------------------------------------------------
def test_new_sources_credit_the_offices_and_show_no_quotes():
    names = {"nysdec_enb": "NYSDEC Environmental Notice Bulletin",
             "usace_nan": "US Army Corps of Engineers, New York District",
             "la_coastal": "Louisiana Department of Energy and Natural Resources, Office of Coastal Management"}
    for key, agency in names.items():
        assert source_conf(key)["agency"] == agency
        assert source_conf(key)["quotes_allowed"] is False and quotes_allowed(key) is False
        assert source_display_name(key)
    assert quotes_allowed("nl_ea") is True and quotes_allowed("iaac") is False and quotes_allowed("scot_marine") is False


def test_no_quotes_reach_a_record_from_a_no_quote_source():
    from mpf.site import make_record
    row = {"key": "nysdec_enb:1-0000-00001/00001", "source": "nysdec_enb", "item_id": "1", "title": "Town breakwater",
           "url": "https://dec.ny.gov/news/environmental-notice-bulletin/2026-11-18/completed-application/x",
           "full_text": "Town breakwater. The town proposes a new 300 m rock breakwater in Great South Bay to protect "
                        "the tidal wetlands behind it.", "language": "en", "country": "US", "province": "New York",
           "score": 70, "reasons": "[]", "facts": "{}", "extra": "{}", "stage": "registered", "status_raw": "",
           "comment_deadline": None, "decision_date": None, "date_posted": "2026-11-18", "first_seen": "2026-11-30",
           "last_seen": "2026-11-30", "project_types": "[]", "size_summary": "", "timing": "", "proponent": "Town",
           "water_body": "", "summary_en": None}
    rec = make_record(row, {}, {"site": {}, "tiers": {}}, TODAY, [])
    assert rec["quotes"] == []
    assert rec["source_name"] and rec["url"].startswith("https://dec.ny.gov/")


def test_user_agent_carries_the_contact_from_the_environment_only(monkeypatch, tmp_path):
    from mpf.config import load_settings
    from mpf.http import PoliteClient
    s = load_settings()
    monkeypatch.delenv("MPF_CONTACT_EMAIL", raising=False)
    c = PoliteClient(s, tmp_path)
    assert "contact via the project page" in c.source_agents["nysdec_enb"]
    monkeypatch.setenv("MPF_CONTACT_EMAIL", "owner@example.org")
    c = PoliteClient(s, tmp_path)
    for name in ("nysdec_enb", "usace_nan", "la_coastal"):
        assert "contact owner@example.org" in c.source_agents[name]
        assert c.source_agents[name].startswith(c.agent_token + "/")
    monkeypatch.setenv("MPF_CONTACT_EMAIL", "bad value; x")
    assert "project page" in PoliteClient(s, tmp_path).source_agents["la_coastal"]


# --- NYSDEC ENB reader ------------------------------------------------------------------------------------------
ENB_PAGE = """<html><body><main><h1>Town of Islip - Fair Harbor Bayside Shoreline Stabilization Project</h1>
<p>Notice of Completed Application</p><p>Applicant:</p><p>TOWN OF ISLIP 401 MAIN ST ISLIP, NY 11751</p>
<p>Application ID:</p><p>1-4728-06137/00001</p>
<p>Permit(s) Applied for:</p><p>Article 15 Title 5 Excavation &amp; Fill in Navigable Waters | Article 25 Tidal Wetlands</p>
<p>Project is Located:</p><p>ISLIP, SUFFOLK COUNTY</p>
<p>Project Description:</p><p>Applicant proposes to stabilize an eroding shoreline on the bay side of Fire Island.</p>
<p>Opportunity for Public Comment:</p><p>Comments on this project must be submitted in writing to the Contact Person no later than Dec 22, 2026.</p>
<div class="c-field c-field--name-field-contact"><p>Jane Officer NYSDEC Region 1</p></div>
<div class="c-field c-field--name-field-ny-locations"><div>Region 1 - Long Island</div></div></main></body></html>"""


def _sitemap(urls):
    body = "".join(f"<url><loc>{u}</loc></url>" for u in urls)
    return f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>'.encode()


def test_enb_notice_page_is_parsed_without_the_contact_person():
    n = nysdec_enb.parse_notice(ENB_PAGE)
    assert n["region"] == "1" and n["comment_deadline"] == "2026-12-22"
    assert nysdec_enb.applicant_name(n["Applicant"]) == "Town of Islip"
    item = nysdec_enb.NYSDECENBSource(None, {}, {}).make_item("https://dec.ny.gov/news/environmental-notice-bulletin/x",
                                                               "2026-11-18", n, "Town of Islip")
    assert "Jane Officer" not in item.full_text and item.proponent == "Town of Islip"
    assert item.extra["quotes"] is False


def test_enb_sitemap_reading_and_filters():
    recent = (date.today() - timedelta(days=5)).isoformat()
    old = (date.today() - timedelta(days=400)).isoformat()
    base = "https://dec.ny.gov/news/environmental-notice-bulletin/"
    urls = [base + f"{recent}/completed-application/islip", base + f"{recent}/seqr/statewide-thing",
            base + f"{old}/completed-application/old-one", "https://dec.ny.gov/news/environmental-notice-bulletin",
            "https://evil.example/news/environmental-notice-bulletin/2026-11-18/completed-application/x"]
    got = nysdec_enb.notice_urls(_sitemap(urls), date.today() - timedelta(days=35))
    assert [u[0] for u in got] == [base + f"{recent}/completed-application/islip", base + f"{recent}/seqr/statewide-thing"]
    # Entity declarations are refused (no expansion).
    assert nysdec_enb.notice_urls(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><urlset/>', date.today()) == []

    inland = ENB_PAGE.replace("Region 1 - Long Island", "Region 6 - Western Adirondacks").replace("1-4728", "6-4728")
    pages = {nysdec_enb.SITEMAP: b'<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                 b'<sitemap><loc>https://dec.ny.gov/sitemap.xml?page=1</loc></sitemap></sitemapindex>',
             "https://dec.ny.gov/sitemap.xml?page=1": _sitemap([base + f"{recent}/completed-application/islip",
                                                                 base + f"{recent}/completed-application/inland"]),
             base + f"{recent}/completed-application/islip": ENB_PAGE.encode(),
             base + f"{recent}/completed-application/inland": inland.encode()}
    client = NS(get=lambda url, list_page=False: pages[url], fetched_at=lambda url: None)
    src = nysdec_enb.NYSDECENBSource(client, {}, {"lookback_days": 35})
    items = list(src.fetch())
    assert [i.title for i in items] == ["Town of Islip - Fair Harbor Bayside Shoreline Stabilization Project"]
    assert "1 outside Regions 1-4" in src.log[-1]


def test_a_blocked_source_stops_and_says_so():
    from mpf.http import Blocked

    def refuse(url, list_page=False):
        raise Blocked("https://www.nan.usace.army.mil/robots.txt answered 403.")
    for cls in (usace_nan.USACENANSource, nysdec_enb.NYSDECENBSource):
        src = cls(NS(get=refuse, fetched_at=lambda u: None), {}, {})
        assert list(src.fetch()) == [] and src.log[0].startswith("STOPPED")


# --- Army Corps reader (made-up sample: the real page has never been readable) ---------------------------------
USACE_SAMPLE = """<ul>
<li><a href="/Media/Public-Notices/Article/4012345/nan-2026-00412-ema-port-authority-berth-11-wharf-rehabilitation/">NAN-2026-00412-EMA Port Authority, Berth 11 Wharf Rehabilitation, Newark Bay</a>
<span>Posted: 11/20/2026</span> <span>Expiration date: 12/21/2026</span></li>
<li><a href="javascript:alert(1)">NAN-2026-00001-X bad</a></li>
<li><a href="https://evil.example/Media/Public-Notices/Article/1/">NAN-2026-00002-Y elsewhere</a></li>
</ul>"""


def test_usace_list_keeps_only_district_links():
    rows = usace_nan.parse_page(USACE_SAMPLE)
    assert len(rows) == 1
    r = rows[0]
    assert r["permit"] == "NAN-2026-00412-EMA" and r["posted"] == "2026-11-20" and r["comment_deadline"] == "2026-12-21"
    assert r["url"].startswith("https://www.nan.usace.army.mil/Media/Public-Notices/Article/4012345/")
    item = usace_nan.USACENANSource(None, {}, {}).make_item(r)
    assert item.item_id == "NAN-2026-00412-EMA" and item.extra["quotes"] is False


# --- web search: limits and partial results ---------------------------------------------------------------------
def test_web_search_never_more_than_10_searches_or_5_dollars(settings):  # noqa: F811
    settings["ai"]["web_search"] = {"max_searches": 50, "max_searches_if_sonnet": 40, "max_tokens": 100000}
    sc = ai_search.search_conf(settings)
    assert sc["max_searches"] == 10 and sc["max_searches_if_sonnet"] == 10 and sc["max_tokens"] <= 8000
    long_known = [f"Known project number {i} " + "x" * 200 for i in range(300)]
    assert len(ai_search.prompt(["X"], long_known, 15, TODAY)) < ai_search.MAX_KNOWN_CHARS + 3000


def test_web_search_keeps_complete_candidates_from_a_cut_off_reply(settings, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(ai_search, "_bad_request_class", lambda: KeyError)
    reply = ('{"candidates": [{"title": "Arichat breakwater", "source_url": "https://example.ca/arichat", '
             '"why": "A new breakwater."}, {"title": "Second", "source_url": "https://example.ca/se')
    content = [NS(type="web_search_tool_result", content=[NS(url="https://example.ca/arichat")]),
               NS(type="text", text=reply)]
    client = fake_client([_msg(None, content=content, searches=2, stop="max_tokens")])
    res = ai_search.run(_search_settings(settings), [], tmp_path / "c.csv", client=client, today=TODAY,
                        log=lambda *_: None)
    assert res["candidates"] == 1 and res.get("partial") is True and "1 complete candidates kept" in res["note"]


def test_web_search_failing_halfway_keeps_what_was_found(settings, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(ai_search, "_bad_request_class", lambda: KeyError)
    first = [NS(type="web_search_tool_result", content=[NS(url="https://example.ca/arichat")]),
             NS(type="text", text='{"candidates": [{"title": "Arichat breakwater", "source_url": '
                                  '"https://example.ca/arichat", "why": "A new breakwater."}]}')]
    client = fake_client([_msg(None, content=first, searches=1, stop="pause_turn"), RuntimeError("network down")])
    res = ai_search.run(_search_settings(settings), [], tmp_path / "c.csv", client=client, today=TODAY,
                        log=lambda *_: None)
    assert res["candidates"] == 1 and "stopped halfway" in res["note"] and res["searches"] >= 1
    assert ai.Ledger(tmp_path, ai.conf_of(settings), TODAY).spent > 0   # the first turn is still counted


def test_salvage_reads_nothing_from_garbage():
    assert ai_search.salvage("no json here") == []
    assert ai_search.salvage('{"candidates": [{"a": 1}, {"b": 2}]}') == [{"a": 1}, {"b": 2}]
    assert json.dumps(ai_search.salvage('{"candidates": [{"a": 1}, {"b"')) == '[{"a": 1}]'
