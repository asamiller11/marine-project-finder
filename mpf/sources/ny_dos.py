"""United States, New York: Department of State federal consistency public notices (F-YYYY-NNNN).

One public page (robots.txt allows it): https://dos.ny.gov/public-notices, section "Consistency Review". The notices
are issued weekly and only the latest few stay on the page. Each gives the file number, the date of issuance, what
is proposed and where, the stated purpose and the last day for comments. The page's disclaimer sets no limit on
reuse (checked 2026-11-29). Each card links to the notice's own page (https://dos.ny.gov/f-YYYY-NNNN), which is not
read.

Noise and privacy (owner, 2026-11-29): a private person's own dock, pier or bulkhead (the applicant is a person, the
work is "on behalf of" a person, or it is for "the owner's property" or a residence) is left out, so no private
person's name is stored. Freshwater sites (Great Lakes, inland rivers above the tide) fall to the marine gate.

OFF by default (settings.yaml sources.ny_dos.enabled). Not in the weekly update until the owner approves it.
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

PAGE = "https://dos.ny.gov/public-notices"
NOTICE = re.compile(r"Public Notice\s*[–-]\s*(F-\d{4}-\d{4})")
RESIDENTIAL = re.compile(r"\b(owner['’]s property|residential|residence|single[- ]family|private (?:dock|pier|residence)|"
                         r"homeowner)\b", re.I)
CARE_OF = re.compile(r"\s*\bc/o\s+(?:Mr\.?\s+|Ms\.?\s+|Mrs\.?\s+)?[A-Z][\w'’.\-]+(?:\s+[A-Z]\.(?=\s))?(?:\s+[A-Z][\w'’\-]+){0,2}")
COUNTY = re.compile(r"\b([A-Z][a-z]+(?: [A-Z][a-z]+)?) County\b")


def _date(text: str) -> str | None:
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(clean(text), fmt).date().isoformat()
        except ValueError:
            pass
    return None


def section_text(html: str) -> str:
    """The plain text of the "Consistency Review" section only."""
    soup = BeautifulSoup(html, "html.parser")
    for h in soup.find_all("h2"):
        if clean(h.get_text()) == "Consistency Review":
            sec = h.find_parent("section") or h.parent
            return clean(sec.get_text(" "))
    return ""


def parse_page(html: str) -> list[dict]:
    text = section_text(html)
    marks = list(NOTICE.finditer(text))
    out = []
    for i, m in enumerate(marks):
        chunk = text[m.start(): marks[i + 1].start() if i + 1 < len(marks) else len(text)]
        fid = m.group(1)
        issued = re.search(r"Date of Issuance\s*[–-]\s*([A-Z][a-z]+ \d{1,2}, \d{4})", chunk)
        what = re.search(r"\bIn " + re.escape(fid) + r",?\s*(.+?)(?=The applicant[’']s consistency certification|$)", chunk)
        # A contact person named "c/o <name>" is never stored (owner, 2026-11-29: no private names).
        body = CARE_OF.sub("", clean(what.group(1))) if what else ""
        body = re.sub(r"^\((?:DA|DOD|DON|USACE)\),?\s*", "", body)
        if not body:
            continue
        who = re.match(r"(.+?)\s+(?:is|are) proposing\b|(.+?)\s+proposes\b", body)
        applicant = re.sub(r"^the\s+", "", clean((who.group(1) or who.group(2)) if who else "").strip(" ,"))
        deadline = re.search(r"no later than.{0,200}?,\s*or\s*([A-Z][a-z]+ \d{1,2}, \d{4})", chunk)
        county = COUNTY.search(body)
        out.append({"file": fid, "issued": _date(issued.group(1)) if issued else None, "text": body,
                    "applicant": applicant, "county": county.group(1) if county else "",
                    "comment_deadline": _date(deadline.group(1)) if deadline else None,
                    "url": f"https://dos.ny.gov/{fid.lower()}"})
    return out


def private_work(r: dict) -> bool:
    """A private person's own works: left out, with the person's name (owner, 2026-11-29)."""
    from mpf.sources.la_coastal import private_person
    behalf = re.search(r"\bon behalf of\s+([A-Z][\w'’.\- ]{2,60}?)(?=,|\s+is\b|\s+are\b)", r["text"])
    return private_person(r["applicant"]) or bool(behalf and private_person(behalf.group(1))) \
        or bool(RESIDENTIAL.search(r["text"]))


def title_for(r: dict) -> str:
    """A short title from the proposal: "<what is proposed>, <place>"."""
    m = re.search(r"(?:proposing|proposes) (?:to )?(.+?)(?:\.\s+[A-Z(]|\.$|$)", r["text"])
    what = clean(m.group(1)) if m else r["text"][:120]
    what = what[0].upper() + what[1:] if what else r["file"]
    where = f", {r['county']} County" if r["county"] else ""
    return (what[:110].rsplit(" ", 1)[0] + "..." if len(what) > 110 else what) + where + f" ({r['file']})"


class NYDOSSource(Source):
    name = "ny_dos"
    country = "US"

    def fetch(self) -> Iterator[Item]:
        try:
            html = self.client.get(PAGE, list_page=True).decode("utf-8", "replace")
        except Blocked as e:
            self.log.append(f"STOPPED: {e}")
            return
        rows = parse_page(html)
        private = [r for r in rows if private_work(r)]
        keep = [r for r in rows if r not in private]
        self.log.append(f"{len(rows)} consistency notices on the page: {len(private)} private person's own works left "
                        f"out, {len(keep)} kept")
        for r in keep:
            yield self.make_item(r)

    def make_item(self, r: dict) -> Item:
        today = datetime.now().date().isoformat()
        return Item(source=self.name, item_id=r["file"], url=r["url"], title=title_for(r), language="en",
                    country=self.country, province="New York", proponent=r["applicant"] or "unknown",
                    project_type_raw="Federal consistency review (Coastal Zone Management Act)",
                    date_posted=r["issued"], comment_deadline=r["comment_deadline"],
                    status_raw="public notice: comments open" if (r["comment_deadline"] or "") >= today
                    else "public notice",
                    full_text=f"{r['text']} New York State coastal zone. Federal consistency review {r['file']}.",
                    extra={"county": r["county"], "list_url": PAGE})
