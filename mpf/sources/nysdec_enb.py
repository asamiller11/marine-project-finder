"""United States, New York: NYSDEC Environmental Notice Bulletin (ENB), permit notices for the tidal Hudson River,
New York Harbor, Long Island Sound, Jamaica Bay and the south shore bays.

How it reads (owner, 2026-11-30; the office said yes, exact words to be filed in settings.yaml):
- robots.txt (checked 2026-11-29) disallows the bulletin's own list page (/news/environmental-notice-bulletin) but
  allows each notice page under it (/news/environmental-notice-bulletin/*) and the sitemap. So new notices are found
  in the sitemap (an index plus about 15 pages), read at most once a week, and each new notice page is read once.
- Only "completed application" notices dated in the last `lookback_days` are read, and only those for DEC Regions
  1 (Long Island), 2 (New York City), 3 (lower Hudson Valley) and 4 (Capital region, which reaches the Federal Dam at
  Troy). Regions 5-9 are inland and are never read.
- A notice is kept when its permits or text name tidal or coastal waters: Article 25 tidal wetlands, Article 34
  coastal erosion, excavation and fill in navigable waters, the coastal management area, or tidal water words.
  The marine gate (mpf/assess.py) then drops freshwater sites, including the Hudson above the Federal Dam at Troy.
- Stored: project name, applicant (a body or firm; a private person's own works are left out with the name), place,
  notice type, permits, the comment deadline and the link. The DEC contact person is never stored.
- No quotes on the site (config/coverage.yaml quotes_allowed: false) until the owner decides.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Iterator
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup

from mpf.http import Blocked
from mpf.models import Item
from mpf.sources.base import Source
from mpf.textutil import clean

SITEMAP = "https://dec.ny.gov/sitemap.xml"
BASE = "https://dec.ny.gov/news/environmental-notice-bulletin/"
NOTICE_URL = re.compile(r"^https://dec\.ny\.gov/news/environmental-notice-bulletin/(\d{4}-\d{2}-\d{2})/"
                        r"([a-z0-9-]+)/([a-z0-9-]+)/?$")
MARINE_REGIONS = {"1", "2", "3", "4"}
COASTAL = re.compile(r"\bArticle 25\b|\btidal wetlands?\b|\bArticle 34\b|\bcoastal erosion\b|\bnavigable waters\b|"
                     r"\bCoastal Management area\b|\btidal\b|\bestuar\w*|\bharbou?r\b|\bLong Island Sound\b|"
                     r"\bJamaica Bay\b|\b(Great South|Moriches|Shinnecock|Peconic|Gardiners|Oyster|Hempstead|"
                     r"Manhasset|Little Neck|Flushing|Raritan|Lower|Upper New York) Bay\b|\bHudson River\b|"
                     r"\bEast River\b|\bHarlem River\b|\bArthur Kill\b|\bKill Van Kull\b|\bAtlantic Ocean\b", re.I)
LABELS = ("Applicant", "Facility", "Application ID", "Permit(s) Applied for", "Project is Located",
          "Project Description", "Opportunity for Public Comment", "Coastal Management",
          "State Environmental Quality Review (SEQR) Determination")
MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec|January|February|March|April|June|July|August|" \
         "September|October|November|December"


def _parse_xml(xml: bytes):
    """A sitemap, parsed safely: no DOCTYPE or entity declarations (no entity expansion), else None."""
    head = xml[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in xml.lower():
        return None
    try:
        return ElementTree.fromstring(xml)
    except ElementTree.ParseError:
        return None


def notice_urls(xml: bytes, since: date) -> list[tuple[str, str, str]]:
    """[(url, bulletin date, category)] for bulletin notices in a sitemap page, dated on or after `since`."""
    out = []
    root = _parse_xml(xml)
    if root is None:
        return out
    for loc in root.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc"):
        m = NOTICE_URL.match((loc.text or "").strip())
        if m and m.group(1) >= since.isoformat():
            out.append((m.group(0), m.group(1), m.group(2)))
    return out


def sitemap_pages(xml: bytes) -> list[str]:
    out = []
    root = _parse_xml(xml)
    if root is None:
        return out
    for loc in root.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc"):
        u = (loc.text or "").strip()
        if re.match(r"^https://dec\.ny\.gov/sitemap\.xml\?page=\d+$", u):
            out.append(u)
    return out


def _date(text: str) -> str | None:
    m = re.search(rf"\b({MONTHS})\.? (\d{{1,2}}), (\d{{4}})", text or "")
    if not m:
        return None
    mon = m.group(1)[:3]
    try:
        return datetime.strptime(f"{mon} {m.group(2)} {m.group(3)}", "%b %d %Y").date().isoformat()
    except ValueError:
        return None


def applicant_name(text: str) -> str:
    """'TOWN OF ISLIP 401 MAIN ST ISLIP, NY 11751' -> 'Town Of Islip' (the street address is dropped)."""
    t = clean(text)
    m = re.match(r"^(.*?)(?:\s+(?:\d|P\.?\s?O\.?\s+BOX|PO BOX|ONE |TWO )|,|$)", t, re.I)
    name = (m.group(1) if m else t).strip(" ,")
    if name.isupper():
        small = {"Of", "And", "The", "For", "At", "On", "In"}
        words = name.title().split()
        name = " ".join(w.lower() if i and w in small else w for i, w in enumerate(words))
        name = re.sub(r"\b(Llc|Inc|Lp|Nys|Nyc|Dec|Dot|Usa|Us)\b", lambda m: m.group(1).upper(), name)
    return name


def parse_notice(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    main = soup.find("main") or soup
    h1 = main.find("h1")
    out = {"title": clean(h1.get_text(" ")) if h1 else "", "notice_type": ""}
    ps = [clean(p.get_text(" ")) for p in main.find_all("p")]
    for i, t in enumerate(ps):
        if not out["notice_type"] and re.match(r"^Notice of ", t):
            out["notice_type"] = t
        label = t.rstrip(":").strip()
        if t.endswith(":") and label in LABELS and i + 1 < len(ps):
            out[label] = ps[i + 1]
    region = None
    for div in main.find_all("div", class_=re.compile(r"field--name-field-ny-locations")):
        m = re.search(r"Region (\d)", div.get_text(" "))
        if m:
            region = m.group(1)
    app = out.get("Application ID") or ""
    if region is None:
        m = re.match(r"^(\d)-", app)
        region = m.group(1) if m else None
    out["region"] = region
    out["comment_deadline"] = _date(out.get("Opportunity for Public Comment", ""))
    return out


PERMIT_COASTAL = re.compile(r"\bArticle 25\b|\btidal wetlands?\b|\bArticle 34\b|\bcoastal erosion\b|"
                            r"\bnavigable waters\b", re.I)
IN_COASTAL_AREA = re.compile(r"\bis located (?:with)?in (?:a|the) Coastal Management area\b", re.I)


def coastal(n: dict) -> bool:
    """A tidal or coastal permit, or the notice says the project IS in the coastal area; and, for a notice with no
    coastal permit, tidal or sea water named in the title, place or description (not only the stock coastal line)."""
    if PERMIT_COASTAL.search(n.get("Permit(s) Applied for", "")):
        return True
    if not IN_COASTAL_AREA.search(n.get("Coastal Management", "")) or \
            re.search(r"\bnot located\b", n.get("Coastal Management", ""), re.I):
        return False
    text = " ".join(n.get(k, "") for k in ("title", "Project is Located", "Project Description", "Facility"))
    return bool(COASTAL.search(text))


def private_person(name: str) -> bool:
    from mpf.sources.la_coastal import private_person as _pp
    return _pp(name)


class NYSDECENBSource(Source):
    name = "nysdec_enb"
    country = "US"

    def fetch(self) -> Iterator[Item]:
        lookback = int(self.conf.get("lookback_days", 35))
        since = date.today() - timedelta(days=lookback)
        cats = set(self.conf.get("categories") or ["completed-application"])
        try:
            index = self.get_list(SITEMAP)
        except Blocked as e:
            self.log.append(f"STOPPED: {e}")
            return
        urls = []
        pages = sitemap_pages(index)
        for page in pages:
            try:
                urls += notice_urls(self.get_list(page), since)
            except Blocked as e:
                self.log.append(f"STOPPED: {e}")
                return
            except requests.HTTPError as e:
                self.log.append(f"sitemap page skipped: {str(e)[:120]}")
        wanted = sorted({u for u in urls if u[2] in cats}, key=lambda u: u[1], reverse=True)
        cap = int(self.conf.get("max_notice_pages", 80))
        kept = inland = not_coastal = private = failed = 0
        for url, bdate, cat in wanted[:cap]:
            try:
                html = self.client.get(url).decode("utf-8", "replace")
            except Blocked as e:
                self.log.append(f"STOPPED: {e}")
                return
            except requests.HTTPError:
                failed += 1
                continue
            n = parse_notice(html)
            if n.get("region") not in MARINE_REGIONS:
                inland += 1
                continue
            if not coastal(n):
                not_coastal += 1
                continue
            applicant = applicant_name(n.get("Applicant", ""))
            if private_person(applicant):
                private += 1
                continue
            kept += 1
            yield self.make_item(url, bdate, n, applicant)
        self.log.append(f"{len(pages)} sitemap pages, {len(wanted)} completed-application notices since "
                        f"{since.isoformat()} (read up to {cap}): {inland} outside Regions 1-4, {not_coastal} with no "
                        f"tidal or coastal permit, {private} private person's own works left out, {failed} pages "
                        f"failed, {kept} kept")

    def make_item(self, url: str, bdate: str, n: dict, applicant: str) -> Item:
        app_id = n.get("Application ID") or url.rsplit("/", 1)[-1]
        where = n.get("Project is Located") or ""
        county = re.search(r",\s*([A-Z][A-Za-z ]+?) COUNTY\b", where.upper())
        place = where.title() if where.isupper() else where
        kind = n.get("notice_type") or "Notice of Completed Application"
        permits = n.get("Permit(s) Applied for", "")
        deadline = n.get("comment_deadline")
        text = (f"{n['title']}. {kind}, application {app_id}, by {applicant}. Located: {place}, New York. "
                f"Permits applied for: {permits}. {n.get('Project Description', '')} "
                f"{n.get('Coastal Management', '')} Comments until {deadline or 'not stated'}.")
        return Item(source=self.name, item_id=app_id, url=url, title=n["title"], language="en",
                    country=self.country, province="New York", proponent=applicant,
                    project_type_raw=kind, date_posted=bdate, comment_deadline=deadline,
                    status_raw="public notice: comments open" if deadline and deadline >= date.today().isoformat()
                    else "public notice: application under review",
                    full_text=text,
                    extra={"region": n.get("region"), "permits": permits, "county": county.group(1).title() if county else "",
                           "notice_type": kind, "quotes": False})
