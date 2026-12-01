"""Norway (NVE), Denmark (Miljøstyrelsen), Finland (Syke) and Greece (Diavgeia) readers (owner, 2026-11-30)."""
from datetime import date

from mpf.config import load_settings
from mpf.sources.dk_mst import DKMSTSource, da_date, parse_notice, sitemap_notices, stage_of
from mpf.sources.fi_syke import gloss as fi_gloss, parse_page, sitemap_projects
from mpf.sources.gr_diavgeia import GRDiavgeiaSource, gloss as gr_gloss, keep as gr_keep, subject_key
from mpf.sources.no_nve import NONVESource, gloss as no_gloss, keep as no_keep

TODAY = date(2026, 12, 1)


# --- Norway -------------------------------------------------------------------------------------------------------
def nve(title, typ="A-1", stage="Søknad", dato="2026-10-01T00:00:00", frist="0001-01-01T00:00:00"):
    return {"SoknadId": 1, "Tittel": title, "Type": typ, "Stadium": stage, "Dato": dato, "Hoeringsfrist": frist,
            "Tiltakshaver": "STATNETT SF", "Kommune": "Øygarden", "Fylke": "Vestland"}


def test_norway_keeps_subsea_cables_crossings_and_offshore_wind_only():
    assert no_keep(nve("132 kV sjøkabel Otteråi-Reksteren"), TODAY)
    assert no_keep(nve("132 kV kabelanlegg over Ofotfjorden"), TODAY)
    assert no_keep(nve("Utsira Nord - Prosjektområde 2", typ="A-9", stage="Melding"), TODAY)
    assert not no_keep(nve("Datasenter i Matre i Masfjorden"), TODAY)          # a place name, not a crossing
    assert not no_keep(nve("Sjusjøen transformatorstasjon"), TODAY)
    assert not no_keep(nve("Landstrømanlegg ved Fjord Base kai A"), TODAY)     # shore power at an existing quay
    assert not no_keep(nve("132 kV sjøkabel X", stage="Søknad trukket"), TODAY)
    assert not no_keep(nve("132 kV sjøkabel X", dato="2015-01-01T00:00:00"), TODAY)


def test_norway_gloss_and_card():
    assert no_gloss("66 kV over Magerøysundet") == "power line or cable crossing a sound (sea strait)"
    it = NONVESource.make_item(NONVESource.__new__(NONVESource), nve("66 (132) kV sjøkabel Eiksund-Rjånes",
                                                                    frist="2026-12-06T00:00:00"))
    assert it.comment_deadline == "2026-12-06" and "subsea power cable" in it.full_text
    assert it.extra["quotes"] is False and "konsesjonssak?id=1&type=A-1" in it.url
    blank = NONVESource.make_item(NONVESource.__new__(NONVESource), nve("132 kV sjøkabel X"))
    assert blank.comment_deadline is None                                      # 0001-01-01 means none


# --- Denmark ------------------------------------------------------------------------------------------------------
SITEMAP = """<urlset>
<url><loc>https://mst.dk/offentliggoerelser/soeterritoriet/2026/marts/2025-16349-tilladelse-til-kystbeskyttelse</loc><lastmod>2026-03-03</lastmod></url>
<url><loc>https://mst.dk/offentliggoerelser/soeterritoriet/2026/marts</loc><lastmod>2026-03-03</lastmod></url>
<url><loc>https://mst.dk/offentliggoerelser/strandbeskyttelse/2026/marts/2026-1-dispensation-til-carport</loc><lastmod>2026-03-03</lastmod></url>
<url><loc>https://mst.dk/offentliggoerelser/soeterritoriet/2024/maj/2024-1-gammel</loc><lastmod>2024-05-01</lastmod></url>
</urlset>"""

PAGE = """<main><h1>2025-16349 - Høring: Ansøgning om kystbeskyttelse ved Skagerrak kablerne - Vust, Jammerbugt Kommune</h1>
<p>Kystdirektoratet har modtaget en ansøgning fra Energinet om tilladelse til etablering af stenpude på stranden.</p>
<time>26. januar 2026</time><p>Eventuelle bemærkninger bedes indsendt 20. februar 2026 Henvis da venligst til j.nr.</p>
<p>Yderligere oplysninger</p></main>"""


def test_denmark_reads_only_recent_territorial_sea_notices():
    urls = [u for u, _ in sitemap_notices(SITEMAP, TODAY, 365)]
    assert urls == ["https://mst.dk/offentliggoerelser/soeterritoriet/2026/marts/2025-16349-tilladelse-til-kystbeskyttelse"]


def test_denmark_notice_page_facts():
    n = parse_notice(PAGE)
    assert n["applicant"] == "Energinet" and n["comment_deadline"] == "2026-02-20" and n["date_posted"] == "2026-01-26"
    assert n["kommune"] == "Jammerbugt Kommune"
    assert da_date("3. marts 2026") == "2026-03-03"
    two = parse_notice(PAGE.replace("Vust, Jammerbugt Kommune", "Lillebælt, Haderslev og Sønderborg Kommuner"))
    assert two["kommune"] == "Lillebælt, Haderslev og Sønderborg Kommuner"
    assert stage_of("Tilladelse til stenrev") == "permit granted: decision made"
    assert stage_of(n["title"]).startswith("consultation")
    it = DKMSTSource.make_item(DKMSTSource.__new__(DKMSTSource),
                               "https://mst.dk/offentliggoerelser/soeterritoriet/2026/januar/2025-16349-hoering-x", n)
    assert it.item_id == "2025-16349" and it.extra["quotes"] is False and it.country == "DK"


# --- Finland ------------------------------------------------------------------------------------------------------
P = "https://www.ymparisto.fi/fi/osallistu-ja-vaikuta/ymparistovaikutusten-arviointi/"


def test_finland_picks_marine_named_projects_only():
    xml = "".join(f"<loc>{P}{s}</loc>" for s in (
        "reimari-merituulivoimapuisto-perameri", "kokkolan-sataman-laajennus-kokkola", "malakakankaan-tuulivoimahanke-sievi",
        "fyrskeppet-merituulivoimapuisto-ruotsin-talousvyohyke", "vedenalainen-estlink-3-sahkokaapeli-suomenlahdella-viro",
        "savonlinnan-syvavaylan-siirto-savonlinna", "mantereen-sahkonsiirto-tyrskyn-merituulivoimapuistolle"))
    got = [u.rsplit("/", 1)[1] for u in sitemap_projects(xml)]
    assert got == ["reimari-merituulivoimapuisto-perameri", "kokkolan-sataman-laajennus-kokkola",
                   "vedenalainen-estlink-3-sahkokaapeli-suomenlahdella-viro"]


def test_finland_gloss_and_page():
    assert fi_gloss("", "mantereen-sahkonsiirto-tyrskyn-merituulivoimapuistolle").startswith("onshore power line")
    assert "interconnector" in fi_gloss("", "vedenalainen-estlink-3-sahkokaapeli-suomenlahdella-viro")
    html = ("<main><h1>Reimari merituulivoimapuisto</h1><h2>Arviointiselostus</h2><p>Hankkeesta vastaava Reimari Oy. "
            "Mielipiteet viimeistään 15.1.2027.</p><h2>Arviointiohjelma</h2><p>Ohjelma 3.4.2025.</p><h2>Julkaisija</h2></main>")
    p = parse_page(html)
    assert p["stage"].startswith("under review: impact assessment report") and p["deadline"] == "2027-01-15"
    assert p["last_date"] == "2027-01-15" and p["first_date"] == "2025-04-03"


# --- Greece -------------------------------------------------------------------------------------------------------
def dec(subject, typ="2.4.7.1", ada="ΑΔΑ1", ms=1790000000000):
    return {"subject": subject, "decisionTypeId": typ, "ada": ada, "issueDate": ms, "privateData": False,
            "organizationId": "5009"}


def test_greece_keeps_works_decisions_and_drops_payments_and_people():
    assert gr_keep(dec("ΟΡΙΣΜΟΣ ΟΡΓΑΝΩΝ ΓΙΑ ΤΟ ΕΡΓΟ «ΕΠΕΚΤΑΣΗ ΚΥΜΑΤΟΘΡΑΥΣΤΗ ΛΙΜΕΝΑ ΑΝΑΦΗΣ»"))
    assert not gr_keep(dec("ΠΑΡΑΒΟΛΟ ΓΙΑ ΦΩΤΟΣΗΜΑΝΣΗ ΚΥΜΑΤΟΘΡΑΥΣΤΗ", typ="Β.2.1"))   # a fee payment
    assert not gr_keep(dec("Σύμβαση Έργου κυματοθραύστη", typ="Γ.3.4"))                # contract of employment
    assert not gr_keep(dec("Ανάθεση ναυαγοσωστικής κάλυψης αιγιαλού", typ="Δ.1"))       # lifeguards, not works
    assert not gr_keep({**dec("Μελέτη κυματοθραύστη"), "privateData": True})


def test_greece_merges_decisions_of_one_project():
    a = "Απόφαση ορισμού επιβλέπουσας για τη μελέτη «Τοπογραφική Αποτύπωση Κυματοθραύστη Βόρειου Λιμένα Πατρών»"
    b = "Απόφαση ανάθεσης της μελέτης με τίτλο: «Τοπογραφική Αποτύπωση Κυματοθραύστη Βόρειου Λιμένα Πατρών»"
    assert subject_key(a) == subject_key(b)
    assert subject_key('ΜΠΕ: «ΥΦΙΣΤΑΜΕΝΑ ΛΙΜΕΝΙΚΑ ΕΡΓΑ ΣΤΗΝ ΠΑΡΑΛΙΑ ΚΛΙΜΑΤΣΙΑΣ»') == \
        subject_key('ΜΠΕ: "Υφιστάμενα λιμενικά έργα στην παραλία Κλιματσιάς"')
    it = GRDiavgeiaSource.make_item(GRDiavgeiaSource.__new__(GRDiavgeiaSource), [dec(a, ada="A2"), dec(b, ada="A1")])
    assert it.title == "Τοπογραφική Αποτύπωση Κυματοθραύστη Βόρειου Λιμένα Πατρών" and "breakwater" in it.full_text
    assert it.url.endswith("/decision/view/A2") and it.extra["ada_list"] == ["A2", "A1"] and it.extra["quotes"] is False
    assert "cable" not in gr_gloss("Διασύνδεση οδικού δικτύου")                        # a road link, not a cable


# --- AI hold list -------------------------------------------------------------------------------------------------
def test_owner_approved_the_ai_for_the_new_sources_and_spain_is_ai_listed():
    s = load_settings()
    assert not set(s["ai"].get("hold_sources") or []) & {"gb_pins", "no_nve", "dk_mst", "fi_syke", "gr_diavgeia", "es_boe"}
    assert s["sources"]["es_boe"]["public"] == "ai"


def test_spain_is_listed_only_with_a_checked_ai_answer_and_at_most_possible():
    from mpf.ai_sort import apply_ai_listing
    def rec(ai):
        return {"tier": "weak", "score": 25, "ai": ai, "profiles": {"hard-structure": {"tier": "notrel", "score": 0}}}
    T = {"possible_min": 35, "strong_min": 57, "weak_min": 20}
    off = rec({"verified": False, "marine": "yes", "rating": "strong"}); apply_ai_listing(off, T)
    assert off["tier"] == "notrel" and off["profiles"]["hard-structure"]["tier"] == "notrel"
    lease = rec({"verified": True, "marine": "yes", "rating": "exclude"}); apply_ai_listing(lease, T)
    assert lease["tier"] == "notrel"
    strong = rec({"verified": True, "marine": "yes", "rating": "strong", "reason": "New breakwater."})
    apply_ai_listing(strong, T)
    assert strong["tier"] == "possible" and strong["profiles"]["hard-structure"]["tier"] == "possible"
    weak = rec({"verified": True, "marine": "yes", "rating": "weak"}); apply_ai_listing(weak, T)
    assert weak["tier"] == "notrel"                     # a lease or concession with no hard structure stays off


def test_spain_notices_are_all_sent_to_the_ai_check():
    from mpf.ai_sort import build_job
    s = load_settings()
    rows = {"es_boe:A": {"key": "es_boe:A", "source": "es_boe", "full_text": "Concesión en el puerto.", "is_test_set": 0},
            "iaac:B": {"key": "iaac:B", "source": "iaac", "full_text": "x", "is_test_set": 0}}
    job, info = build_job([], rows, s)
    assert [k for k, *_ in job.items] == ["es_boe:A"]


def test_spanish_notices_listed_by_the_ai_get_a_summary(monkeypatch):
    from mpf import ai, ai_summary
    s = load_settings()
    answers = {"es_boe:A": {"answer": {"verified": True, "marine": "yes", "rating": "possible"}},
               "es_boe:B": {"answer": {"verified": True, "marine": "yes", "rating": "weak"}}}
    monkeypatch.setattr(ai, "load_answers", lambda settings, task: answers if task == "sort" else {})
    rows = {k: {"key": k, "source": "es_boe", "full_text": "Muelle nuevo.", "is_test_set": 0} for k in ("es_boe:A", "es_boe:B")}
    job = ai_summary.build_job([], rows, s)
    assert [k for k, *_ in job.items] == ["es_boe:A"]
