"""Denmark: Miljøstyrelsen (Danish Environmental Protection Agency) public notices on the territorial sea.

mst.dk's robots.txt allows everything (checked 2026-11-30). The site's sitemap (https://mst.dk/sitemap.xml) lists every
published notice with its last-changed date. We read, once a week:
  - the sitemap (one request), then
  - each NEW notice page under /offentliggoerelser/soeterritoriet/ (works in the territorial sea: harbours, jetties,
    stone reefs, breakwaters, cables, eelgrass, dredged-material disposal) and
    /offentliggoerelser/kystbeskyttelse-naar-staten-er-bygherre/ (state coastal protection),
    changed in the last `lookback_days`. A notice page is read once and kept (never re-read).
Beach-protection-line and dune notices (strandbeskyttelse, klitfredning) are land use, not marine works: not read.

Use: permission reported granted by the owner (2026-11-30; request drafted 2026-11-12, private/mst_dk_permission_email.md);
the reply is to be filed in settings.yaml. Owner's rules: no quotes, our own description from the facts, credit line
"Source: Miljøstyrelsen (Danish Environmental Protection Agency)" and a link to the notice on every card.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Iterator

from bs4 import BeautifulSoup

from mpf.http import Blocked
from mpf.models import Item
from mpf.sources.base import Source
from mpf.textutil import clean

SITEMAP = "https://mst.dk/sitemap.xml"
SECTIONS = ("/offentliggoerelser/soeterritoriet/", "/offentliggoerelser/kystbeskyttelse-naar-staten-er-bygherre/")
# A notice page ends in "<case number>-<title words>"; month and year index pages do not.
NOTICE = re.compile(r"/\d{4}/[a-z]+/\d{4}-\d+-[^/]+$")
MONTHS = {m: i for i, m in enumerate(("januar", "februar", "marts", "april", "maj", "juni", "juli", "august",
                                      "september", "oktober", "november", "december"), 1)}
DATE = re.compile(r"(\d{1,2})\.\s*(" + "|".join(MONTHS) + r")\s+(\d{4})", re.I)


def da_date(text: str) -> str | None:
    m = DATE.search(text or "")
    return f"{m.group(3)}-{MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}" if m else None


def sitemap_notices(xml: str, today: date, lookback_days: int = 365) -> list[tuple[str, str]]:
    since = (today - timedelta(days=lookback_days)).isoformat()
    out = []
    for url, mod in re.findall(r"<loc>([^<]+)</loc>\s*(?:<lastmod>([^<]*)</lastmod>)?", xml):
        url = url.strip()
        if any(s in url for s in SECTIONS) and NOTICE.search(url) and (mod or "")[:10] >= since:
            out.append((url, (mod or "")[:10]))
    return out


def stage_of(title: str) -> str:
    t = title.lower()
    if "afslag" in t:
        return "refused"
    if "lovliggørende" in t:
        return "retroactive permit granted: decision made (after the fact)"
    if "tilladelse" in t and "høring" not in t and "ansøgning" not in t:
        return "permit granted: decision made"
    if "høring" in t:
        return "consultation: application out for public comment"
    if "afgørelse" in t:
        return "decision made"
    return "notice published"


def parse_notice(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    main = soup.find("main") or soup
    h1 = main.find("h1")
    title = clean(h1.get_text(" ")) if h1 else ""
    paras = [clean(p.get_text(" ")) for p in main.find_all("p")]
    paras = [p for p in paras if p and not re.match(r"^(Yderligere oplysninger|Miljøstyrelsen|Højbovej|Tlf\.|E-mail)", p)]
    t = main.find("time")
    posted = da_date(t.get_text(" ")) if t else None
    deadline = None
    for p in paras:
        if re.search(r"bemærkninger|høringssvar|indsendt|senest", p, re.I):
            deadline = da_date(p) or deadline
            if deadline:
                break
    body = " ".join(p for p in paras if not p.startswith(("Vi gør opmærksom", "Bemærk om")))
    app = re.search(r"ansøgning fra ([^,.]{2,80}?) om\b", body)
    # "Jammerbugt Kommune", or several: "Haderslev og Sønderborg Kommuner" (the whole list, not its last name).
    name = r"[A-ZÆØÅ][\wæøåÆØÅ-]+(?:[ -][A-ZÆØÅ][\wæøåÆØÅ-]+)?"
    kommune = re.search(rf"({name}(?:(?:, | og ){name})* og {name}) [Kk]ommuner\b", title) or \
        re.search(rf"({name}) [Kk]ommune\b", title)
    return {"title": title, "text": body[:6000], "date_posted": posted, "comment_deadline": deadline,
            "applicant": clean(app.group(1)) if app else "", "kommune": kommune.group(0) if kommune else ""}


class DKMSTSource(Source):
    name = "dk_mst"
    country = "DK"

    def fetch(self) -> Iterator[Item]:
        try:
            xml = self.get_list(SITEMAP).decode("utf-8", "replace")
        except Blocked as e:
            self.log.append(f"STOPPED: {e}")
            return
        notices = sitemap_notices(xml, date.today(), int(self.conf.get("lookback_days", 365)))
        cap = int(self.conf.get("max_pages_per_run", 400))
        self.log.append(f"{len(notices)} territorial-sea and coastal-protection notices in the last "
                        f"{self.conf.get('lookback_days', 365)} days (reading at most {cap} per run)")
        for url, mod in notices[:cap]:
            try:
                html = self.client.get(url).decode("utf-8", "replace")
            except Blocked as e:
                self.log.append(f"STOPPED: {e}")
                return
            except Exception as e:                       # one bad page must not stop the rest
                self.log.append(f"skipped {url}: {type(e).__name__}")
                continue
            n = parse_notice(html)
            if n["title"]:
                yield self.make_item(url, n, mod)

    def make_item(self, url: str, n: dict, mod: str = "") -> Item:
        case = re.search(r"/(\d{4}-\d+)-", url)
        section = "State coastal protection" if "kystbeskyttelse" in url else "Works in the territorial sea"
        text = clean(f"{n['title']}. {section} (Danish territorial sea, søterritoriet), Denmark. "
                     f"{('Applicant: ' + n['applicant'] + '. ') if n['applicant'] else ''}{n['text']}")
        return Item(source=self.name, item_id=case.group(1) if case else url.rsplit("/", 1)[-1][:60], url=url,
                    title=n["title"], language="da", country=self.country, province=n["kommune"] or "unknown",
                    proponent=n["applicant"] or "unknown", project_type_raw=section,
                    date_posted=n["date_posted"] or (mod or None), comment_deadline=n["comment_deadline"],
                    status_raw=stage_of(n["title"]), full_text=text,
                    extra={"quotes": False, "sitemap_lastmod": mod, "section": section})
