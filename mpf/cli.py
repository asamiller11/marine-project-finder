"""Command line. Run from the project folder:

    python -m mpf ingest              # fetch all enabled sources (polite, cached)
    python -m mpf ingest --source nl_ea
    python -m mpf score               # score everything in the database
    python -m mpf show --min-score 40 # print flagged items with evidence
    python -m mpf label-template      # make labels/to_label.csv for hand labelling
    python -m mpf eval                # precision/recall against your labels
    python -m mpf llm --limit 5       # optional summaries (needs ANTHROPIC_API_KEY)
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys

import requests

from mpf import db
from mpf.config import ROOT, data_dir, drop_dir, load_scoring, load_settings
from mpf.evaluate import read_labels, run_dfo_recall, run_hand_label_eval
from mpf.http import PoliteClient
from mpf.profiles import PROFILE_ONLY_SOURCES
from mpf.score import reason_lines, score_text
from mpf.sources import SOURCES
from mpf.sources.drop_folder import DropFolderSource
from mpf.textutil import today
from mpf.timing import compute


def _open(settings):
    return db.connect(data_dir(settings) / "mpf.sqlite")


RECHECK_SOURCES = ("iaac", "nl_ea", "scot_marine")    # sources with project pages that can change


def recheck_urls(items_path: Path) -> set[str]:
    """Pages of projects on the site that are not decided yet: re-read at each update (see PoliteClient)."""
    try:
        records = json.loads(items_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {r["url"] for r in records if r.get("url") and r.get("source") in RECHECK_SOURCES
            and r.get("stage_kind") not in ("decided", "withdrawn", "watch")}


def robots_exception_line(client) -> str:
    """The run-log line naming every source that read pages robots.txt alone would have refused."""
    from mpf.http import EXCEPTION_BASES
    if not client.exceptions_used:
        return "Robots.txt exceptions used this run: none."
    parts = []
    for name, n in sorted(client.exceptions_used.items()):
        exc = client.exceptions.get(name) or {}
        basis = exc.get("basis", "?")
        parts.append(f"{name} ({n} requests; exception ({basis}): {EXCEPTION_BASES.get(basis, '?')}; "
                     f"evidence: {exc.get('evidence', '?')})")
    return "Robots.txt exceptions used this run: " + "; ".join(parts) + "."


def cmd_ingest(args, settings):
    conn = _open(settings)
    client = PoliteClient(settings, data_dir(settings) / "cache")
    client.refresh_urls = recheck_urls(ROOT / "site" / "items.json")
    for note in client.set_exceptions(settings.get("sources") or {}):
        print("Note: " + note)
    from mpf.sources import LIVE_SOURCES
    if args.source:
        wanted = args.source
    elif args.live:
        wanted = [n for n in LIVE_SOURCES if settings["sources"].get(n, {}).get("enabled")]
    else:
        wanted = [n for n, c in settings["sources"].items() if c.get("enabled")]
    problems = []
    run_counts: dict[str, dict] = {}
    for name in wanted:
        conf = settings["sources"].get(name, {})
        if name == "drop_folder":
            source = DropFolderSource(client, settings, conf, drop_dir(settings))
        elif name in SOURCES:
            source = SOURCES[name](client, settings, conf)
        else:
            print(f"Unknown source '{name}'. Known: {', '.join(list(SOURCES) + ['drop_folder'])}")
            continue
        print(f"== {name}")
        client.current_source = name
        refused_before = dict(client.refused_hosts)
        new = total = 0
        try:
            for item in source.fetch():
                total += 1
                new += db.upsert_item(conn, item)
                if total % 25 == 0:
                    conn.commit()
                    print(f"   ...{total} items", flush=True)
        except requests.RequestException as e:
            # Usually the internet connection dropped. Pages already saved stay in the
            # cache, so running ingest again only fetches what is missing.
            print(f"   Network problem, stopped this source early: {type(e).__name__}. Run ingest again later.")
            problems.append(name)
        except Exception as e:      # a broken source must never stop the others
            print(f"   ERROR in this source, skipped: {type(e).__name__}: {str(e)[:200]}")
            problems.append(name)
        conn.commit()
        for line in source.log:
            print("   " + line)
            if line.startswith("STOPPED"):
                problems.append(name)
        # A 401, 403 or 429 always stops the source, even if the source's own code carried on.
        for host, why in client.refused_hosts.items():
            if host not in refused_before:
                print(f"   STOPPED: {host} refused us ({why}). No more requests to it this run.")
                problems.append(name)
        print(f"   {total} items ({new} new)")
        run_counts[name] = {"items": total, "new": new, "problem": name in problems}
        client.current_source = None
    news_conf = settings.get("news") or {}
    from mpf.news import news_on
    if args.live and not args.source and news_on(news_conf):
        # News feeds are early-warning extras: a blocked feed is reported but is not a source problem.
        from mpf import news
        print("== news feeds (headline, source, date and link only)")
        client.current_source = "news"
        for line in news.ingest(conn, client, news_conf):
            print("   " + line)
        client.current_source = None
    print(f"Network requests this run: {client.network_requests} (everything else came from the cache). "
          f"Of these, {client.rechecked} re-read pages of the {len(client.refresh_urls)} listed projects not decided yet.")
    print(robots_exception_line(client))
    if args.live and not args.source:
        # Kept for the health check (python -m mpf health): what each source returned in recent runs.
        from mpf.health import record_ingest_run
        record_ingest_run(settings, run_counts, client.exceptions_used, client.network_requests)
    if problems:
        print(f"Sources that stopped early or failed: {', '.join(sorted(set(problems)))}. The others ran normally.")


def cmd_score(args, settings):
    conn = _open(settings)
    n, rules = score_all(conn, settings)
    live = conn.execute("SELECT COUNT(*), SUM(flagged) FROM items WHERE is_test_set=0").fetchone()
    print(f"Scored {n} items. Live sources: {live[0]} items, {live[1] or 0} flagged "
          f"(score >= {rules['flag_threshold']}).")


def score_all(conn, settings, rules: dict | None = None) -> tuple[int, dict]:
    """Score every item in conn and store the results (also used by `mpf golden` on an in-memory copy)."""
    rules = rules or load_scoring()
    t = settings.get("timing", {})
    now = today()
    rows = conn.execute("SELECT * FROM items").fetchall()
    for r in rows:
        row = dict(r)
        row["extra"] = json.loads(row["extra"] or "{}")
        if row["source"] == "fed_register":
            # Its own rule (construction only). Score 0 keeps it off the general list; the hard-structure profile
            # uses the stored result (mpf/profiles.py).
            from mpf.sources.fed_register import iha_score
            iha = iha_score(row["title"] or "", row["extra"].get("abstract") or "", row["full_text"] or "", rules)
            s = {"score": 0, "flagged": False, "reasons": [], "project_types": iha["project_types"],
                 "size_summary": iha["size_summary"], "facts": {"iha": iha}}
        elif row["source"] in PROFILE_ONLY_SOURCES:
            # Shown under one profile only: the normal rules give the profile score; 0 keeps it off the general list.
            g = score_text(row["full_text"] or "", rules, language=row.get("language"))
            own = {"score": g["score"], "because": "; ".join(g["project_types"]),
                   "project_types": g["project_types"], "size_summary": g["size_summary"]}
            s = {"score": 0, "flagged": False, "reasons": g["reasons"], "project_types": g["project_types"],
                 "size_summary": g["size_summary"], "facts": {"iha": own}}
        else:
            s = score_text(row["full_text"] or "", rules, language=row.get("language"))
        tm = compute(row, now, t.get("closing_soon_days", 14), t.get("too_late_days", 7))
        conn.execute(
            "UPDATE items SET score=?, flagged=?, project_types=?, size_summary=?, reasons=?, facts=?, "
            "stage=?, timing=?, days_to_deadline=?, too_late=? WHERE key=?",
            (s["score"], int(s["flagged"]), json.dumps(s["project_types"]), s["size_summary"],
             json.dumps(s["reasons"], ensure_ascii=False), json.dumps(s["facts"], ensure_ascii=False),
             tm["stage"], tm["timing"], tm["days_to_deadline"], int(tm["too_late"]), row["key"]))
    conn.commit()
    return len(rows), rules


def cmd_golden(args, settings):
    from mpf import golden
    if args.action == "add":
        if not (args.key and args.rating):
            print('Usage: python -m mpf golden add KEY RATING "note" [--profile all]')
            return 2
        row = golden.add(args.key, args.rating, args.note, args.profile, settings)
        print(f"Added: {row['key']} ({row['profile']}) should be {row['expected']}. {row['title']}")
        return 0
    results = golden.run(settings)
    print(golden.report(results, golden.load_baseline()))
    if args.save_baseline:
        golden.save_baseline(results)
        print(f"Saved as the baseline: {golden.BASELINE.relative_to(golden.ROOT)}")
    return 0


def _print_item(r):
    reasons = json.loads(r["reasons"] or "[]")
    print(f"[{r['score']:>3}] {r['title']}")
    print(f"      {r['key']} | {r['province']} | proponent: {r['proponent']}")
    print(f"      type: {', '.join(json.loads(r['project_types'] or '[]')) or 'unknown'} | size: {r['size_summary']}"
          f" | water body: {r['water_body']}")
    print(f"      stage: {r['stage']} | {r['timing']}")
    print(f"      {r['url']}")
    for line in reason_lines(reasons):
        print(f"        {line}")
    if r["summary_en"]:
        print(f"      LLM ({r['llm_confidence']}{', translated' if r['llm_translated'] else ''}): {r['summary_en']}")
    print()


def cmd_show(args, settings):
    conn = _open(settings)
    q = "SELECT * FROM items WHERE score >= ? AND is_test_set = ?"
    params = [args.min_score, 1 if args.test_set else 0]
    if args.source:
        q += " AND source = ?"
        params.append(args.source)
    q += " ORDER BY score DESC, comment_deadline LIMIT ?"
    params.append(args.limit)
    for r in conn.execute(q, params).fetchall():
        _print_item(r)


def cmd_label_template(args, settings):
    conn = _open(settings)
    out = ROOT / "labels" / "to_label.csv"
    done = read_labels(ROOT / settings.get("labels_file", "labels/labels.csv"))
    rows = conn.execute("SELECT key, source, title, province, proponent, url FROM items "
                        "WHERE is_test_set=0 ORDER BY source, key").fetchall()
    out.parent.mkdir(exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["key", "label", "notes", "source", "title", "province", "proponent", "url"])
        for r in rows:
            if r["key"] not in done:
                w.writerow([r["key"], "", "", r["source"], r["title"], r["province"], r["proponent"], r["url"]])
    print(f"Wrote {out}. Scores are left out on purpose, so they do not sway your judgement.\n"
          f"Fill 'label' with 1 (lead) or 0 (not a lead) for about 30 rows, then save as labels/labels.csv.")


def cmd_eval(args, settings):
    conn = _open(settings)
    rules = load_scoring()
    threshold = args.threshold if args.threshold is not None else rules["flag_threshold"]
    print(run_hand_label_eval(conn, ROOT / settings.get("labels_file", "labels/labels.csv"), threshold))
    print()
    print(run_dfo_recall(conn, threshold))


def cmd_llm(args, settings):
    from mpf.llm import summarize
    conn = _open(settings)
    conf = settings.get("llm", {})
    min_score = args.min_score if args.min_score is not None else conf.get("min_score", 40)
    rows = conn.execute("SELECT key, full_text FROM items WHERE is_test_set=0 AND score >= ? "
                        "AND summary_en IS NULL ORDER BY score DESC LIMIT ?", (min_score, args.limit)).fetchall()
    for r in rows:
        try:
            res = summarize(r["full_text"], conf.get("model", "claude-opus-5-5"))
        except Exception as e:
            print(f"{r['key']}: skipped ({e})")
            continue
        conn.execute("UPDATE items SET summary_en=?, llm_confidence=?, llm_quotes=?, llm_translated=?, "
                     "llm_model=? WHERE key=?",
                     (res["summary_en"], res["confidence"], json.dumps(res["quotes"], ensure_ascii=False),
                      int(res["translated"]), res.get("model"), r["key"]))
        conn.commit()
        print(f"{r['key']}: {res['confidence']}, {len(res['quotes'])} verified quotes, {res['dropped']} dropped")


def _review_path(settings):
    return ROOT / settings.get("review", {}).get("file", "review/review.csv")


def cmd_review(args, settings):
    """Write review/review.csv with every scored item. Mark yes (checked) or no (hide)."""
    from mpf import review
    conn = _open(settings)
    from mpf.site import enabled_sources
    counts = review.write_review(conn, _review_path(settings), settings.get("tiers", {}), enabled_sources(settings))
    print(f"Review file: {_review_path(settings)} ({counts['rows']} items, {counts['new']} new, "
          f"{counts['yes']} marked yes, {counts['no']} marked no)")


def cmd_publish(args, settings):
    """Build site/ from the Strong match, Possible and Weak tiers."""
    from collections import Counter

    from mpf import review, site
    from mpf.tiers import TIER_LABELS
    conn = _open(settings)
    rows = review.read_review(_review_path(settings))
    out = ROOT / "site"
    records, skipped = site.build_public_records(conn, rows, settings, today(), previous=site.load_previous(out))
    news_items = None
    from mpf.news import news_on_site
    if news_on_site(settings.get("news")):
        from mpf import news
        from mpf.config import load_scoring
        news_items = news.build_news(conn, records, load_scoring(), settings["news"].get("max_age_days", 60),
                                     today().isoformat())
    # The update clock: a weekly update passes its own start time (MPF_UPDATE_STARTED, about to become
    # last_success); a manual publish keeps counting from the last uploaded update.
    from datetime import datetime as _dt
    from mpf.update import read_state
    started = os.environ.get("MPF_UPDATE_STARTED") or read_state(settings).get("last_success")
    try:
        next_from = _dt.fromisoformat(started) if started else None
    except ValueError:
        next_from = None
    site.write_site(out, records, settings, today(), news_items=news_items, next_from=next_from)
    tiers = Counter(r["tier"] for r in records)
    print(f"Built {out / 'index.html'}: {site.listing_summary(records)}. General list: " +
          ", ".join(f"{TIER_LABELS[t]} {tiers.get(t, 0)}" for t in site.PUBLISHED_TIERS))
    print(f"Reviewed by a person: {sum(r['reviewed'] for r in records)}. Not published: "
          f"{skipped['not_relevant']} probably not relevant (review file only), {skipped['hidden_by_you']} marked no, "
          f"{skipped['bad_link']} bad links, {skipped['merged_duplicates']} duplicates merged.")


def cmd_news(args, settings):
    """Fetch the news feeds (unless --no-fetch) and print the marine news items found, newest first."""
    from mpf import news, review, site
    from mpf.config import load_scoring
    conn = _open(settings)
    conf = settings.get("news") or {}
    if not news.news_on(conf):
        print("News is switched off (news.enabled: false in config/settings.yaml). Nothing was read.")
        return
    if not args.no_fetch:
        client = PoliteClient(settings, data_dir(settings) / "cache")
        for line in news.ingest(conn, client, conf):
            print(line)
    records, _ = site.build_public_records(conn, review.read_review(_review_path(settings)), settings, today())
    items = news.build_news(conn, records, load_scoring(), conf.get("max_age_days", 60), today().isoformat())
    titles = {r["id"]: r["title"] for r in records}
    print(f"\n{len(items)} marine news items after removing duplicates:")
    for it in items[: args.limit]:
        match = f"  MATCHES: {titles[it['matches'][0]]}" if it["matches"] else ""
        print(f"- {it['date']}  score {it['score']:>2}  {it['title']}\n    {it['source_name']}  {it['url']}{match}")


def cmd_approved_count(args, settings):
    from mpf import review
    print(len(review.approved_ids(_review_path(settings))))


def cmd_zip_site(args, settings):
    """Zip site/ for Netlify Drop (app.netlify.com/drop)."""
    import zipfile
    src = ROOT / "site"
    if not (src / "index.html").exists():
        print("site/ is empty. Run publish first.")
        return
    out = ROOT / "site.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(src.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(src))
    print(f"Wrote {out}. Drag it onto https://app.netlify.com/drop to get a link.")


def cmd_check_access(args, settings):
    """Check each live source still allows us, without the cache. One blocked source does not
    stop the others; the command only fails if every source is unreachable."""
    import tempfile
    from pathlib import Path as _P

    from mpf.http import Blocked
    from mpf.sources import CHECK_URLS, LIVE_SOURCES
    ok, problems = [], []
    with tempfile.TemporaryDirectory() as tmp:
        client = PoliteClient(settings, _P(tmp))
        for name in LIVE_SOURCES:
            if not settings["sources"].get(name, {}).get("enabled"):
                continue
            url = CHECK_URLS[name].replace("{date}", today().strftime("%Y%m%d"))
            headers = {"Accept": "application/json"} if name == "es_boe" else None
            try:
                body = client.get(url, headers=headers)
                ok.append(name)
                print(f"OK      {name}: {len(body):,} bytes, robots.txt allows it")
            except Blocked as e:
                problems.append(name)
                print(f"BLOCKED {name}: {e}")
            except requests.RequestException as e:
                problems.append(name)
                print(f"FAILED  {name}: {str(e)[:160]}")
    if problems:
        print(f"Not reachable: {', '.join(problems)}. Those sources will stop safely; nothing is worked around.")
    if not ok:
        print("No source is reachable. Stopping.")
        sys.exit(1)


def cmd_update(args, settings):
    from mpf.update import UpdateError, run_update
    try:
        code = run_update(settings, upload=not args.no_upload)
    except UpdateError as e:
        print(f"\nUPDATE STOPPED: {e}")
        sys.exit(1)
    sys.exit(code)


def cmd_auto(args, settings):
    from mpf import autoupdate
    action = args.cmd
    if action == "auto-check":
        print(autoupdate.auto_check(settings))
    elif action == "auto-install":
        print(autoupdate.install(settings))
    elif action == "auto-uninstall":
        print(autoupdate.uninstall())
    elif action == "auto-status":
        print(autoupdate.status(settings))
    elif action == "auto-pause":
        print(autoupdate.pause(settings))
    elif action == "auto-resume":
        print(autoupdate.resume(settings))
    elif action == "auto-show-plist":
        print(autoupdate.plist_text(settings))
    elif action == "auto-kick-dry":
        print(autoupdate.kick(settings, upload=False))
    elif action == "auto-kick-upload":
        print(autoupdate.kick(settings, upload=True))


def _records_for_ai(settings, with_ai: bool):
    from mpf import review, site
    conn = _open(settings)
    conn.row_factory = __import__("sqlite3").Row
    st = settings if with_ai else {**settings, "_no_ai": True}
    records, _ = site.build_public_records(conn, review.read_review(_review_path(settings)), st, today(),
                                           previous=site.load_previous(ROOT / "site"))
    rows = {r["key"]: dict(r) for r in conn.execute("SELECT * FROM items")}
    # Sources the owner has not yet approved for AI (cost estimate first, owner 2026-11-30): never sent to the AI.
    held = set((settings.get("ai") or {}).get("hold_sources") or [])
    records = [r for r in records if r.get("source") not in held]
    return records, rows


def _ai_extra(args, settings, conf, ledger):
    """Step 5 AI parts: cost first; nothing is sent without --go (or the weekly switch for the self-audit)."""
    from mpf import ai, ai_extras
    records, rows = _records_for_ai(settings, True)
    if args.action == "audit":
        job = ai_extras.audit_job(records, rows, settings)
    elif args.action == "dupes":
        job, pairs = ai_extras.dupes_job(records, rows, settings)
        print(f"Close title pairs (same country and province): {len(pairs)}")
    else:
        conn = _open(settings)
        conn.row_factory = __import__("sqlite3").Row
        job = ai_extras.translate_job(ai_extras.french_rows(conn, settings), settings)
    n, usd = ai_extras.estimate(job, settings)
    print(f"{args.action}: {len(job.items)} requests, {n} not yet saved; cost at most ${usd:.4f} "
          f"(this month so far ${ledger.spent:.4f} of ${ledger.cap:.2f}).")
    weekly_ok = args.action == "audit" and args.weekly and (conf.get("self_audit") or {}).get("enabled")
    if not (args.go or weekly_ok):
        print("Nothing sent. Add --go to run it.")
        return 0
    out = ai.run_job(job, settings, ledger=ledger)
    print(f"  {job.task}: {out['asked']} sent, {out['answered']} answers kept, {out['rejected']} not used, "
          f"{out['pending']} waiting, {out['skipped_cap']} skipped (cap). {out['note']}".rstrip())
    if out.get("warning"):
        print(out["warning"])
    if args.action == "audit":
        res = ai_extras.write_audit(records, settings, ROOT / "review" / "self_audit.csv")
        print(f"  Self-audit: AI agrees with the site on {res['agree']} of {res['checked']}: review/self_audit.csv")
    elif args.action == "dupes":
        print(f"  Pairs answered: {ai_extras.write_dupes(records, rows, settings, ROOT / 'review' / 'duplicate_pairs.csv')}"
              " in review/duplicate_pairs.csv (nothing merged)")
    else:
        print(f"  Full translations (private): {ai_extras.write_private_translations(settings, ROOT / 'private' / 'translations')}"
              " in private/translations/")
    print("\n".join(ledger.summary_lines()))
    return 0


def cmd_ai(args, settings):
    """python -m mpf ai status | run | find. Never fails the weekly update."""
    from mpf import ai, ai_search, ai_sort, ai_summary, ai_title
    if args.action == "status":
        print("\n".join(ai.status(settings)))
        return 0
    conf = ai.conf_of(settings)
    ledger = ai.Ledger(ai.data_dir_of(settings), conf)
    if args.action in ("audit", "dupes", "translate"):
        return _ai_extra(args, settings, conf, ledger)
    if args.action == "find":
        if not args.allow_sonnet and not ai_search.search_conf(settings).get("enabled") and args.weekly:
            print("Web search is off (ai.web_search.enabled: false).")
            return 0
        records, _ = _records_for_ai(settings, True)
        res = ai_search.run(settings, sorted({r.get("title") or "" for r in records}),
                            ROOT / "review" / "candidates_to_review.csv", allow_sonnet=args.allow_sonnet)
        print(f"Web search: {res['candidates']} new candidates in review/candidates_to_review.csv"
              f" ({res['searches']} searches, model {res['model'] or 'none'}; {res['dropped_no_source']} dropped "
              f"for a missing or unseen source link). {res['note']}".strip())
        print(f"Web search cost this run: ${res.get('usd', 0.0):.4f}.")
        print(ai.Ledger(ai.data_dir_of(settings), conf).summary_lines()[-1])
        return 0
    for w in ai.key_warnings(conf):
        print(w)
    records, rows = _records_for_ai(settings, False)
    sort_job, info = ai_sort.build_job(records, rows, settings)
    share = f"{info['sent']} of {info['listed']} listed projects ({100 * info['sent'] // max(1, info['listed'])}%)"
    print(f"AI sorting check: {share} qualify.")
    cache = ai.Cache(ai.data_dir_of(settings))
    for job in (sort_job, ai_summary.build_job(records, rows, settings), ai_title.build_job(records, rows, settings)):
        out = ai.run_job(job, settings, ledger=ledger, cache=cache)
        print(f"  {job.task}: {out['cached']} already saved, {out['asked']} sent, {out['answered']} answers kept, "
              f"{out['rejected']} not used, {out['pending']} waiting in a batch, {out['skipped_cap']} skipped "
              f"(cap). {out['note']}".rstrip())
        if out.get("warning"):
            print(out["warning"])
    records, _ = _records_for_ai(settings, True)
    n = ai_sort.write_disagreements(records, ROOT / "review" / "disagreements.csv")
    print(f"  Rules and AI disagree on {n} projects: review/disagreements.csv")
    from mpf import upkeep
    nd = upkeep.write_data_check(records, ROOT / "review" / "data_check.csv")
    print(f"  Dates to check (AI facts and rules differ): {nd} in review/data_check.csv")
    print("\n".join(ledger.summary_lines()))
    return 0


def cmd_health(args, settings):
    from mpf import health
    action = args.cmd
    if action == "health":
        result = health.run_health(settings)
        print("Health check: " + ("all checks passed" if result["ok"] else f"{len(result['problems'])} problem(s)"))
        for line in result["checks"]:
            print("  " + line)
        if not result["ok"]:
            sys.exit(1)
    elif action == "health-install":
        print(health.install(settings))
    elif action == "health-uninstall":
        print(health.uninstall())
    elif action == "health-status":
        print(health.status(settings))


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m mpf", description="MitiMark")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("ingest", help="fetch sources")
    s.add_argument("--source", action="append", help="only this source (repeatable)")
    s.add_argument("--live", action="store_true", help="all enabled live web sources (used by the scheduled run)")
    sub.add_parser("score", help="score all items")
    s = sub.add_parser("show", help="print top items with evidence")
    s.add_argument("--min-score", type=int, default=40)
    s.add_argument("--limit", type=int, default=20)
    s.add_argument("--source")
    s.add_argument("--test-set", action="store_true", help="show DFO test-set rows instead")
    sub.add_parser("label-template", help="write labels/to_label.csv")
    s = sub.add_parser("eval", help="precision and recall against hand labels")
    s.add_argument("--threshold", type=int)
    s = sub.add_parser("llm", help="optional LLM summaries")
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--min-score", type=int)
    sub.add_parser("review", help="write review/review.csv (every scored item)")
    sub.add_parser("publish", help="build site/ with every item, in tiers")
    sub.add_parser("approved-count", help="print how many items are marked yes")
    s = sub.add_parser("news", help="fetch news feeds and list marine news items (unverified)")
    s.add_argument("--no-fetch", action="store_true", help="use what is already stored")
    s.add_argument("--limit", type=int, default=40)
    s = sub.add_parser("golden", help="check the scoring against the hand-checked test set (review/golden.csv)")
    s.add_argument("action", nargs="?", choices=["run", "add"], default="run")
    s.add_argument("key", nargs="?", help="add: the project key")
    s.add_argument("rating", nargs="?", help="add: strong, possible, weak, exclude, listed or weak_or_off")
    s.add_argument("note", nargs="?", default="", help="add: why this is the right rating")
    s.add_argument("--profile", default="hard-structure", help='buyer profile, or "all" for the full list')
    s.add_argument("--save-baseline", action="store_true", help="store this run as the new 'before'")
    s = sub.add_parser("ai", help="Claude API help: status, run (sorting check and summaries), find (web search)")
    s.add_argument("action", choices=["status", "run", "find", "audit", "dupes", "translate"])
    s.add_argument("--go", action="store_true", help="audit/dupes/translate: send (otherwise only the cost estimate)")
    s.add_argument("--estimate", action="store_true", help="audit/dupes/translate: show the cost only (the default)")
    s.add_argument("--allow-sonnet", action="store_true", help="find: run on Sonnet 5.5 if Haiku cannot search")
    s.add_argument("--weekly", action="store_true", help="find: only if ai.web_search.enabled (weekly update)")
    sub.add_parser("zip-site", help="zip site/ for Netlify Drop")
    sub.add_parser("check-access", help="check the sources still allow us (no cache)")
    s = sub.add_parser("update", help="fetch, score, review file, publish, upload, check the live site")
    s.add_argument("--no-upload", action="store_true", help="do everything except the upload")
    for name, text in [("auto-check", "LaunchAgent check: update if update.days_between_updates (7) days have passed"),
                       ("auto-install", "install the LaunchAgent"), ("auto-uninstall", "remove the LaunchAgent"),
                       ("auto-status", "show automatic update status"), ("auto-pause", "pause automatic updates"),
                       ("auto-resume", "resume automatic updates"), ("auto-show-plist", "print the LaunchAgent file"),
                       ("auto-kick-dry", "start the agent now under launchd: forced, no upload"),
                       ("auto-kick-upload", "start the agent now under launchd: forced, with upload")]:
        sub.add_parser(name, help=text)
    for name, text in [("health", "check the readers and the live site; notify on a problem"),
                       ("health-install", "install the daily health check LaunchAgent"),
                       ("health-uninstall", "remove the health check LaunchAgent"),
                       ("health-status", "show when the health check last ran")]:
        sub.add_parser(name, help=text)
    args = p.parse_args(argv)
    settings = load_settings()
    {"ingest": cmd_ingest, "score": cmd_score, "show": cmd_show, "label-template": cmd_label_template,
     "eval": cmd_eval, "llm": cmd_llm, "review": cmd_review, "publish": cmd_publish,
     "approved-count": cmd_approved_count, "news": cmd_news, "zip-site": cmd_zip_site,
     "check-access": cmd_check_access, "update": cmd_update, "golden": cmd_golden, "ai": cmd_ai,
     **{n: cmd_auto for n in ("auto-check", "auto-install", "auto-uninstall", "auto-status", "auto-pause",
                              "auto-resume", "auto-show-plist", "auto-kick-dry", "auto-kick-upload")},
     **{n: cmd_health for n in ("health", "health-install", "health-uninstall", "health-status")}}[args.cmd](args, settings)


if __name__ == "__main__":
    sys.exit(main())
