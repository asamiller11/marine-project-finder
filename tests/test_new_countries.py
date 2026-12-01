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
def test_new_sources_are_held_from_the_ai_until_the_owner_approves():
    held = set(load_settings()["ai"]["hold_sources"])
    assert {"gb_pins", "no_nve", "dk_mst", "fi_syke", "gr_diavgeia", "es_boe"} <= held
