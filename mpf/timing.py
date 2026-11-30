"""Turns dates and status words into a plain-English stage and a timing label.

Stages used:
  "public comment open until <date>"
  "comment closed <date>, decision pending"
  "under assessment" / "registered"
  "decision made" / "authorized (Fisheries Act)"
  "withdrawn or rejected"
"too_late" is True when a decision is made, or the decision date is within
`too_late_days`, so you can see how early the tool really catches things.
"""
from __future__ import annotations

import re
from datetime import date

from mpf.models import UNKNOWN
from mpf.textutil import days_between

# Status words, English and French (Outardes case, 2026-11-30: Quebec's "Décision rendue" was read as "registered").
# "not approved", "awaiting approval" and "comment period closed" are not decisions.
_NOT_DONE = re.compile(r"\b(?:not|pending|awaiting|seeking|for|before|sans|en attente d[e'’]\s*)\s*(?:final\s+)?"
                       r"(?:approv|authori[sz]|décision|decision)|\bcomments?(?: period)? (?:is |was |are )?closed|"
                       r"\bconsultation closed", re.I)
_DONE = re.compile(r"released|completed?|decision (made|posted|issued|rendered)|approved|authori[sz]ed|"
                   r"determination made|not likely to cause|ea not required|closed|post[- ]decision|"
                   r"décision (rendue|prise|émise)|autoris[ée]e?s?\b|approuv[ée]e?s?\b|décret|certificat délivré", re.I)
# Withdrawn, rejected or expired: the project is off. "Comment period expired" is not.
_DEAD = re.compile(r"withdrawn|withdrawal|rejected|refused|denied|\bnot approved\b|cancell?ed|terminated|not to proceed|"
                   r"(?<!comment period )(?<!comments )expired|lapsed|retir[ée]e?s?\b|abandonn[ée]e?s?\b|refus[ée]e?s?\b|"
                   r"annul[ée]e?s?\b|expir[ée]e?s?\b|périm[ée]e?s?\b", re.I)
_ACTIVE = re.compile(r"in progress|active|ongoing|under review|en cours|en évaluation|en analyse", re.I)


def is_dead(status: str) -> bool:
    return bool(_DEAD.search(status or ""))


def is_done(status: str) -> bool:
    return bool(_DONE.search(status or "")) and not _NOT_DONE.search(status or "")


def compute(row: dict, today: date, closing_soon_days: int = 14, too_late_days: int = 7) -> dict:
    status = row.get("status_raw") or UNKNOWN
    deadline = row.get("comment_deadline")
    decision = row.get("decision_date")
    days_left = days_between(deadline, today)
    days_to_decision = days_between(decision, today)

    extra = row.get("extra") if isinstance(row.get("extra"), dict) else {}
    if extra.get("watch"):
        # Project watch: a project page, not a notice. No deadline, no countdown, never "too late".
        return {"stage": status if status != UNKNOWN else "project watch",
                "timing": "project watch (not a notice feed)", "days_to_deadline": None, "too_late": False}

    if row.get("is_test_set"):
        return {"stage": "authorized (Fisheries Act)", "timing": "test set (historic)",
                "days_to_deadline": None, "too_late": True}

    if is_dead(status):
        stage, too_late = "withdrawn or rejected", True
    elif days_left is not None and days_left >= 0:
        stage, too_late = f"public comment open until {deadline}", False
    elif (is_done(status) and row.get("source") != "au_epbc") or (
            row.get("source") in ("nl_ea", "au_epbc") and _decision_already_made(row)):
        # EPBC "Referral Decision Made" is the early decision on whether a full assessment is needed, so for
        # au_epbc only the source's own final-decision flag counts.
        stage, too_late = "decision made", True
    elif days_left is not None and days_left < 0:
        stage, too_late = f"comment closed {deadline}, decision pending", False
    elif re.search(r"public information|consultation", status, re.I):
        stage, too_late = status, False     # a stated consultation stage without a computable date
    elif _ACTIVE.search(status):
        stage, too_late = "under assessment", False
    elif row.get("date_posted"):
        stage, too_late = "registered", False
    else:
        stage, too_late = UNKNOWN, False

    # A decision that is due very soon (or already past) means it is probably too late.
    if days_to_decision is not None and days_to_decision <= too_late_days:
        too_late = True

    if days_left is not None and days_left >= 0:
        timing = f"comment closes in {days_left} days" + (" (closing soon)" if days_left <= closing_soon_days else "")
    elif days_to_decision is not None and days_to_decision >= 0:
        timing = f"decision due in {days_to_decision} days"
    elif days_left is not None:
        timing = f"comment closed {-days_left} days ago"
    else:
        timing = "no dates published"
    if too_late:
        timing += "; likely too late"
    return {"stage": stage, "timing": timing, "days_to_deadline": days_left, "too_late": too_late}


def _decision_already_made(row: dict) -> bool:
    extra = row.get("extra") or {}
    if isinstance(extra, dict) and extra.get("decision_made"):
        return True
    return False
