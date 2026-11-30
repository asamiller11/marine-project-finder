"""United States, Louisiana: Office of Coastal Management public notices (Department of Conservation and Energy).

One public list page (robots.txt allows it): https://www.dce.louisiana.gov/page/coastal-management-public-notices
Each line of the "Coastal Use Permit" section gives the permit number, the applicant, the project title, the parish,
the notice date and the last day for comments. The "Consistency" section is read the same way when it has lines.

What is NOT read: every line links to documents on sonlite.dnr.state.la.us (SONRIS), whose robots.txt disallows all
automated readers (checked 2026-11-29), so the cards hold only the list line and a link. Shown with no quotes.

Noise (owner, 2026-11-29): a private person's own pier, boat house or bulkhead is left out, and so is the person's
name; oil and gas well, flowline and pipeline lines are left out. Marsh creation is capped by the soft-habitat rule
in mpf/assess.py, as for every source.

OFF by default (settings.yaml sources.la_coastal.enabled). Not in the weekly update until the owner approves it.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Iterator

from bs4 import BeautifulSoup

from mpf.http import Blocked
from mpf.models import Item
from mpf.sources.base import Source
from mpf.textutil import clean

PAGE = "https://www.dce.louisiana.gov/page/coastal-management-public-notices"
SECTIONS = ("Coastal Use Permit", "Consistency")

# Oil and gas lines: wells, flowlines, pipelines, saltwater disposal. Not marine construction.
OIL_GAS = re.compile(r"\b(well|wells|flowlines?|pipelines?|SWD|strat well|location & flowlines|field)\b", re.I)
_TITLE = re.compile(r"^(?:Mr|Mrs|Ms|Dr)\.?\s", re.I)


def _date(text: str) -> str | None:
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", text or "")
    return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}" if m else None


def private_person(name: str) -> bool:
    """An applicant who is a private person ("Mr. Mark Pratt", "Kurt Brignac", "Marc REA"), not a firm or body."""
    from mpf.ai_summary import _person
    from mpf.stakeholders import is_org
    n = clean(name).strip(" ,.")
    if not n:
        return False
    if _TITLE.match(n):
        return True
    if is_org(n) or re.search(r"\b(Parish|Police Jury|Government|Commission|District|Department|Port|City|Town|"
                              r"Village|State|Authority|Board|Company|Corp|LLC|L\.L\.C|Inc|LP|Ltd|Farm|Yard)\b", n, re.I):
        return False
    from mpf.ai_summary import NOT_A_PERSON
    words = n.split()
    if re.match(r"^[A-Z]{2,}\b", words[0]) and len(words) > 1 and not re.match(r"^[A-Z][a-z]", words[1]) \
            or re.match(r"^[A-Z]{2,}-", words[0]):
        return False                   # starts with an acronym: "USAG-West Point"
    if NOT_A_PERSON.search(n) or re.search(r"(ics|ing|tion|tions|ies|ers|ware|works|tech|ment)$", words[-1], re.I):
        return False                   # "Green Wave Robotics", "Warren Paving", "Hilcorp Energy"
    if 2 <= len(words) <= 3 and all(re.match(r"^[A-Z][A-Za-z'’\-]*$", w) for w in words):
        return True                    # two or three name words, no company word ("Marc REA", "Kurt Brignac")
    return _person(n)


def safe_doc_url(href: str) -> str:
    """Only an https link to the state's SONRIS server is kept as the card's link; anything else falls back to the
    list page (a link copied from a page must never become a javascript: or other link on our site)."""
    from urllib.parse import urlparse
    u = urlparse((href or "").strip())
    return href.strip() if u.scheme == "https" and u.netloc == "sonlite.dnr.state.la.us" else ""


def parse_page(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for btn in soup.find_all("button", class_="clps-trigger"):
        section = clean(btn.get_text())
        if section not in SECTIONS:
            continue
        body = btn.find_next_sibling(class_="clps-body")
        if body is None:
            continue
        for p in body.find_all("p"):
            text = clean(p.get_text(" "))
            m = re.match(r"^(P\d{8})\s*,\s*(.+)$", text)
            if not m:
                continue
            permit, rest = m.group(1), m.group(2)
            links = [a for a in p.find_all("a", href=True)]
            title_a = next((a for a in links if "redirectUrl" in a["href"]), None)
            # The line reads "applicant, title, parish, Notice Date ...". The applicant can hold commas
            # ("Romero Landfill, LLC"), so it is everything before the title.
            head = re.split(r",\s*(?:[A-Z][\w. ]+? Parish\s*,\s*)?Notice Date", rest, 1)[0]
            if title_a and clean(title_a.get_text(" ")) in head:
                title = clean(title_a.get_text(" "))
                applicant = head[:head.rfind(title)]
            else:
                head = re.sub(r",\s*[A-Z][\w. ]+? Parish\s*$", "", head)
                applicant, _, title = head.rpartition(",")
                title_a = None
            applicant, title = applicant.strip(" ,"), title.strip(" ,")
            parish = re.search(r"([A-Z][\w. ]+? Parish)\b", rest[len(applicant):])
            notice = re.search(r"Notice Date\s*(\d{1,2}/\d{1,2}/\d{4})", rest)
            until = re.search(r"comments?(?: until)?\s*(\d{1,2}/\d{1,2}/\d{4})", rest, re.I)
            out.append({"section": section, "permit": permit, "applicant": applicant, "title": title,
                        "parish": parish.group(1) if parish else "",
                        "notice_date": _date(notice.group(1)) if notice else None,
                        "comment_deadline": _date(until.group(1)) if until else None,
                        "doc_url": safe_doc_url(title_a["href"]) if title_a else ""})
    return out


class LACoastalSource(Source):
    name = "la_coastal"
    country = "US"

    def fetch(self) -> Iterator[Item]:
        try:
            html = self.client.get(PAGE, list_page=True).decode("utf-8", "replace")
        except Blocked as e:
            self.log.append(f"STOPPED: {e}")
            return
        rows = parse_page(html)
        private = [r for r in rows if private_person(r["applicant"])]
        oil = [r for r in rows if r not in private and OIL_GAS.search(r["title"])]
        keep = [r for r in rows if r not in private and r not in oil]
        self.log.append(f"{len(rows)} notices on the page: {len(private)} private person's own works and {len(oil)} "
                        f"oil and gas lines left out, {len(keep)} kept")
        for r in keep:
            yield self.make_item(r)

    def make_item(self, r: dict) -> Item:
        where = f"{r['parish']}, Louisiana" if r["parish"] else "Louisiana coastal zone"
        kind = "Coastal Use Permit application" if r["section"] == "Coastal Use Permit" else "Federal consistency review"
        text = (f"{r['title']}. {kind} {r['permit']} by {r['applicant']}, {where}. Public notice "
                f"{r['notice_date'] or ''}; comments until {r['comment_deadline'] or 'not stated'}. "
                f"Louisiana coastal zone.")
        return Item(source=self.name, item_id=r["permit"], url=r["doc_url"] or PAGE, title=r["title"], language="en",
                    country=self.country, province="Louisiana", proponent=r["applicant"],
                    project_type_raw=kind, date_posted=r["notice_date"], comment_deadline=r["comment_deadline"],
                    status_raw="public notice: comments open" if r["comment_deadline"] and
                    r["comment_deadline"] >= datetime.now().date().isoformat() else "public notice",
                    full_text=text,
                    extra={"parish": r["parish"], "section": r["section"], "list_url": PAGE,
                           "quotes": False})
