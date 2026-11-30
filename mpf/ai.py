"""Claude API plumbing shared by the AI steps of sorting v3 (owner, 2026-11-28).

Everything here is optional. With no key, no `anthropic` package, the spending cap reached, or any API error, the
caller gets a plain "no AI" answer and the build carries on with the rules alone. Nothing here ever stops an update.

- The key: ANTHROPIC_API_KEY from the environment (a GitHub Actions secret), or else the Mac Keychain item named in
  settings (ai.keychain_service), read at run time with /usr/bin/security. The key is handed straight to the
  client. It is never printed, logged, written to a file or put into the environment of another program.
- Spending: a hard monthly cap in dollars (ai.monthly_cap_usd, default 5). Before any request the cautious cost
  estimate is checked against what is left; a batch reserves its whole estimate before it is sent.
- Every billed call is written to data/ai_usage.jsonl (tokens and dollars) and the month total to
  data/ai_ledger.json. summary_lines() is printed at the end of each run.
- Answers are cached in data/ai_cache.json by task, project and a hash of the exact text sent, so the same notice is
  never sent twice. A new prompt version (PROMPT_VERSION in each task) asks again.
- Batch API (half price) for the weekly run; a batch that has not finished in time is collected on the next run.
- Prompt caching on the fixed instructions (top of every request).
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

DEFAULTS = {
    "enabled": True,
    "model": "claude-haiku-5-5",
    "effort": "low",
    "monthly_cap_usd": 5.0,
    "max_notice_chars": 40000,
    "keychain_service": "mitimark-anthropic-api-key",
    "use_batch": True,
    "batch_wait_minutes": 20,
    "max_requests_per_run": 400,
    # Dollars per million tokens: [input, output]. Prompts over long_prompt_tokens use the long rates.
    "prices_per_mtok": {"claude-haiku-5-5": [0.10, 0.50], "claude-sonnet-5-5": [2.0, 10.0]},
    "long_prompt_tokens": 100000,
    "long_prices_per_mtok": {"claude-haiku-5-5": [0.50, 2.50]},
    "web_search_fee_usd": 0.01,       # per search (USD 10 per 1,000)
}


class NoAI(Exception):
    """The AI step cannot run (no key, no package, switched off, cap reached). Not an error: rules are used."""


def conf_of(settings: dict) -> dict:
    c = {**DEFAULTS, **(settings.get("ai") or {})}
    c["prices_per_mtok"] = {**DEFAULTS["prices_per_mtok"], **((settings.get("ai") or {}).get("prices_per_mtok") or {})}
    return c


def data_dir_of(settings: dict) -> Path:
    from mpf.config import data_dir
    return data_dir(settings)


# ---------------------------------------------------------------------------
# The key

def _keychain(service: str) -> str | None:
    if sys.platform != "darwin" or not service:
        return None
    try:
        out = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", service, "-w"],
                             capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.strip() or None


def api_key(conf: dict) -> str | None:
    """The key, or None. Callers must never print or store what this returns."""
    return os.environ.get("ANTHROPIC_API_KEY") or _keychain(conf.get("keychain_service", ""))


def key_source(conf: dict) -> str:
    """Where a key was found, for status messages (never the key itself)."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "environment (ANTHROPIC_API_KEY)"
    if _keychain(conf.get("keychain_service", "")):
        return f"Mac Keychain ({conf.get('keychain_service')})"
    return "none"


def key_problem(e: Exception) -> str | None:
    """A plain reason when the key itself is the trouble (expired, revoked, no credit), else None."""
    name = type(e).__name__
    msg = str(getattr(e, "message", "") or e).lower()
    if name == "AuthenticationError" or getattr(e, "status_code", None) == 401:
        return "the API key was rejected (expired, revoked or mistyped): make a new key in the Console"
    if name == "PermissionDeniedError" or getattr(e, "status_code", None) == 403:
        return "the API key is not allowed to make this request"
    if "credit balance" in msg or "billing" in msg or "spend limit" in msg or "usage limit" in msg:
        return "the Anthropic account is out of credit or has reached its spend limit"
    return None


def key_warnings(conf: dict, today: date | None = None) -> list[str]:
    """Warnings for the build output when the key's expiry date (ai.key_expires, copied from the Console) is near."""
    raw = str(conf.get("key_expires") or "").strip()
    if not raw or raw.lower() in ("never", "none"):
        return []
    try:
        exp = date.fromisoformat(raw[:10])
    except ValueError:
        return [f"WARNING: ai.key_expires is not a date (YYYY-MM-DD): {raw}"]
    days = (exp - (today or date.today())).days
    if days < 0:
        return [f"WARNING: the API key expired on {exp.isoformat()}. AI steps will fail; the rules are used."]
    if days <= int(conf.get("key_warn_days", 14)):
        return [f"WARNING: the API key expires on {exp.isoformat()} (in {days} days). Make a new one in the Console "
                f"and save it in the Keychain under {conf.get('keychain_service')}."]
    return []


def make_client(conf: dict):
    if not conf.get("enabled", True):
        raise NoAI("the AI steps are switched off (ai.enabled: false)")
    key = api_key(conf)
    if not key:
        raise NoAI("no API key (not in ANTHROPIC_API_KEY or the Mac Keychain)")
    try:
        import anthropic          # optional: pip install anthropic (only where the key exists)
    except ImportError as e:
        raise NoAI("the anthropic package is not installed (pip install anthropic)") from e
    return anthropic.Anthropic(api_key=key, max_retries=2, timeout=120)


# ---------------------------------------------------------------------------
# Money

def _rates(model: str, conf: dict, prompt_tokens: float) -> tuple[float, float]:
    p = (conf.get("prices_per_mtok") or {}).get(model)
    if not p:
        raise NoAI(f"no price set for {model} in ai.prices_per_mtok, so it is not called")
    long = (conf.get("long_prices_per_mtok") or {}).get(model)
    if long and prompt_tokens > int(conf.get("long_prompt_tokens", 100000)):
        p = long
    return float(p[0]), float(p[1])


def usage_dict(u) -> dict:
    keys = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    out = {k: int(getattr(u, k, 0) or 0) for k in keys}
    st = getattr(u, "server_tool_use", None)
    out["web_search_requests"] = int(getattr(st, "web_search_requests", 0) or 0) if st else 0
    return out


def call_cost(usage: dict, model: str, conf: dict, batch: bool = False) -> float:
    prompt = usage.get("input_tokens", 0) + usage.get("cache_creation_input_tokens", 0) \
        + usage.get("cache_read_input_tokens", 0)
    pin, pout = _rates(model, conf, prompt)
    tokens_in = usage.get("input_tokens", 0) + 1.25 * usage.get("cache_creation_input_tokens", 0) \
        + 0.1 * usage.get("cache_read_input_tokens", 0)
    usd = (tokens_in * pin + usage.get("output_tokens", 0) * pout) / 1_000_000
    usd = usd * 0.5 if batch else usd
    return usd + usage.get("web_search_requests", 0) * float(conf.get("web_search_fee_usd", 0.01))


def estimate_cost(chars_in: int, max_out: int, model: str, conf: dict, batch: bool = False, searches: int = 0) -> float:
    """A cautious upper estimate: 3 characters per token in, the full output allowance, no cache discount."""
    tokens_in = chars_in / 3.0
    pin, pout = _rates(model, conf, tokens_in)
    usd = (tokens_in * pin + max_out * pout) / 1_000_000
    return (usd * 0.5 if batch else usd) + searches * float(conf.get("web_search_fee_usd", 0.01))


class Ledger:
    """Dollars spent per calendar month (data/ai_ledger.json) and one line per billed call (data/ai_usage.jsonl)."""

    def __init__(self, data_dir: Path, conf: dict, today: date | None = None):
        self.dir = Path(data_dir)
        self.cap = float(conf.get("monthly_cap_usd", 5.0))
        self.month = (today or date.today()).strftime("%Y-%m")
        self.path = self.dir / "ai_ledger.json"
        self.log_path = self.dir / "ai_usage.jsonl"
        self.data = _load(self.path)
        self.run = {"calls": 0, "usd": 0.0, "input_tokens": 0, "output_tokens": 0, "cached_tokens": 0, "searches": 0}

    @property
    def spent(self) -> float:
        return float((self.data.get(self.month) or {}).get("usd", 0.0))

    @property
    def left(self) -> float:
        return max(0.0, self.cap - self.spent)

    def allows(self, usd: float) -> bool:
        return self.spent + usd <= self.cap + 1e-9

    def add(self, usd: float, task: str, model: str = "", usage: dict | None = None, note: str = "") -> None:
        m = self.data.setdefault(self.month, {"usd": 0.0, "calls": 0})
        m["usd"] = round(m["usd"] + usd, 6)
        if usage is not None:
            m["calls"] += 1
            self.run["calls"] += 1
            self.run["input_tokens"] += usage.get("input_tokens", 0) + usage.get("cache_creation_input_tokens", 0)
            self.run["output_tokens"] += usage.get("output_tokens", 0)
            self.run["cached_tokens"] += usage.get("cache_read_input_tokens", 0)
            self.run["searches"] += usage.get("web_search_requests", 0)
        self.run["usd"] = round(self.run["usd"] + usd, 6)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
        line = {"at": datetime.now().isoformat(timespec="seconds"), "task": task, "model": model,
                "usd": round(usd, 6), **(usage or {}), **({"note": note} if note else {})}
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")

    def summary_lines(self) -> list[str]:
        r = self.run
        return [f"AI this run: {r['calls']} calls, {r['input_tokens']:,} tokens in ({r['cached_tokens']:,} more read "
                f"from the prompt cache), {r['output_tokens']:,} out, {r['searches']} web searches, ${r['usd']:.4f}.",
                f"AI this month ({self.month}): ${self.spent:.4f} of the ${self.cap:.2f} cap."]


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except ValueError:
        return {}


def safe_cell(value) -> str:
    """A CSV cell that a spreadsheet will not run as a formula (text from notices, the model or the web)."""
    v = "" if value is None else str(value)
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


# ---------------------------------------------------------------------------
# The answer cache

def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Cache:
    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / "ai_cache.json"
        self.data = _load(self.path)

    def get(self, task: str, key: str, text: str, version: str) -> dict | None:
        hit = (self.data.get(task) or {}).get(key)
        if hit and hit.get("hash") == text_hash(text) and hit.get("v") == version:
            return hit
        return None

    def put(self, task: str, key: str, text: str, version: str, answer: dict, model: str) -> None:
        self.data.setdefault(task, {})[key] = {"hash": text_hash(text), "v": version, "model": model,
                                               "at": date.today().isoformat(), "answer": answer}

    def answers(self, task: str) -> dict:
        return self.data.get(task) or {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), encoding="utf-8")


def load_answers(settings: dict, task: str) -> dict:
    """Saved answers for one task, for the site build (no API calls)."""
    try:
        return Cache(data_dir_of(settings)).answers(task)
    except Exception:      # noqa: BLE001  a damaged cache never breaks a build
        return {}


# ---------------------------------------------------------------------------
# Requests

def custom_id(task: str, key: str) -> str:
    """Batch ids allow only letters, digits, - and _ (64 at most)."""
    return f"{task[:8]}-{hashlib.sha1(key.encode('utf-8')).hexdigest()[:40]}"


def reply_json(message) -> dict:
    if getattr(message, "stop_reason", "") == "refusal":
        raise ValueError("the model declined this notice")
    if getattr(message, "stop_reason", "") == "max_tokens":
        raise ValueError("the reply was cut off (max_tokens)")
    text = next((b.text for b in message.content if getattr(b, "type", "") == "text"), "")
    return json.loads(text)


class Job:
    """One task's requests: [(project key, text sent, request params)], plus how to check an answer."""

    def __init__(self, task: str, version: str, check):
        self.task, self.version, self.check = task, version, check
        self.items: list[tuple[str, str, dict]] = []

    def add(self, key: str, text: str, params: dict) -> None:
        self.items.append((key, text, params))


def run_job(job: Job, settings: dict, client=None, today: date | None = None, log=print,
            ledger: Ledger | None = None, cache: Cache | None = None) -> dict:
    """Send the requests that have no cached answer, within the cap. Never raises."""
    conf = conf_of(settings)
    ddir = data_dir_of(settings)
    out = {"task": job.task, "asked": 0, "cached": 0, "answered": 0, "rejected": 0, "failed": 0,
           "skipped_cap": 0, "pending": 0, "note": ""}
    cache = cache or Cache(ddir)
    ledger = ledger or Ledger(ddir, conf, today)
    todo = []
    for key, text, params in job.items:
        if cache.get(job.task, key, text, job.version):
            out["cached"] += 1
        else:
            todo.append((key, text, params))
    if not todo:
        return out
    try:
        client = client or make_client(conf)
    except NoAI as e:
        out["note"] = f"{e}; rules used."
        return out
    todo = todo[: int(conf.get("max_requests_per_run", 400))]
    use_batch = bool(conf.get("use_batch", True)) and hasattr(getattr(client, "messages", None), "batches")
    try:
        if use_batch:
            _collect_pending(job, conf, client, ledger, cache, ddir, out, log)
            todo = [t for t in todo if not cache.get(job.task, t[0], t[1], job.version)]
            if todo:
                _send_batch(job, todo, conf, client, ledger, cache, ddir, out, log)
        else:
            _send_one_by_one(job, todo, conf, client, ledger, cache, out, log)
    except Exception as e:     # noqa: BLE001  any API trouble: keep what we have, rules for the rest
        out["failed"] += 1
        problem = key_problem(e)
        out["note"] = f"stopped early: {problem or type(e).__name__}; rules used for the rest."
        if problem:
            out["warning"] = f"WARNING: {problem}. The site was built with the rules only for anything not saved."
    cache.save()
    return out


def _accept(job, key, text, message, model, cache, out, log):
    try:
        answer = job.check(reply_json(message), text)
    except (ValueError, KeyError, TypeError) as e:
        out["rejected"] += 1
        log(f"  {job.task}: answer for {key} not used ({e}).")
        return
    if answer is None:
        out["rejected"] += 1
        return
    cache.put(job.task, key, text, job.version, answer, model)
    out["answered"] += 1


def _send_one_by_one(job, todo, conf, client, ledger, cache, out, log):
    for key, text, params in todo:
        est = estimate_cost(len(json.dumps(params)), int(params.get("max_tokens", 1000)), params["model"], conf)
        if not ledger.allows(est):
            out["skipped_cap"] += len(todo) - out["asked"]
            out["note"] = "monthly cap reached; rules used for the rest."
            return
        out["asked"] += 1
        msg = client.messages.create(**params)
        usage = usage_dict(msg.usage)
        ledger.add(call_cost(usage, params["model"], conf), job.task, params["model"], usage)
        _accept(job, key, text, msg, getattr(msg, "model", params["model"]), cache, out, log)


def _pending_path(ddir: Path) -> Path:
    return Path(ddir) / "ai_pending.json"


def _send_batch(job, todo, conf, client, ledger, cache, ddir, out, log):
    reqs, ids, est = [], {}, 0.0
    for key, text, params in todo:
        e = estimate_cost(len(json.dumps(params)), int(params.get("max_tokens", 1000)), params["model"], conf, True)
        if not ledger.allows(est + e):
            out["skipped_cap"] += 1
            continue
        cid = custom_id(job.task, key)
        reqs.append({"custom_id": cid, "params": params})
        ids[cid] = [key, text_hash(text)]
        est += e
    if not reqs:
        out["note"] = "monthly cap reached; rules used."
        return
    batch = client.messages.batches.create(requests=reqs)
    out["asked"] += len(reqs)
    ledger.add(est, job.task, reqs[0]["params"]["model"], None, note=f"reserved for batch {batch.id}")
    pending = _load(_pending_path(ddir))
    pending[batch.id] = {"task": job.task, "ids": ids, "reserved": est, "sent": datetime.now().isoformat(timespec="seconds")}
    _pending_path(ddir).write_text(json.dumps(pending, indent=1), encoding="utf-8")
    log(f"  {job.task}: sent {len(reqs)} notices as one batch (half price); up to ${est:.4f} reserved.")
    deadline = time.time() + 60 * float(conf.get("batch_wait_minutes", 20))
    while time.time() < deadline:
        if client.messages.batches.retrieve(batch.id).processing_status == "ended":
            break
        time.sleep(30)
    _collect_pending(job, conf, client, ledger, cache, ddir, out, log, texts={k: t for k, t, _ in todo})


def _collect_pending(job, conf, client, ledger, cache, ddir, out, log, texts: dict | None = None):
    """Read the results of any finished batch for this task, and settle the reserved money to the real cost."""
    pending = _load(_pending_path(ddir))
    texts = texts or {k: t for k, t, _ in job.items}
    for bid, info in list(pending.items()):
        if info.get("task") != job.task:
            continue
        if client.messages.batches.retrieve(bid).processing_status != "ended":
            out["pending"] += len(info["ids"])
            continue
        actual, model = 0.0, conf["model"]
        for res in client.messages.batches.results(bid):
            key, h = info["ids"].get(res.custom_id, [None, None])
            if res.result.type != "succeeded":
                out["failed"] += 1
                continue
            msg = res.result.message
            model = getattr(msg, "model", model)
            usage = usage_dict(msg.usage)
            usd = call_cost(usage, model, conf, batch=True)
            actual += usd
            ledger.add(usd, job.task, model, usage, note=f"batch {bid}")
            text = texts.get(key)
            if key and text is not None and text_hash(text) == h:   # the notice has not changed since it was sent
                _accept(job, key, text, msg, model, cache, out, log)
        ledger.add(-float(info.get("reserved", 0.0)), job.task, model, None, note=f"release reserve for batch {bid}")
        del pending[bid]
        _pending_path(ddir).write_text(json.dumps(pending, indent=1), encoding="utf-8")


def status(settings: dict) -> list[str]:
    conf = conf_of(settings)
    ledger = Ledger(data_dir_of(settings), conf)
    try:
        import anthropic  # noqa: F401
        pkg = "installed"
    except ImportError:
        pkg = "not installed (pip install anthropic)"
    pend = _load(_pending_path(data_dir_of(settings)))
    return [f"AI steps: {'on' if conf.get('enabled', True) else 'switched off (ai.enabled: false)'}; model {conf['model']}.",
            f"API key: {key_source(conf)}. anthropic package: {pkg}.",
            f"Spent this month: ${ledger.spent:.4f} of the ${ledger.cap:.2f} cap.",
            f"Batches waiting for results: {len(pend)}.",
            f"Key expiry: {conf.get('key_expires') or 'not recorded (set ai.key_expires from the Console)'}."
            ] + key_warnings(conf)
