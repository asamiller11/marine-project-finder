"""Greece: Diavgeia (Δι@ύγεια), the national register where every public body posts its decisions.

Open-data search API (robots.txt allows it, checked 2026-11-30):
  https://diavgeia.gov.gr/luminapi/opendata/search/advanced?q=subject:"<word>"&from_issue_date=...&size=100
One request per Greek keyword per weekly run (about a dozen). Each hit is a decision's metadata (subject line, type,
date, issuing body); we never download the decision documents.

Licence (checked 2026-12-01, https://diavgeia.gov.gr/termsOfUse, points 3 and 4): the site's content is under the
Greek Creative Commons Attribution 4.0 licence (CC BY 4.0), and public-sector documents may be reused, including for
commercial purposes, without permission or payment (Law 3448/2006), always naming the source. Personal data in
decisions may not be reused (Law 3861/2010 and data protection law): we keep no person names and skip payment,
staffing and contract-of-employment decisions, where names appear. The owner also reports permission granted
(2026-11-30); the reply is to be filed in settings.yaml.

Kept: works, study and environmental decisions whose subject names marine works (breakwaters, port works, piers,
fishing shelters, coastal protection, dredging, subsea cables and island interconnections, offshore wind). Several
decisions about one project (study award, supervisor, approval) are merged into one item by the project title in
«...». No quotes; our own description; credit "Source: Diavgeia" and a link to the decision.
Subjects are in Greek. Our text adds a short English gloss of the subject's own words so the rules can score it.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Iterator
from urllib.parse import quote

from mpf.http import Blocked
from mpf.models import Item
from mpf.sources.base import Source
from mpf.textutil import clean

API = "https://diavgeia.gov.gr/luminapi/opendata/search/advanced?q={q}&from_issue_date={since}&size=100&page=0"
VIEW = "https://diavgeia.gov.gr/decision/view/{ada}"

# Greek search words (subject field, one API request each), and the English gloss each specific phrase adds.
# Search words can be broad; a gloss is added only for the specific phrase (matched on accent-free lower case).
SEARCH_WORDS = ["κυματοθραύστ", "λιμενικ", "προβλήτ", "αλιευτικό καταφύγιο", "προστασία ακτής", "διάβρωση ακτής",
                "παράκτια διάβρωση", "βυθοκόρηση", "υποβρύχιο καλώδιο", "υποβρυχίων καλωδίων", "ηλεκτρική διασύνδεση",
                "θαλάσσιο αιολικό", "κρηπίδωμα", "λιμενοβραχίονα"]
GLOSSES = [
    (r"κυματοθραυστ|λιμενοβραχιον", "breakwater in the sea"),
    (r"λιμενικ\w* (εργ|εγκαταστασ|εργασ)|λιμεν\w* \w*(επεκτασ|αναβαθμ)|επεκτασ\w* (του )?λιμεν", "port works in the sea"),
    (r"(πλωτ\w* )?προβλητ", "pier or jetty in the sea"),
    (r"αλιευτικ\w* καταφυγι", "fishing harbour (shelter) works on the coast"),
    (r"κρηπιδωμ|κρηπιδοτοιχ", "quay wall in a harbour"),
    (r"προστασι\w* (της )?ακτ|διαβρωσ\w* (της )?ακτ|παρακτι\w* διαβρωσ|θωρακισ\w* (της )?ακτ",
     "coastal protection works on the shoreline"),
    (r"βυθοκορ", "dredging of the seabed"),
    (r"υποβρυχι\w* καλωδι", "subsea power cable in the sea"),
    # "Electrical interconnection" alone is also an onshore wind or solar farm's grid connection: only with an island
    # group named in the same subject.
    (r"(ηλεκτρικ\w* )?διασυνδεσ\w*[^.;]{0,80}(νησ|κυκλαδ|δωδεκαν|κρητ|κω |κως|ροδο|ρoδου|λεσβ|χιο|σαμο|ηπειρωτικ\w* συστημα)",
     "power interconnection of islands by subsea cable"),
    (r"(θαλασσι|υπερακτι)\w* αιολικ", "offshore wind farm at sea"),
]
# The subject must name works: a project, study, construction, extension, repair, protection or maintenance.
WORKS = re.compile(r"\bεργ(ο|ου|ων|α)\b|μελετ|κατασκευ|επεκτασ|αποκαταστασ|ανακατασκευ|βελτιωσ|ενισχυσ|προστασ|"
                   r"θωρακισ|συντηρησ|αναβαθμ|εργασι|βυθοκορ|περιβαλλοντικ\w* ορ")
KEYWORDS = [(w, "") for w in SEARCH_WORDS]          # kept for callers that list the search words
# Decision types with project facts: works and studies (2.4.x), assignments (Δ.1), approvals and environmental
# terms (Δ.2.x). Payments (Β.x), staff and contracts of employment (Γ.x) are skipped: they hold personal data.
KEEP_TYPES = re.compile(r"^(2\.4\.|Δ\.)")
# Subjects that are not about building anything.
NOT_WORKS = re.compile(r"φωτοσημανσ|παραβολο|πληρωμ|ενταλμα|μισθοδοσ|υπερωρ|καθαρισμ|απολυμανσ|ναυαγοσωστ|"
                       r"ενοικ|μισθωσ|καντινα|παραχωρησ|ομπρελ|ξαπλωστρ|φυλαξ|ασφαλει|δρομολογ|ακτοπλο|μουσει|"
                       r"ηλεκτροκιβωτ|υδρευσ|αντλι|φωτισμ|υποσταθμ|η/ζ|ηλεκτροπαραγωγ|περιφραξ|παιδικ|σκαλες|καταδυτικ|"
                       r"αιολικ\w* σταθμ|φωτοβολταικ|αιολικο παρκο", re.I)   # matched on plain() text
# A cable or "interconnection" subject must be about power and the sea.
CABLE_OK = re.compile(r"ηλεκτρ|αδμηε|ιπτο|νησ|θαλασσ|υποβρυχι", re.I)       # matched on plain() text
TITLE = re.compile(r"[«\"“]([^»\"”]{8,250})[»\"”]")


def subject_key(subject: str) -> str:
    m = TITLE.search(subject or "")
    base = m.group(1) if m else subject
    return re.sub(r"\W+", " ", plain(base)).strip()[:60]        # accent-free, first words: quote marks and cut-offs vary


def plain(text: str) -> str:
    """Lower case without accents: Greek capitals carry none ("ΚΥΜΑΤΟΘΡΑΥΣΤΗ" = "κυματοθραύστη")."""
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", (text or "").lower()) if unicodedata.category(c) != "Mn")


def gloss(subject: str) -> str:
    s = plain(subject)
    return "; ".join(dict.fromkeys(g for rx, g in GLOSSES if re.search(rx, s)))


def keep(d: dict) -> bool:
    subj = d.get("subject") or ""
    if not KEEP_TYPES.match(d.get("decisionTypeId") or ""):
        return False
    if NOT_WORKS.search(plain(subj)) or str(d.get("privateData")) == "True":
        return False
    return bool(gloss(subj)) and bool(WORKS.search(plain(subj)))


def _day(ms) -> str | None:
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).date().isoformat()
    except (TypeError, ValueError):
        return None


class GRDiavgeiaSource(Source):
    name = "gr_diavgeia"
    country = "GR"

    def fetch(self) -> Iterator[Item]:
        since = (date.today() - timedelta(days=int(self.conf.get("lookback_days", 180)))).isoformat()
        found: dict[str, dict] = {}
        for word in SEARCH_WORDS:
            url = API.format(q=quote(f'subject:"{word}"'), since=since)
            try:
                data = json.loads(self.get_list(url).decode("utf-8", "replace"))
            except Blocked as e:
                self.log.append(f"STOPPED: {e}")
                return
            except ValueError:
                self.log.append(f"skipped '{word}': not JSON")
                continue
            for d in data.get("decisions") or []:
                if d.get("ada") and keep(d):
                    found.setdefault(d["ada"], d)
        # Merge decisions about one project; the newest decision is the item, older ones are listed as history.
        groups: dict[str, list[dict]] = {}
        for d in found.values():
            groups.setdefault(subject_key(d["subject"]), []).append(d)
        self.log.append(f"{len(found)} marine works decisions since {since}, {len(groups)} projects")
        for ds in groups.values():
            ds.sort(key=lambda d: int(d.get("issueDate") or 0), reverse=True)
            yield self.make_item(ds)

    def make_item(self, ds: list[dict]) -> Item:
        d = ds[0]
        subj = clean(d.get("subject") or "")
        m = TITLE.search(subj)
        # The quoted project title, unless it is only a name (a place or a person's role); then the whole subject.
        title = clean(m.group(1)) if m and len(m.group(1)) >= 25 and gloss(m.group(1)) else subj[:200]
        g = gloss(" ".join(x.get("subject") or "" for x in ds))
        text = clean(f"{title}. Greek public decision on marine works, Greece, coast and sea. {g}. "
                     f"Decision subject: {subj}. {len(ds)} related decision(s) on Diavgeia.")
        first = min((_day(x.get("issueDate")) for x in ds if _day(x.get("issueDate"))), default=None)
        return Item(source=self.name, item_id=d["ada"], url=VIEW.format(ada=d["ada"]), title=title, language="el",
                    country=self.country, project_type_raw=f"Diavgeia decision type {d.get('decisionTypeId')}",
                    date_posted=first, status_raw="decision published: works or study in preparation",
                    full_text=text,
                    extra={"quotes": False, "ada_list": [x["ada"] for x in ds], "organization_id": d.get("organizationId"),
                           "gloss": g, "latest_decision": _day(d.get("issueDate"))})
