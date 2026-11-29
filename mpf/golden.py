"""Golden test set: projects the owner checked by hand, with the rating the owner believes is right.

review/golden.csv, one row per check:
    key       the project key (as in the database, e.g. nl_ea:2434)
    profile   hard-structure, another buyer profile, or "all" for the full list
    expected  strong, possible, weak or exclude (not shown under that profile at all);
              also listed (any of strong, possible, weak) and weak_or_off (weak or exclude)
    title     for reading only
    note      why this is the right rating

`python -m mpf golden` rescores an in-memory copy of the database with the current rules (the real database is
never changed), builds the public records, and prints every check: right or wrong, and what moved since the saved
baseline. `--save-baseline` stores this run as the new "before". `python -m mpf golden add KEY RATING "note"` adds
a check (the title is filled in from the database).
"""
from __future__ import annotations

import csv
import json
import sqlite3
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "review" / "golden.csv"
BASELINE = ROOT / "review" / "golden_baseline.json"
FIELDS = ["key", "profile", "expected", "title", "note"]
RATINGS = ("strong", "possible", "weak", "exclude")
EXPECTED = RATINGS + ("listed", "weak_or_off")
ORDER = {"strong": 0, "possible": 1, "weak": 2, "exclude": 3}


def load(path: Path = GOLDEN) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return [dict(r) for r in csv.DictReader(f)]


def save(rows: list[dict], path: Path = GOLDEN) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})


def ok(expected: str, actual: str) -> bool:
    if expected == "listed":
        return actual in ("strong", "possible", "weak")
    if expected == "weak_or_off":
        return actual in ("weak", "exclude")
    return expected == actual


def actual_rating(rec: dict | None, profile: str, scoring: dict) -> str:
    """What the site shows for this project under this profile ("all" is the full list)."""
    from mpf.profiles import listed_in_profile
    if rec is None or rec.get("tier") not in ("strong", "possible", "weak", "watch"):
        return "exclude"
    if profile == "all":
        return "exclude" if rec.get("profile_only") else rec["tier"]
    pconf = (scoring.get("profiles") or {}).get(profile, {})
    if rec.get("freshwater") and pconf.get("exclude_freshwater"):
        return "exclude"           # the page hides it under this profile
    if not listed_in_profile(rec, profile):
        return "exclude"
    t = rec["profiles"][profile]["tier"]
    return t if t in RATINGS else "exclude"


TEST_NOTICES = ROOT / "review" / "golden_test_notices.yaml"


def add_test_notices(conn, path: Path = TEST_NOTICES) -> int:
    """Add the made-up test notices (review/golden_test_notices.yaml) to the in-memory copy only."""
    import yaml
    if not path.exists():
        return 0
    items = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    for it in items:
        conn.execute(
            "INSERT OR REPLACE INTO items (key, source, item_id, url, title, language, country, province, water_body,"
            " full_text, status_raw, is_test_set, extra, first_seen, last_seen, raw_path)"
            " VALUES (?, 'test_notice', ?, ?, ?, 'en', ?, ?, 'unknown', ?, ?, 0, '{}', ?, ?, '')",
            (it["key"], it["key"], "https://example.org/mitimark-test-notice/" + it["key"].split(":", 1)[1], it["title"], it.get("country", "US"), it.get("province", "unknown"),
             f"{it['title']}\n{it['text']}", it.get("status_raw", ""), date.today().isoformat(),
             date.today().isoformat()))
    return len(items)


def build_records(settings: dict, db_path: Path | None = None) -> list[dict]:
    """Rescore an in-memory copy of the database with the current rules and build the public records."""
    from mpf import cli, review, site
    src = sqlite3.connect(str(db_path or cli.data_dir(settings) / "mpf.sqlite"))
    conn = sqlite3.connect(":memory:")
    src.backup(conn)
    src.close()
    conn.row_factory = sqlite3.Row
    if add_test_notices(conn) and isinstance(settings.get("sources"), dict):
        settings = {**settings, "sources": {**settings["sources"], "test_notice": {"enabled": True}}}
    cli.score_all(conn, settings)
    records, _ = site.build_public_records(conn, review.read_review(cli._review_path(settings)), settings,
                                           cli.today(), previous=site.load_previous(ROOT / "site"))
    return records


def run(settings: dict, rows: list[dict] | None = None, records: list[dict] | None = None) -> list[dict]:
    from mpf.config import load_scoring
    scoring = load_scoring()
    rows = load() if rows is None else rows
    records = build_records(settings) if records is None else records
    by_id = {r["id"]: r for r in records}
    out = []
    for g in rows:
        rec = by_id.get(g["key"])
        prof = g.get("profile") or "hard-structure"
        act = actual_rating(rec, prof, scoring)
        score = None
        if rec is not None:
            score = rec["score"] if prof == "all" else (rec.get("profiles", {}).get(prof) or {}).get("score")
        reason = ""
        if rec is not None and prof != "all":
            reason = (rec.get("profiles", {}).get(prof) or {}).get("because", "")
        out.append({**g, "profile": prof, "actual": act, "score": score, "ok": ok(g["expected"], act),
                    "because": reason})
    return out


def report(results: list[dict], baseline: dict | None = None) -> str:
    baseline = baseline or {}
    lines, moved = [], []
    for r in results:
        k = f"{r['profile']}|{r['key']}"
        before = baseline.get(k)
        mark = "ok  " if r["ok"] else "WRONG"
        sc = "" if r["score"] is None else f" ({int(r['score'])})"
        arrow = ""
        if before and before != r["actual"]:
            arrow = f"   moved {before} -> {r['actual']}"
            moved.append(r)
        lines.append(f"{mark} expected {r['expected']:<11} now {r['actual']:<8}{sc:<6} {r['title'][:60]}{arrow}")
    n_ok = sum(r["ok"] for r in results)
    lines.append("")
    lines.append(f"{n_ok} of {len(results)} right." + (f" {len(moved)} moved since the baseline." if baseline else
                                                       " No baseline saved yet (use --save-baseline)."))
    return "\n".join(lines)


def save_baseline(results: list[dict], path: Path = BASELINE) -> None:
    path.write_text(json.dumps({"saved": date.today().isoformat(),
                                "ratings": {f"{r['profile']}|{r['key']}": r["actual"] for r in results}},
                               indent=1, ensure_ascii=False), encoding="utf-8")


def load_baseline(path: Path = BASELINE) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("ratings", {})


def add(key: str, expected: str, note: str, profile: str = "hard-structure", settings: dict | None = None) -> dict:
    """Add (or replace) one check. The title comes from the database when the key is there."""
    if expected not in EXPECTED:
        raise ValueError(f"rating must be one of {', '.join(EXPECTED)}")
    title = ""
    if settings is not None:
        from mpf import cli
        conn = cli._open(settings)
        row = conn.execute("SELECT title FROM items WHERE key=?", (key,)).fetchone()
        if row is None:
            raise ValueError(f"no project with key {key!r} in the database")
        title = row["title"] or ""
    rows = [r for r in load() if not (r["key"] == key and (r.get("profile") or "hard-structure") == profile)]
    new = {"key": key, "profile": profile, "expected": expected, "title": title, "note": note}
    rows.append(new)
    save(rows)
    return new
