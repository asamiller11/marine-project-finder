"""Second pass over every scored project (owner, 2026-11-28), after the keyword score and winnability.

In order, for the general score and every buyer profile:
1. Marine gate: the work must be in or on the sea, tidal waters or the shoreline. Lakes, inland regions, the
   St. Lawrence above its tidal limit (Trois-Rivieres) fail, and the project is not listed at all. Notices that never
   name a marine setting are held under the list by the keyword score (caps.no_marine_context_max). Distance from shore does not matter (offshore wind counts).
2. Caps, from wording that means little hard structure, or a design already set:
   - survey only (the title or the first paragraph, at most 500 characters, names surveys, sampling or test
     drilling and no structure): at most Weak;
   - retroactive approval of works already built: at most Possible;
   - cables only, with rock "only if the cables cannot be buried": at most Possible;
   - a change to an already approved project (variation, amendment): at most Possible.
3. Floors (hard-structure only): offshore wind with fixed foundations or scour or cable protection, a breakwater,
   rock armour, or a new quay or berth is never below Possible.
4. Stage cap last: approved at most Possible, under construction (or contract awarded, builder appointed) at most
   Weak. The stage cap beats the floors (owner, 2026-11-28).
5. "Needs a check" when strong and weak signals pull against each other (a floor or a big cap was used, or a big
   score failed the gate). These are the cases a person, or later the AI check, should look at.

Every change is written into the record's reasons (rec["assess"], the profile "because", and the tier reason).
Settings: config/scoring.yaml, assessment.
"""
from __future__ import annotations

import re

from mpf.profiles import PROFILE_ONLY_SOURCES, PROFILE_TIERS, is_freshwater, profile_tier
from mpf.tiers import TIER_LABELS, TIER_ORDER, tier_for

CAP_SCORE = {"possible": lambda t: int(t.get("strong_min", 60)) - 1,
             "weak": lambda t: int(t.get("possible_min", 35)) - 1}


def _rx(conf: dict, key: str):
    p = conf.get(key)
    return re.compile(p, re.IGNORECASE) if p else None


def marine_gate(row: dict, scoring: dict) -> str | None:
    """None when the project passes, else the reason it fails."""
    conf = scoring.get("assessment") or {}
    if is_freshwater(row, scoring.get("freshwater")):
        return "freshwater (a lake or an inland region)"
    sl = conf.get("st_lawrence_upstream") or {}
    if sl and (row.get("province") or "") in sl.get("provinces", []):
        where = f"{row.get('title') or ''} {row.get('water_body') or ''}"
        if re.search(sl["pattern"], where, re.IGNORECASE):
            return "St. Lawrence upstream of the tidal limit at Trois-Rivieres (freshwater)"
    # A notice that never names a sea, tidal water or shoreline is already capped at 15 by the keyword score
    # (caps.no_marine_context_max, with place names like "City of Orange Cove" ignored), below the list.
    return None


def lead(text: str, title: str = "", limit: int = 500) -> str:
    """The notice's first paragraph after any repeated title, at most `limit` characters (owner, 2026-11-28)."""
    t = (text or "").lstrip()
    if title and t.lower().startswith(title.strip().lower()):
        t = t[len(title.strip()):].lstrip(" .:\n\r\t")
    para = re.split(r"\n", t, maxsplit=1)[0]
    return para[:limit]


THRESHOLD = re.compile(r"\b(exceed\w*|threshold|thresholds|more than|less than|greater than|minimum of|maximum of)\b[^.]{0,25}$", re.I)


def works_sizes(text: str, scoring: dict) -> list[dict]:
    """Sizes of the works themselves: the same filters as the scores (size_context, and no size from a sentence
    about past works or written as a distance)."""
    from mpf.extract import extract_sizes
    from mpf.score import size_in_context
    pr = scoring.get("profile_rules") or {}
    doubt, before = _rx(pr, "doubtful_size_sentence"), _rx(pr, "doubtful_size_before")
    sc = scoring.get("size_context") or {}
    comp = ((scoring.get("profiles") or {}).get("hard-structure") or {}).get("components")
    if comp:
        from mpf.profiles import split_components
        text = split_components(text or "", comp)[0]        # onshore-only sentences are not the marine works
    out = []
    for s in extract_sizes(text or ""):
        q = s.get("quote") or ""
        i = q.find(s.get("matched") or "\0")
        if doubt and doubt.search(q) or before and i >= 0 and before.search(q[max(0, i - 30):i]):
            continue
        if THRESHOLD.search(q[max(0, i - 40):i] if i >= 0 else q):
            continue                                            # "does not exceed 1 hectare" is a legal threshold
        letters = re.sub(r"[^A-Za-z]", "", q)
        if len(letters) > 20 and sum(c.isupper() for c in letters) > 0.8 * len(letters):
            continue                                            # drawing labels ("9800M2 AS SHOWN")
        if sc and not size_in_context(s, sc, text):
            continue
        out.append(s)
    return out


def small_works(row: dict, scoring: dict, conf: dict) -> str | None:
    """The reason, when every size of the works is small (Tobermory, owner, 2026-11-30): tiny local works are at
    most Possible. A notice with no size of the works is not "small"; any power (MW) or berth count is not small."""
    lim = conf.get("small_works") or {}
    if not lim:
        return None
    sizes = works_sizes(row.get("full_text") or "", scoring)
    kinds = {s["kind"] for s in sizes}
    if not sizes or kinds - {"length_m", "area_m2", "volume_m3"}:
        return None
    big = {k: max(s["value"] for s in sizes if s["kind"] == k) for k in kinds}
    limits = {"length_m": lim.get("max_length_m", 150), "area_m2": lim.get("max_area_m2", 2500),
              "volume_m3": lim.get("max_volume_m3", 5000)}
    if all(v < limits[k] for k, v in big.items()):
        top = max(sizes, key=lambda s: s["value"] / limits[s["kind"]])
        return f"small local works (largest size of the works: {top['matched']})"
    return None


def caps(row: dict, hs_groups: set, conf: dict, scoring: dict | None = None) -> list[tuple[str, str]]:
    """[(cap tier, reason)] from the notice wording."""
    title = row.get("title") or ""
    text = row.get("full_text") or ""
    out = []
    sw = small_works(row, scoring or {}, conf) if scoring is not None else None
    if sw:
        out.append(("possible", sw))
    st, ss = _rx(conf, "survey_title"), _rx(conf, "survey_title_structure")
    head = f"{title} {lead(text, title, int(conf.get('survey_lead_chars', 500)))}"
    if st and st.search(head) and not (ss and ss.search(head)):
        out.append(("weak", "surveys or test drilling only, nothing built yet"))
    rh, ik, en, es = (_rx(conf, k) for k in ("repair_head", "in_kind", "enlarge_head", "enlarge_size"))
    in_kind = bool(ik and ik.search(f"{head} {text}"))
    repair = bool(rh and rh.search(head))
    if (in_kind and not (es and es.search(head))) or (repair and not (en and en.search(head))):
        out.append(("possible", "a repair or rebuild in kind, not a bigger structure"))
    sh = _rx(conf, "soft_habitat")
    structural = set(conf.get("structural_groups") or [])
    sx = _rx(conf, "soft_habitat_except")
    affirmed = re.sub(r"(?i)\b(no|without|not|nor)\b[^.;]{0,60}", " ", f"{title} {text}")   # "No breakwater ..." is not one
    if sh and sh.search(f"{title} {text}") and not (hs_groups & structural) and not (sx and sx.search(affirmed)):
        salt, land = _rx(conf, "soft_habitat_salt"), _rx(conf, "soft_habitat_inland")
        whole = f"{title} {text}"
        inland = not (salt and salt.search(whole)) or bool(land and land.search(whole) and not (salt and salt.search(whole)))
        out.append(("weak", "an inland wetland or mitigation bank, no hard structure") if inland else
                   ("possible", "marsh or wetland work with no hard structure"))
    r = _rx(conf, "retroactive")
    if r and r.search(text):
        out.append(("possible", "approval after the fact for works mostly built"))
    # Cables (owner, 2026-11-30): a cable notice that names cable protection, mattresses, rock placement or landfall
    # works is habitat-relevant marine work and may reach Strong; plain cable laying stays at Possible or below.
    cable_work = bool(hs_groups & set(conf.get("cable_work_groups") or []))
    cc = _rx(conf, "conditional_cable_rock")
    if cc and cc.search(text) and not (hs_groups & structural) and not cable_work:
        out.append(("possible", "cables only; rock only where cables cannot be buried"))
    elif (hs_groups & set(conf.get("cable_groups") or [])) and not (hs_groups & structural) and not cable_work:
        out.append(("possible", "plain cable laying; no cable protection or landfall works named"))
    at, ap = _rx(conf, "amendment_title"), _rx(conf, "approved_before")
    if at and at.search(title) and ap and ap.search(text):
        out.append(("possible", "a change to an approved project; the main design is set"))
    return out


def floor_reason(row: dict, groups: set, conf: dict) -> str | None:
    fl = conf.get("floors") or {}
    if groups & set(fl.get("wind", [])) and groups & set(fl.get("wind_support", [])):
        return "offshore wind with fixed foundations or scour or cable protection"
    hit = groups & set(fl.get("structures", []))
    if hit:
        return {"breakwater_jetty": "a breakwater or jetty", "armour_riprap": "rock armour"}.get(sorted(hit)[0], "a hard structure")
    nb = _rx(fl, "new_berth")
    if nb and nb.search(row.get("full_text") or "") or (nb and nb.search(row.get("title") or "")):
        return "a new quay or berth"
    return None


def source_floor(rec: dict, row: dict, conf: dict, tiers_conf: dict, notes: list) -> None:
    """Weak at least for a source's titles that name the works (assessment.source_floors; Louisiana, owner 2026-11-30).
    Runs after the marine gate (gated projects never get here) and never lifts a withdrawn project."""
    rules = (conf.get("source_floors") or {}).get(row.get("source")) or {}
    if not rules or (row.get("stage") or "").lower().startswith("withdrawn"):
        return
    title = row.get("title") or ""
    weak_min = int(tiers_conf.get("weak_min", 20))
    why = "raised to Weak: the notice names {} (Louisiana list titles are short)"
    gen = rules.get("general")
    m = re.search(gen, title, re.I) if gen else None
    if m and int(rec.get("score") or 0) < weak_min:
        rec.update(score=weak_min, tier="weak", tier_label=TIER_LABELS["weak"],
                   tier_reason=why.format(m.group(0).lower()))
        notes.append(why.format(m.group(0).lower()))
    for key, pat in rules.items():
        p = (rec.get("profiles") or {}).get(key)
        m = re.search(pat, title, re.I) if p is not None else None
        if m and int(p.get("score") or 0) < weak_min:
            p.update(score=weak_min, tier="weak", tier_label=TIER_LABELS["weak"],
                     because=f"{p.get('because') or ''} ({why.format(m.group(0).lower())})".strip())


def _cap(score: int, tier_name: str, tiers_conf: dict) -> int:
    return min(score, CAP_SCORE[tier_name](tiers_conf))


def apply_assessment(rec: dict, row: dict, scoring: dict, tiers_conf: dict) -> None:
    """Change rec in place (general score and tier, every profile), and record why."""
    conf = scoring.get("assessment") or {}
    if not conf or rec.get("tier") == "watch":
        return
    notes, check = [], []
    possible_min = int(tiers_conf.get("possible_min", 35))
    gate = marine_gate(row, scoring)
    if gate:
        if max([int(rec.get("score") or 0)] + [int(p.get("score") or 0) for p in rec["profiles"].values()]) >= possible_min:
            check.append(f"scored high but is not marine: {gate}")
        rec.update(tier="notrel", tier_label=TIER_LABELS["notrel"], tier_reason=f"Not marine work: {gate}")
        for p in rec["profiles"].values():
            p.update(tier="notrel", tier_label=TIER_LABELS["notrel"], score=0, because=f"not marine: {gate}")
        rec["assess"] = {"gate": gate, "notes": [], "needs_check": check}
        rec["needs_check"] = check
        return

    own = row.get("source") in PROFILE_ONLY_SOURCES
    hs = rec["profiles"].get("hard-structure") or {}
    hs_groups = set(hs.get("groups") or [])
    cap_list = caps(row, hs_groups, conf, scoring)
    stage_cap = {"decided": "possible", "under_construction": "weak"}.get((rec.get("win") or {}).get("stage"))

    def adjust(score: int, listed: bool, floor_groups: set | None) -> tuple[int, list[str]]:
        why = []
        if not listed:
            return score, why
        start = score
        for tier_name, reason in cap_list:
            new = _cap(score, tier_name, tiers_conf)
            if new < score:
                why.append(f"kept at {TIER_LABELS[tier_name].split()[0]} or below: {reason}")
                score = new
        weak_capped = any(t == "weak" for t, _ in cap_list)
        if floor_groups is not None and not weak_capped and score < possible_min:
            fr = floor_reason(row, floor_groups, conf)
            if fr:
                why.append(f"raised to Possible: {fr}")
                check.append(f"floor used ({fr}), score was {score}")
                score = possible_min
        if stage_cap:
            new = _cap(score, stage_cap, tiers_conf)
            if new < score:
                why.append({"weak": "under construction, so kept at Weak",
                            "possible": "approved, so kept at Possible or below"}[stage_cap])
                score = new
        if start >= int(tiers_conf.get("strong_min", 60)) and score < start - 15:
            check.append(f"strong signals cut back ({start} to {score})")
        return score, why

    # General score.
    if rec["tier"] in PROFILE_TIERS:
        new, why = adjust(int(rec["score"]), True, None)
        if why:
            tier, _ = tier_for({**row, "score": new}, tiers_conf)
            rec.update(score=new, tier=tier, tier_label=TIER_LABELS[tier],
                       tier_reason=f"{rec.get('tier_reason') or ''} ({'; '.join(dict.fromkeys(why))})".strip())
            notes += why
    # Every profile; floors for hard-structure only (and not for sources scored by their own rule).
    for key, p in rec["profiles"].items():
        floors = set(p.get("groups") or []) if key in (conf.get("floor_profiles") or []) and not own else None
        new, why = adjust(int(p["score"]), p["tier"] in PROFILE_TIERS, floors)
        if why:
            t = profile_tier(row, new, tiers_conf, rec["tier"] if not own else "notrel")
            t = {"strong": "possible"}.get(t, t) if own else t
            p.update(score=new, tier=t, tier_label=TIER_LABELS[t],
                     because=f"{p.get('because') or ''} ({'; '.join(dict.fromkeys(why))})".strip())
            notes += why
    if any("separate referral" in (p.get("because") or "") for p in rec["profiles"].values()):
        check.append("part of a bigger project: turbines or foundations are in a separate referral")
    source_floor(rec, row, conf, tiers_conf, notes)
    cap_tiers = [t for t, _ in cap_list] + ([stage_cap] if stage_cap else [])
    max_tier = max(cap_tiers, key=TIER_ORDER.index) if cap_tiers else None
    rec["assess"] = {"gate": None, "notes": list(dict.fromkeys(notes)), "needs_check": list(dict.fromkeys(check)),
                     "max_tier": max_tier}   # the AI check can never lift a project above this
    rec["needs_check"] = rec["assess"]["needs_check"]
