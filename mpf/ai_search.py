"""Step 4 of sorting v3 (owner, 2026-11-28): a light, capped web search for projects the readers may have missed.

`python -m mpf ai find` asks Claude, with the web search tool, for coastal and marine construction projects
(breakwaters, seawalls, ports, offshore wind, marinas) in the regions MitiMark already covers. It never touches the
site: candidates go to review/candidates_to_review.csv for the owner to approve one by one.

Safety and cost:
- At most ai.web_search.max_searches searches per run (10), enforced by the API (max_uses).
- Haiku 5.5 is tried first. If the API says it cannot use web search, the run stops and prints what the same run
  would cost on Sonnet 5.5 with a smaller search limit; it runs on Sonnet only with --allow-sonnet (owner,
  2026-11-28: "tell me the cost before running it").
- The cautious cost estimate must fit in what is left of the monthly cap, or nothing is sent.
- Every candidate must carry a source link that appeared in the search results of this same run; others are dropped.
- Sites that refuse automated reading are blocked from the search (ai.web_search.blocked_domains).
- Off in the weekly update unless ai.web_search.enabled is true.
"""
from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path

from mpf import ai
from mpf.llm import parse_reply

FIELDS = ["found", "title", "place", "country", "kind", "stage", "source_url", "why", "approve"]
TOOL_TYPES = ["web_search_20260209", "web_search_20250305"]


def search_conf(settings: dict) -> dict:
    c = {"enabled": False, "max_searches": 10, "max_searches_if_sonnet": 4, "fallback_model": "claude-sonnet-5-5",
         "max_tokens": 4000, "max_candidates": 15, "regions": [], "blocked_domains": []}
    c.update(((settings.get("ai") or {}).get("web_search")) or {})
    return c


def prompt(regions: list[str], known_titles: list[str], max_candidates: int, today: date) -> str:
    known = "\n".join(f"- {t}" for t in known_titles[:300])
    return f"""The current date is {today.isoformat()}. Your training data ends well before today's date, so search
for recent public notices, agency pages and news before you answer.

Find coastal and marine construction projects (breakwaters, seawalls, revetments, rock armour, ports, quays and berths,
offshore wind farms, marinas) in these regions: {', '.join(regions)}.
Only projects that are proposed, under review or recently approved, not finished or already being built.
Leave out every project in this list, which we already track:
{known}

Reply with only a JSON object: {{"candidates": [{{"title": ..., "place": ..., "country": ..., "kind": ...,
"stage": ..., "source_url": ..., "why": ...}}]}} with at most {max_candidates} candidates. source_url must be a page
you found in this search. "why" is one plain sentence on what is built in or on the sea. No hype."""


def _result_urls(content) -> set[str]:
    urls = set()
    for b in content:
        if getattr(b, "type", "") == "web_search_tool_result" and isinstance(getattr(b, "content", None), list):
            urls |= {getattr(r, "url", "") for r in b.content if getattr(r, "url", "")}
    return urls


def _norm(u: str) -> str:
    return u.strip().rstrip("/").split("#")[0]


def estimate(conf: dict, model: str, searches: int, max_tokens: int) -> float:
    # Each search's results are read again on later turns, so allow about 15,000 tokens per search, read twice.
    chars = 3 * (6000 + searches * 15000 * 2)
    return ai.estimate_cost(chars, max_tokens, model, conf, batch=False, searches=searches)


def run(settings: dict, known_titles: list[str], out_path: Path, client=None, allow_sonnet: bool = False,
        today: date | None = None, log=print) -> dict:
    """Never raises. Returns a summary dict."""
    conf = ai.conf_of(settings)
    sc = search_conf(settings)
    today = today or date.today()
    res = {"model": None, "searches": 0, "candidates": 0, "dropped_no_source": 0, "note": ""}
    if not sc["regions"]:
        res["note"] = "no regions set (ai.web_search.regions)"
        return res
    ledger = ai.Ledger(ai.data_dir_of(settings), conf, today)
    try:
        client = client or ai.make_client(conf)
    except ai.NoAI as e:
        res["note"] = str(e)
        return res
    import_err = _bad_request_class()
    text = prompt(sc["regions"], known_titles, int(sc["max_candidates"]), today)
    attempts = [(conf["model"], t, int(sc["max_searches"])) for t in TOOL_TYPES]
    fallback = (sc["fallback_model"], TOOL_TYPES[0], int(sc["max_searches_if_sonnet"]))
    message, used = None, None
    for model, tool, n in attempts + [fallback]:
        if (model, tool, n) == fallback and message is None:
            est = estimate(conf, model, n, int(sc["max_tokens"]))
            if not allow_sonnet:
                res["note"] = (f"{conf['model']} cannot use web search. The same run on {model} with at most {n} "
                               f"searches would cost up to about ${est:.2f}. Run again with --allow-sonnet to go ahead.")
                return res
        est = estimate(conf, model, n, int(sc["max_tokens"]))
        if not ledger.allows(est):
            res["note"] = f"not run: up to ${est:.2f} needed, ${ledger.left:.2f} left of this month's cap"
            return res
        tool_def = {"type": tool, "name": "web_search", "max_uses": n}
        if sc["blocked_domains"]:
            tool_def["blocked_domains"] = list(sc["blocked_domains"])
        params = {"model": model, "max_tokens": int(sc["max_tokens"]), "tools": [tool_def],
                  "output_config": {"effort": conf.get("effort", "low")},
                  "messages": [{"role": "user", "content": text}]}
        try:
            message, spent = _call_with_resume(client, params, conf, ledger)
            res["usd"] = round(spent, 4)
            used = (model, n)
            break
        except import_err as e:            # the model or tool version is not supported: try the next one (free)
            log(f"  {model} with {tool}: not available ({str(e)[:120]}).")
            continue
        except Exception as e:             # noqa: BLE001
            res["note"] = f"web search failed: {type(e).__name__}"
            return res
    if message is None:
        res["note"] = "no model could run web search"
        return res
    res["model"], res["searches"] = used[0], int(ai.usage_dict(message.usage).get("web_search_requests", 0))
    found = {_norm(u) for u in _result_urls(message.content)}
    reply = "".join(getattr(b, "text", "") for b in message.content if getattr(b, "type", "") == "text")
    try:   # kept privately so an empty result can be explained (owner, 2026-11-29); never on the site
        last = ai.data_dir_of(settings) / "ai_search_last_reply.json"
        last.parent.mkdir(parents=True, exist_ok=True)
        last.write_text(json.dumps({"at": today.isoformat(), "stop_reason": getattr(message, "stop_reason", ""),
                                    "result_urls": sorted(found), "reply": reply}, indent=1, ensure_ascii=False),
                        encoding="utf-8")
    except OSError:
        pass
    try:
        data = parse_reply(reply)
    except (ValueError, json.JSONDecodeError):
        data = {}
        res["note"] = (f"the reply could not be read as a list (stop reason {getattr(message, 'stop_reason', '')}); "
                       "see data/ai_search_last_reply.json")
    if data and not data.get("candidates"):
        res["note"] = "the model found no new projects; see data/ai_search_last_reply.json"
    rows = []
    for c in (data.get("candidates") or [])[: int(sc["max_candidates"])]:
        url = _norm(str(c.get("source_url") or ""))
        if not url or url not in found or not url.lower().startswith(("https://", "http://")):
            res["dropped_no_source"] += 1
            continue
        rows.append({"found": today.isoformat(), **{k: str(c.get(k) or "")[:300] for k in FIELDS[1:-1]},
                     "source_url": url, "approve": ""})
    res["candidates"] = _append(out_path, rows)
    return res


def _bad_request_class():
    try:
        import anthropic
        return anthropic.BadRequestError
    except ImportError:
        class _Never(Exception):
            pass
        return _Never


def _call_with_resume(client, params, conf, ledger, max_resumes: int = 3):
    """A server-tool turn can pause (stop_reason pause_turn); send it back so the server continues. Every call is
    logged and counted against the cap."""
    msgs = list(params["messages"])
    spent = 0.0
    for _ in range(max_resumes + 1):
        msg = client.messages.create(**{**params, "messages": msgs})
        usage = ai.usage_dict(msg.usage)
        usd = ai.call_cost(usage, params["model"], conf)
        ledger.add(usd, "web_search", params["model"], usage)
        spent += usd
        if msg.stop_reason != "pause_turn":
            return msg, spent
        msgs = msgs + [{"role": "assistant", "content": msg.content}]
    return msg, spent


def _append(path: Path, rows: list[dict]) -> int:
    """Add new candidates (by link) to the review file. Returns how many were new."""
    old = []
    if path.exists():
        with path.open(newline="", encoding="utf-8") as f:
            old = list(csv.DictReader(f))
    seen = {r.get("source_url") for r in old}
    new = [r for r in rows if r["source_url"] not in seen]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in old + new:
            w.writerow({k: ai.safe_cell(r.get(k, "")) for k in FIELDS})
    return len(new)
