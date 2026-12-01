"""Finland: environmental impact assessment (YVA) projects on ymparisto.fi (Finnish Environment Institute, Syke).

ymparisto.fi's robots.txt allows the project pages (it disallows /search/, which we never read; checked 2026-11-30).
The site's sitemap (https://www.ymparisto.fi/sitemap.xml, three pages) lists every YVA project page under
/fi/osallistu-ja-vaikuta/ymparistovaikutusten-arviointi/<project>. Most are onshore wind and industry inland.
We keep only pages whose name names marine work (offshore wind, harbours, fairway deepening, dredging and disposal at
sea, sea cables, quays, sand extraction at sea), read each one once (listed open projects are re-read by the
client's usual re-check), and drop projects with no dated activity in the last `lookback_days`.
Other countries' projects (Swedish, Estonian, Latvian... consultations under the Espoo Convention) are left out,
except sea cables that reach Finnish waters (EstLink 3).

Use: permission reported granted by the owner (2026-11-30); reply to be filed in settings.yaml. No quotes; our own
description from the facts; credit "Source: Finnish Environment Institute (Syke), ymparisto.fi" and a link.
Pages are in Finnish. Our text adds a short English gloss of the project name's own words so the rules can score it.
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

SITEMAPS = [f"https://www.ymparisto.fi/sitemap.xml?page={i}" for i in (1, 2, 3)]
PREFIX = "https://www.ymparisto.fi/fi/osallistu-ja-vaikuta/ymparistovaikutusten-arviointi/"

MARINE_SLUG = re.compile(r"merituuli|merikaapel|vedenalainen|estlink|satam|vaylan-syvent|vaylan-ruopp|merivaylan|"
                         r"syvavayla|ruoppa|merilajitys|laituri|merihiekan|merialueen-kiviaines|edustan-merialue|"
                         r"merialueelta", re.I)
FOREIGN = re.compile(r"ruotsi|viro\b|-viro|viron|latvia|liettua|puola|saksa|tanska|hiidenmaa|riianlahti|"
                     r"merialuesuunnitelm|meristrategia|kehittamissuunnitelm", re.I)
ONSHORE_SLUG = re.compile(r"mantereen|mantereella", re.I)
INLAND = re.compile(r"savonlinna|varkaus|nilsia|kuopio|tampere|lappeenranta", re.I)   # lake harbours and fairways

ONSHORE_PART = re.compile(r"mantereen|mantereella", re.I)      # "on the mainland": the land part of a wind farm
GLOSS = [
    (re.compile(r"merituuli", re.I), "offshore wind farm at sea"),
    (re.compile(r"merikaapel|vedenalainen", re.I), "subsea power cable in the sea"),
    (re.compile(r"estlink", re.I), "subsea HVDC power interconnector between Finland and Estonia"),
    (re.compile(r"satam\w*\W+(laajen|rakent)|(laajen|rakent)\w*\W+\w*satam|satamahanke|syvasataman", re.I),
     "harbour expansion or new harbour on the coast"),
    (re.compile(r"laituri", re.I), "quay or pier construction in the sea"),
    (re.compile(r"syvent|syväväylä|syvavayla|ruoppa", re.I), "fairway deepening and dredging at sea"),
    (re.compile(r"läjity|lajitys", re.I), "disposal of dredged material at sea"),
    (re.compile(r"merihiekan|kiviaines\w* otto|kiviaineksen-otto", re.I), "sand and gravel extraction from the seabed"),
]

FI_DATE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(20\d{2})\b")
STAGE_WORDS = [  # heading words, newest first on the page
    (re.compile(r"perusteltu päätelmä", re.I), "assessment finished: reasoned conclusion given (decision stage next)"),
    (re.compile(r"arviointiselostus", re.I), "under review: impact assessment report out for comment"),
    (re.compile(r"arviointiohjelma|ohjelmavaihe", re.I), "under review: assessment programme (scoping) stage"),
    (re.compile(r"ennakkoilmoitus|ennakkoneuvottelu", re.I), "notification: early stage"),
    (re.compile(r"yva-päätös|päätös", re.I), "decision made"),
]


def fi_dates(text: str) -> list[str]:
    out = []
    for d, m, y in FI_DATE.findall(text or ""):
        if 1 <= int(m) <= 12 and 1 <= int(d) <= 31:
            out.append(f"{y}-{int(m):02d}-{int(d):02d}")
    return out


def sitemap_projects(xml: str) -> list[str]:
    out = []
    for url in re.findall(r"<loc>([^<]+)</loc>", xml):
        url = url.strip()
        if not url.startswith(PREFIX) or "/" in url[len(PREFIX):]:
            continue
        slug = url[len(PREFIX):]
        # The onshore power line of an offshore wind farm ("mantereen sähkönsiirto") is land work only: left out.
        if MARINE_SLUG.search(slug) and not INLAND.search(slug) and not ONSHORE_SLUG.search(slug) \
                and (not FOREIGN.search(slug) or "estlink" in slug):
            out.append(url)
    return list(dict.fromkeys(out))


def gloss(title: str, slug: str = "") -> str:
    both = f"{title} {slug.replace('-', ' ')}"
    if ONSHORE_PART.search(both):
        return "onshore power line on the mainland for an offshore wind farm (land works only)"
    return "; ".join(dict.fromkeys(g for rx, g in GLOSS if rx.search(both)))


def parse_page(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    main = soup.find("main") or soup
    h1 = main.find("h1")
    title = clean(h1.get_text(" ")) if h1 else ""
    parts = []
    for x in main.find_all(["h2", "h3", "p", "li"]):
        s = clean(x.get_text(" "))
        if s == "Julkaisija":
            break
        parts.append((x.name, s))
    text = " ".join(s for _, s in parts)
    stage = "registered"
    for name, s in parts:                      # the first stage heading on the page is the newest stage
        if name in ("h2", "h3"):
            hit = next((label for rx, label in STAGE_WORDS if rx.search(s)), None)
            if hit:
                stage = hit
                break
    dates = fi_dates(text)
    deadline = None
    m = re.search(r"(viimeistään|mennessä|asti)[^.]{0,40}?(\d{1,2}\.\d{1,2}\.20\d{2})|(\d{1,2}\.\d{1,2}\.20\d{2})[^.]{0,20}"
                  r"(mennessä|asti)", text, re.I)
    if m:
        deadline = (fi_dates(m.group(0)) or [None])[0]
    body = re.sub(r"^(Tausta|Hankkeen kuvaus|Hanke)\s+", "", text)
    app = re.search(r"\b([A-ZÅÄÖ][\w&.\-]*(?: [A-ZÅÄÖ&][\w&.\-]*){0,4} (?:Oy|Oyj|Ab|AB|As|AS|Ltd|GmbH))\b", body)
    return {"title": title, "text": text[:6000], "last_date": max(dates) if dates else None,
            "first_date": min(dates) if dates else None, "stage": stage, "deadline": deadline,
            "applicant": clean(app.group(1)) if app else ""}


class FISykeSource(Source):
    name = "fi_syke"
    country = "FI"

    def fetch(self) -> Iterator[Item]:
        urls = []
        for sm in SITEMAPS:
            try:
                urls += sitemap_projects(self.get_list(sm).decode("utf-8", "replace"))
            except Blocked as e:
                self.log.append(f"STOPPED: {e}")
                return
        since = (date.today() - timedelta(days=int(self.conf.get("lookback_days", 1095)))).isoformat()
        kept = 0
        for url in urls:
            try:
                html = self.client.get(url).decode("utf-8", "replace")
            except Blocked as e:
                self.log.append(f"STOPPED: {e}")
                return
            except Exception as e:
                self.log.append(f"skipped {url}: {type(e).__name__}")
                continue
            p = parse_page(html)
            if not p["title"] or not p["last_date"] or p["last_date"] < since:
                continue
            kept += 1
            yield self.make_item(url, p)
        self.log.append(f"{len(urls)} marine-named assessment pages, {kept} with activity since {since}")

    def make_item(self, url: str, p: dict) -> Item:
        slug = url.rsplit("/", 1)[-1]
        g = gloss(p["title"], slug)
        text = clean(f"{p['title']}. Environmental impact assessment (YVA), Finland, Baltic Sea coast. {g}. "
                     f"{('Developer: ' + p['applicant'] + '. ') if p['applicant'] else ''}{p['text']}")
        return Item(source=self.name, item_id=slug[:80], url=url, title=p["title"], language="fi",
                    country=self.country, proponent=p["applicant"] or "unknown",
                    project_type_raw="Environmental impact assessment (YVA)",
                    date_posted=p["first_date"], comment_deadline=p["deadline"], status_raw=p["stage"],
                    full_text=text, extra={"quotes": False, "last_activity": p["last_date"], "gloss": g})
