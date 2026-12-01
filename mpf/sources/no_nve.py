"""Norway: NVE (Norwegian Water Resources and Energy Directorate) licensing cases (konsesjonssaker).

NVE's case list page (https://www.nve.no/konsesjon/konsesjonssaker/) loads its rows from one JSON address that
robots.txt allows: /umbraco/api/license/getall. We read two case types, once a week:
  A-1 "Nett" (grid: power lines and subsea power cables, "sjøkabel") and A-9 "Havvind" (offshore wind).
Hydropower (V-1) is freshwater and is not read.

Kept: offshore wind cases, and grid cases whose title names a subsea cable, a crossing of a sound or fjord, a quay,
a landfall or a cable abroad. Withdrawn, refused and rejected cases are left out, and so are cases last changed more
than `lookback_days` ago (default three years) unless a hearing deadline is still ahead.

Use: permission reported granted by the owner (2026-11-30); the reply is to be filed in settings.yaml. Owner's rules
for every approved source: no quotes, our own description from the facts (title, place, type, stage, dates,
applicant), a credit line and a link to the case on every card.
The list gives titles only, in Norwegian. Our text adds a short English gloss of the title's own words (for example
"sjøkabel" = "subsea power cable") so the rules can score it; nothing else is translated or invented.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from typing import Iterator

from mpf.http import Blocked
from mpf.models import Item
from mpf.sources.base import Source
from mpf.textutil import clean

API = "https://www.nve.no/umbraco/api/license/getall?filterText=&type={type}&pageNumber=1&pageSize=100000"
CASE_URL = "https://www.nve.no/konsesjon/konsesjonssaker/konsesjonssak?id={id}&type={type}"
LIST_URL = "https://www.nve.no/konsesjon/konsesjonssaker/"
TYPES = ("A-1", "A-9")

# A sound or fjord counts only when the title says a line or cable goes over it ("over Ofotfjorden", "kabel ... sundet").
CROSSING = re.compile(r"\bover \w*(sundet|fjorden)\b|kabel\w*\b[^,;]{0,40}(sundet|fjorden)\b|^\w*sundet, \d+ kV", re.I)
MARINE_TITLE = re.compile(r"sjøkab|havkab|havvind|offshore|utenlands|mellomlands|ilandføring|landtak|"
                          r"\bkai(anlegg)?\b|Nordsjø|Barentshav", re.I)
# Shore power for ships ("landstrøm") is an electrical hook-up at an existing quay, not marine construction.
NOT_MARINE = re.compile(r"\blandstrøm|ladeanlegg|transformatorstasjon$|\bjordkabel\b", re.I)

# Title words -> a short English gloss (facts from the title, so the scoring rules can read them).
GLOSS = [
    (re.compile(r"sjøkab|havkab", re.I), "subsea power cable in the sea"),
    (re.compile(r"havvind|offshore", re.I), "offshore wind project at sea"),
    (re.compile(r"utenlands|mellomlands", re.I), "power interconnector to another country"),
    (re.compile(r"ilandføring|landtak", re.I), "cable landfall on the coast"),
    (re.compile(r"\bkai(anlegg)?\b", re.I), "quay facility on the coast"),
    (re.compile(r"\bover \w*sundet\b|kabel\w*\b[^,;]{0,40}sundet\b|^\w*sundet, \d+ kV", re.I),
     "power line or cable crossing a sound (sea strait)"),
    (re.compile(r"\bover \w*fjorden\b|kabel\w*\b[^,;]{0,40}fjorden\b", re.I),
     "power line or cable crossing a fjord (sea inlet)"),
]

STAGES = {
    "melding": "notification: early stage, not yet applied",
    "utredningsprogram fastsatt": "under review: impact assessment programme set",
    "søknad": "under review: application received",
    "høring": "consultation: public hearing",
    "innstilling til ed": "under review: recommendation sent to the Ministry, decision pending",
    "klage mottatt": "under review: appeal received",
    "klage oversendt ed": "under review: appeal sent to the Ministry",
    "konsesjon gitt": "licence granted: decision made",
    "vedtak stadfestet av ed": "licence confirmed by the Ministry: decision made",
    "annet vedtak": "decision made",
    "vedtak om endring av vilkår/frister/ytelse": "change to conditions: decision made",
}
DEAD = re.compile(r"trukket|avvist|avslått|stilt i bero", re.I)


def _d(v) -> str | None:
    return v[:10] if isinstance(v, str) and re.match(r"(19|20)\d{2}-\d{2}-\d{2}", v) else None   # 0001-01-01 = none


def keep(row: dict, today: date, lookback_days: int = 1095) -> bool:
    title = row.get("Tittel") or ""
    if DEAD.search(row.get("Stadium") or ""):
        return False
    first_type = (row.get("Type") or "").split(",")
    if "A-9" not in first_type and not MARINE_TITLE.search(title) and not CROSSING.search(title):
        return False
    if NOT_MARINE.search(title) and not re.search(r"sjøkab|havvind|offshore", title, re.I):
        return False
    deadline = _d(row.get("Hoeringsfrist"))
    if deadline and deadline >= today.isoformat():
        return True
    when = _d(row.get("Dato")) or ""
    return when >= (today - timedelta(days=lookback_days)).isoformat()


def gloss(title: str, offshore_wind_case: bool = False) -> str:
    out = [g for rx, g in GLOSS if rx.search(title or "")]
    if offshore_wind_case:
        out.insert(0, "offshore wind project at sea")
    return "; ".join(dict.fromkeys(out))


class NONVESource(Source):
    name = "no_nve"
    country = "NO"

    def fetch(self) -> Iterator[Item]:
        rows, seen = [], set()
        for t in TYPES:
            try:
                data = json.loads(self.get_list(API.format(type=t)).decode("utf-8-sig", "replace"))
            except Blocked as e:
                self.log.append(f"STOPPED: {e}")
                return
            for r in data.get("Licenses") or []:
                if r.get("SoknadId") not in seen:
                    seen.add(r.get("SoknadId"))
                    rows.append(r)
        today = date.today()
        lookback = int(self.conf.get("lookback_days", 1095))
        kept = [r for r in rows if keep(r, today, lookback)]
        self.log.append(f"{len(rows)} grid and offshore wind cases, {len(kept)} marine and current")
        for r in kept:
            yield self.make_item(r)

    def make_item(self, r: dict) -> Item:
        title = clean(r.get("Tittel") or "")
        types = (r.get("Type") or "A-1").split(",")
        stage = (r.get("Stadium") or "").strip()
        status = STAGES.get(stage.lower(), stage or "unknown")
        kind = "Offshore wind licensing case" if "A-9" in types else "Grid licensing case (power line or cable)"
        where = ", ".join(x for x in (clean(r.get("Kommune") or ""), clean(r.get("Fylke") or "")) if x)
        deadline = _d(r.get("Hoeringsfrist"))
        text = clean(f"{title}. {kind}, Norway. Applicant: {r.get('Tiltakshaver') or 'not stated'}. Place: "
                     f"{where or 'not stated'}. Stage: {stage}. {gloss(title, 'A-9' in types)}. "
                     f"{'Hearing deadline ' + deadline + '.' if deadline else ''}")
        return Item(source=self.name, item_id=str(r.get("SoknadId")),
                    url=CASE_URL.format(id=r.get("SoknadId"), type=types[0]), title=title, language="no",
                    country=self.country, province=clean(r.get("Fylke") or "") or "unknown",
                    proponent=clean(r.get("Tiltakshaver") or "") or "unknown", project_type_raw=kind,
                    date_posted=_d(r.get("Dato")), comment_deadline=deadline,
                    status_raw=status, full_text=text,
                    extra={"municipality": r.get("Kommune"), "stage_nve": stage, "list_url": LIST_URL,
                           "quotes": False, "nve_type": r.get("Type")})
