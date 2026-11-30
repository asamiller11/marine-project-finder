"""Step 5 of sorting v3, the rules-only parts (owner, 2026-11-28). Nothing here calls the API.

- Old projects: decided more than stale.decided_days ago (default 365), or a comment deadline that passed more than
  stale.deadline_days ago (default 540) with no decision. Marked "Old" and sorted last within their rating.
  Nothing is removed: the owner decides.
- Data check: where the AI facts (Step 3 summary call) give a comment deadline or decision date that the rules did
  not find, or a different one, the project is written to review/data_check.csv for the owner. The site keeps the
  rules' dates.

Settings: settings.yaml, stale.
"""
from __future__ import annotations

import csv
import re
from datetime import date, datetime
from pathlib import Path

from mpf import ai

MONTHS = {m: i + 1 for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                          "september", "october", "november", "december"])}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
MONTHS.update({"janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7,
               "août": 8, "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12, "decembre": 12})


def _iso(d) -> date | None:
    try:
        return date.fromisoformat(str(d)[:10]) if d else None
    except ValueError:
        return None


def parse_date(text: str) -> date | None:
    """A date from an AI fact value: 2026-12-03, 3 December 2026, December 3, 2026, 3 décembre 2026."""
    t = (text or "").strip().lower()
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", t)
    if m:
        return _iso(m.group(0))
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th|er)?\s+([a-zéû]+)\.?,?\s+(\d{4})\b", t) or None
    if m and m.group(2) in MONTHS:
        d, mon, y = int(m.group(1)), MONTHS[m.group(2)], int(m.group(3))
    else:
        m = re.search(r"\b([a-zéû]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", t)
        if not (m and m.group(1) in MONTHS):
            return None
        d, mon, y = int(m.group(2)), MONTHS[m.group(1)], int(m.group(3))
    try:
        return date(y, mon, d)
    except ValueError:
        return None


def stale_reason(rec: dict, today: date, conf: dict | None = None) -> str | None:
    conf = conf or {}
    decided = _iso(rec.get("decision_date")) or _iso(rec.get("approved_on"))
    if rec.get("stage_kind") == "decided" and decided and (today - decided).days > int(conf.get("decided_days", 365)):
        return f"Old: decided {decided.strftime('%B %Y')}"
    dl = _iso(rec.get("comment_deadline"))
    if rec.get("stage_kind") in ("closed", "assessment", "unknown") and dl and not decided \
            and (today - dl).days > int(conf.get("deadline_days", 540)):
        return f"Old: comments closed {dl.strftime('%B %Y')}, no decision found since"
    return None


def mark_stale(records: list[dict], today: date, conf: dict | None = None) -> int:
    n = 0
    for rec in records:
        why = stale_reason(rec, today, conf)
        if why:
            rec["stale"] = why
            n += 1
    return n


def data_check_rows(records: list[dict]) -> list[dict]:
    rows = []
    for rec in records:
        facts = rec.get("ai_facts") or {}
        for fact, field in (("comment_deadline", "comment_deadline"), ("decision_date", "decision_date")):
            f = facts.get(fact)
            if not f:
                continue
            ai_d, rule_d = parse_date(f["value"]), _iso(rec.get(field))
            if ai_d and rule_d and ai_d == rule_d:
                continue
            problem = "rules found no date" if not rule_d else ("AI date not readable" if not ai_d else "dates differ")
            rows.append({"key": rec["id"], "title": rec.get("title"), "field": field,
                         "rules_date": rule_d.isoformat() if rule_d else "", "ai_value": f["value"],
                         "ai_source_words": f.get("source", ""), "problem": problem, "your_call": ""})
    return rows


FIELDS = ["key", "title", "field", "rules_date", "ai_value", "ai_source_words", "problem", "your_call"]


def write_data_check(records: list[dict], path: Path) -> int:
    rows = data_check_rows(records)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: ai.safe_cell(r.get(k, "")) for k in FIELDS})
    return len(rows)


def today_of(today) -> date:
    if isinstance(today, date):
        return today
    try:
        return datetime.fromisoformat(str(today)[:10]).date()
    except ValueError:
        return date.today()
