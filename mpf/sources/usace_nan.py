"""United States: US Army Corps of Engineers, New York District, regulatory public notices (owner, 2026-11-30; the
office said yes, exact words to be filed in settings.yaml).

One list page: https://www.nan.usace.army.mil/Missions/Regulatory/Public-Notices/ . Each entry links to a notice page
(/Media/Public-Notices/Article/<id>/...) whose title starts with the permit number (NAN-YYYY-NNNNN-XXX). Only the
list is read: number, title, posted date and comment deadline, plus a link to the notice. The District covers the
tidal Hudson, New York Harbor, Long Island and northern New Jersey; inland and Great Lakes sites fall to the marine
gate.

Status on 2026-11-29: every Army Corps district's robots.txt answered HTTP 403 (an Akamai access-denied page), so
this reader has never seen the real page. When the site refuses us, the reader stops at once, asks nothing more
that run, and the weekly update carries on with the other sources and reports it. We never work around a block.
The parser follows the standard Army Corps (DVIDS) article list layout and is checked only on a made-up sample.

No quotes on the site (config/coverage.yaml quotes_allowed: false) until the owner decides.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Iterator
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from mpf.http import Blocked
from mpf.models import Item
from mpf.sources.base import Source
from mpf.textutil import clean

PAGE = "https://www.nan.usace.army.mil/Missions/Regulatory/Public-Notices/"
HOST = "www.nan.usace.army.mil"
PERMIT = re.compile(r"\b(NAN-\d{4}-\d{3,6}(?:-[A-Z0-9]{2,6})?)\b")


def _date(text: str) -> str | None:
    t = clean(text or "")
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", t)
    if m:
        return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%b. %d, %Y"):
        m = re.search(r"[A-Z][a-z]{2,8}\.? \d{1,2}, \d{4}", t)
        if m:
            try:
                return datetime.strptime(m.group(0).replace(".", ""), fmt.replace(".", "")).date().isoformat()
            except ValueError:
                continue
    return None


def safe_notice_url(href: str) -> str:
    """Only an https link to the District's own notice articles is kept (never javascript: or another site)."""
    u = urljoin(PAGE, (href or "").strip())
    p = urlparse(u)
    return u if p.scheme == "https" and p.netloc == HOST and "/Media/Public-Notices/Article/" in p.path else ""


def parse_page(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        url = safe_notice_url(a["href"])
        if not url or url in seen:
            continue
        title = clean(a.get_text(" "))
        if not title:
            continue
        seen.add(url)
        box = a.find_parent(["li", "article", "div"]) or a
        around = clean(box.get_text(" "))
        permit = PERMIT.search(f"{title} {around}")
        posted = re.search(r"(?:Posted|Published|Date)[:\s]+([^|]{6,30})", around, re.I)
        expires = re.search(r"(?:Expiration|Expires|Comment(?:s)? (?:due|deadline|period ends?))(?:\s+date|\s+on)?\s*:?\s*"
                            r"([0-9]{1,2}/[0-9]{1,2}/[0-9]{4}|[A-Z][a-z]{2,8}\.? \d{1,2}, \d{4})", around, re.I)
        out.append({"url": url, "title": title, "permit": permit.group(1) if permit else "",
                    "posted": _date(posted.group(1)) if posted else None,
                    "comment_deadline": _date(expires.group(1)) if expires else None})
    return out


class USACENANSource(Source):
    name = "usace_nan"
    country = "US"

    def fetch(self) -> Iterator[Item]:
        try:
            html = self.get_list(PAGE).decode("utf-8", "replace")
        except Blocked as e:
            self.log.append(f"STOPPED: {e}")
            return
        rows = parse_page(html)
        self.log.append(f"{len(rows)} notices on the list page")
        for r in rows:
            yield self.make_item(r)

    def make_item(self, r: dict) -> Item:
        title = re.sub(r"^\s*(?:Public Notice\s*[:\-–]\s*)?", "", r["title"])
        item_id = r["permit"] or r["url"].rstrip("/").rsplit("/", 2)[-2]
        deadline = r["comment_deadline"]
        text = (f"{title}. US Army Corps of Engineers, New York District, public notice {r['permit']}. Posted "
                f"{r['posted'] or 'date not stated'}; comments until {deadline or 'not stated'}.")
        return Item(source=self.name, item_id=item_id, url=r["url"], title=title, language="en",
                    country=self.country, province="New York", project_type_raw="Department of the Army permit public notice",
                    date_posted=r["posted"], comment_deadline=deadline,
                    status_raw="public notice: comments open" if deadline and deadline >= date.today().isoformat()
                    else "public notice", full_text=text,
                    extra={"permit": r["permit"], "list_url": PAGE, "quotes": False})
