"""United Kingdom, England and Wales: Planning Inspectorate, Nationally Significant Infrastructure Projects (NSIPs).

One CSV of every project the Planning Inspectorate handles (robots.txt allows it, checked 2026-11-30):
https://national-infrastructure-consenting.planninginspectorate.gov.uk/api/applications-download
Columns: reference, name, applicant, type, region, location, grid reference, GPS, stage, description and dates.

Licence: Crown copyright, Open Government Licence v3.0 (reuse, including commercial, with the credit line
"Contains public sector information licensed under the Open Government Licence v3.0"). Owner (2026-11-30): no
quotes from any new source; cards describe the project in our own words from the facts in the table.

MAJOR PROJECTS ONLY: offshore wind farms, interconnectors, big harbours and power lines. Smaller harbour and coastal
works in England go through MMO marine licences, which this source does not cover.

Kept: projects whose name or description names the sea, the coast, a harbour or a subsea cable, and that are still
open (pre-application to decision) or were decided in the last `lookback_days` (default three years). Withdrawn
projects are left out. One request per weekly run.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, timedelta
from typing import Iterator

from mpf.http import Blocked
from mpf.models import Item
from mpf.sources.base import Source
from mpf.textutil import clean

CSV_URL = "https://national-infrastructure-consenting.planninginspectorate.gov.uk/api/applications-download"
PROJECT_URL = "https://national-infrastructure-consenting.planninginspectorate.gov.uk/projects/{ref}"
CREDIT = "Contains public sector information licensed under the Open Government Licence v3.0"

MARINE = re.compile(r"\b(offshore|subsea|sub-sea|submarine cable|interconnector|harbour|harbor|quay|wharf|jetty|"
                    r"berths?|estuar\w*|seabed|sea bed|landfall|tidal|marine|coast\w*|foreshore|intertidal|"
                    r"north sea|irish sea|celtic sea|english channel|ro-ro|port of \w+|\w+ port\b)", re.I)

# The Inspectorate's stage, in the words our stage logic understands (mpf/timing.py).
STAGE_WORDS = {
    "pre-application": "pre-application: under development, not yet applied",
    "acceptance": "under review: application being checked for acceptance",
    "pre-examination": "under review: pre-examination",
    "examination": "under review: examination in progress",
    "recommendation": "under review: recommendation being written, decision pending",
    "decision": "under review: awaiting decision by the Secretary of State",
    "post-decision": "post-decision: decision made",
    "withdrawn": "withdrawn",
}


def _date(v: str) -> str | None:
    v = (v or "").strip()
    return v[:10] if re.match(r"\d{4}-\d{2}-\d{2}", v) else None


def _gps(v: str) -> tuple[float | None, float | None]:
    nums = re.findall(r"-?\d+\.\d+", v or "")
    if len(nums) != 2:
        return None, None
    lon, lat = float(nums[0]), float(nums[1])        # the table gives longitude first
    return (lat, lon) if 49 < lat < 61 and -9 < lon < 3 else (None, None)


def parse_csv(text: str) -> list[dict]:
    return [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(io.StringIO(text))]


def keep(row: dict, today: date, lookback_days: int = 1095) -> bool:
    stage = row.get("Stage", "").lower()
    if not stage or stage == "withdrawn":
        return False
    if not MARINE.search(f"{row.get('Project name', '')} {row.get('Description', '')} {row.get('Location', '')}"):
        return False
    if stage == "post-decision":
        decided = _date(row.get("Date of decision", ""))
        return bool(decided) and decided >= (today - timedelta(days=lookback_days)).isoformat()
    return True


class GBPINSSource(Source):
    name = "gb_pins"
    country = "GB"

    def fetch(self) -> Iterator[Item]:
        try:
            body = self.get_list(CSV_URL)
        except Blocked as e:
            self.log.append(f"STOPPED: {e}")
            return
        rows = parse_csv(body.decode("utf-8-sig", "replace"))
        today = date.today()
        lookback = int(self.conf.get("lookback_days", 1095))
        kept = [r for r in rows if keep(r, today, lookback)]
        self.log.append(f"{len(rows)} projects in the table, {len(kept)} marine and open or decided in the last "
                        f"{lookback} days")
        for r in kept:
            yield self.make_item(r)

    def make_item(self, r: dict) -> Item:
        ref = r["Project reference"]
        lat, lon = _gps(r.get("GPS co-ordinates", ""))
        region = r.get("Region", "")
        nation = "Wales" if region.strip().lower() == "wales" else "England"
        stage = r.get("Stage", "")
        status = STAGE_WORDS.get(stage.lower(), stage or "unknown")
        kind = re.sub(r"^[A-Z]{2}\d{2}\s*-\s*", "", r.get("Application type", "")) or "Nationally Significant Infrastructure Project"
        dates = []
        for label, col in (("Expected application", "Anticipated submission period"), ("Applied", "Date of application"),
                           ("Accepted", "Date application accepted"), ("Examination began", "Date Examination started"),
                           ("Examination closed", "Date Examination closed"), ("Decided", "Date of decision")):
            if r.get(col):
                dates.append(f"{label} {r[col]}")
        # full_text is what the scorer reads; it holds the table's own fields (never shown as a quote).
        text = clean(f"{r['Project name']}. {kind} (Nationally Significant Infrastructure Project). "
                     f"Applicant: {r.get('Applicant name', '')}. Location: {r.get('Location', '')}, {region}. "
                     f"Stage: {stage}. {r.get('Description', '')} {'. '.join(dates)}.")
        return Item(source=self.name, item_id=ref, url=PROJECT_URL.format(ref=ref), title=clean(r["Project name"]),
                    language="en", country=self.country, province=nation, lat=lat, lon=lon,
                    proponent=clean(r.get("Applicant name", "")) or "unknown", project_type_raw=kind,
                    date_posted=_date(r.get("Date of application", "")) or _date(r.get("Date application accepted", "")),
                    decision_date=_date(r.get("Date of decision", "")),
                    status_raw=status, full_text=text,
                    extra={"region": region, "stage_pins": stage, "location": r.get("Location", ""),
                           "list_url": CSV_URL, "quotes": False, "credit": CREDIT, "major_projects_only": True})
