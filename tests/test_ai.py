"""Sorting v3 Steps 2 to 4 (owner, 2026-11-28): the Claude API parts, tested with a fake client (nothing is billed)."""
import json
from datetime import date
from types import SimpleNamespace as NS

import pytest

from mpf import ai, ai_search, ai_sort, ai_summary

NOTICE = ("Breakwater Reconstruction at Port Morien\n\nThe proposed reconstructed breakwater will be orientated in "
          "the same ell configuration with the stem measuring approximately 185 m long.")
QUOTE = "the stem measuring approximately 185 m long"


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(ai, "_keychain", lambda service: None)
    return {"data_dir": str(tmp_path), "ai": {"use_batch": False, "monthly_cap_usd": 5}, "tiers": {}}


def _msg(payload, input_tokens=1000, output_tokens=200, stop="end_turn", content=None, searches=0):
    usage = NS(input_tokens=input_tokens, output_tokens=output_tokens, cache_creation_input_tokens=0,
               cache_read_input_tokens=0, server_tool_use=NS(web_search_requests=searches))
    blocks = content if content is not None else [NS(type="text", text=json.dumps(payload))]
    return NS(content=blocks, usage=usage, stop_reason=stop, model="claude-haiku-5-5")


class FakeMessages:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def create(self, **params):
        self.calls.append(params)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def fake_client(replies):
    return NS(messages=FakeMessages(replies))


def sort_answer(rating="strong", quote=QUOTE, stage="under review", marine="yes"):
    return {"rating": rating, "structure_type": "rubble mound breakwater", "size": "185 m", "stage": stage,
            "marine": marine, "reason": "A rebuilt breakwater in the sea.", "quote": quote}


def test_no_key_means_rules_only_and_nothing_is_sent(settings):
    job = ai.Job("sort", "v", ai_sort.check)
    job.add("k1", NOTICE, ai_sort.params_for(NOTICE, ai.conf_of(settings)))
    out = ai.run_job(job, settings, log=lambda *_: None)
    assert out["asked"] == 0 and "no API key" in out["note"]


def test_key_is_read_from_the_keychain_and_never_shown(settings, monkeypatch):
    monkeypatch.setattr(ai, "_keychain", lambda service: "sk-ant-SECRET-123" if service else None)
    conf = ai.conf_of(settings)
    assert ai.api_key(conf) == "sk-ant-SECRET-123"
    text = "\n".join(ai.status(settings))
    assert "SECRET" not in text and "Keychain" in text


def test_answers_are_cached_by_text_hash_and_logged(settings, tmp_path):
    client = fake_client([_msg(sort_answer())])
    job = ai.Job("sort", ai_sort.PROMPT_VERSION, ai_sort.check)
    job.add("k1", NOTICE, ai_sort.params_for(NOTICE, ai.conf_of(settings)))
    out = ai.run_job(job, settings, client=client, log=lambda *_: None)
    assert out["answered"] == 1
    again = ai.run_job(job, settings, client=client, log=lambda *_: None)
    assert again["cached"] == 1 and again["asked"] == 0 and len(client.messages.calls) == 1
    lines = (tmp_path / "ai_usage.jsonl").read_text().splitlines()
    assert json.loads(lines[0])["input_tokens"] == 1000
    # Haiku 5.5: 1000 in at $0.10/M + 200 out at $0.50/M
    assert ai.Ledger(tmp_path, ai.conf_of(settings)).spent == pytest.approx(0.0002)


def test_monthly_cap_stops_calls(settings, tmp_path):
    settings["ai"]["monthly_cap_usd"] = 0.0001
    client = fake_client([_msg(sort_answer())])
    job = ai.Job("sort", "v", ai_sort.check)
    job.add("k1", NOTICE, ai_sort.params_for(NOTICE, ai.conf_of(settings)))
    out = ai.run_job(job, settings, client=client, log=lambda *_: None)
    assert out["asked"] == 0 and out["skipped_cap"] == 1 and not client.messages.calls


def test_api_failure_falls_back_to_rules(settings):
    client = fake_client([RuntimeError("boom")])
    job = ai.Job("sort", "v", ai_sort.check)
    job.add("k1", NOTICE, ai_sort.params_for(NOTICE, ai.conf_of(settings)))
    out = ai.run_job(job, settings, client=client, log=lambda *_: None)
    assert out["answered"] == 0 and "rules used" in out["note"]


def test_request_uses_haiku_strict_json_and_prompt_caching(settings):
    p = ai_sort.params_for(NOTICE, ai.conf_of(settings))
    assert p["model"] == "claude-haiku-5-5"
    assert p["output_config"]["format"]["type"] == "json_schema"
    assert p["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "temperature" not in p and p["max_tokens"] <= 2000


class FakeBatches:
    def __init__(self, reply):
        self.reply, self.created = reply, []

    def create(self, requests):
        self.created.append(requests)
        return NS(id="msgbatch_1")

    def retrieve(self, bid):
        return NS(processing_status="ended")

    def results(self, bid):
        return [NS(custom_id=r["custom_id"], result=NS(type="succeeded", message=self.reply))
                for r in self.created[-1]]


def test_batch_reserves_then_settles_the_real_cost(settings, tmp_path):
    settings["ai"]["use_batch"] = True
    batches = FakeBatches(_msg(sort_answer()))
    client = NS(messages=NS(create=None, batches=batches))
    job = ai.Job("sort", ai_sort.PROMPT_VERSION, ai_sort.check)
    job.add("nl_ea:1", NOTICE, ai_sort.params_for(NOTICE, ai.conf_of(settings)))
    out = ai.run_job(job, settings, client=client, log=lambda *_: None)
    assert out["answered"] == 1 and batches.created[0][0]["custom_id"].startswith("sort-")
    # half price: (1000 * 0.10 + 200 * 0.50) / 1e6 / 2
    assert ai.Ledger(tmp_path, ai.conf_of(settings)).spent == pytest.approx(0.0001)
    assert json.loads((tmp_path / "ai_pending.json").read_text()) == {}


def _rec(tier="possible", score=45, stage=None):
    return {"id": "k1", "tier": tier, "tier_label": "x", "win": {"stage": stage} if stage else {},
            "profiles": {"hard-structure": {"tier": tier, "score": score, "because": "rules"}}}


def _answers(answer, text=NOTICE):
    return {"k1": {"hash": ai.text_hash(text), "v": ai_sort.PROMPT_VERSION, "model": "claude-haiku-5-5",
                   "answer": ai_sort.check(answer, text)}}


ROW = {"title": NOTICE.split("\n\n")[0], "full_text": NOTICE.split("\n\n")[1]}


def test_ai_answer_wins_when_its_quote_is_in_the_notice():
    rec = _rec()
    ai_sort.apply_saved(rec, ROW, _answers(sort_answer("strong")), {})
    p = rec["profiles"]["hard-structure"]
    assert p["tier"] == "strong" and p["score"] == 60 and rec["ai"]["disagrees"] and p["rule_tier"] == "possible"


def test_ai_answer_ignored_when_quote_is_made_up():
    rec = _rec()
    ai_sort.apply_saved(rec, ROW, _answers(sort_answer("strong", quote="a quote that is not in the notice")), {})
    assert rec["profiles"]["hard-structure"]["tier"] == "possible" and not rec["ai"]["used"]


def test_stage_cap_still_comes_after_the_ai():
    rec = _rec(stage="under_construction")
    ai_sort.apply_saved(rec, ROW, _answers(sort_answer("strong")), {})
    assert rec["profiles"]["hard-structure"]["tier"] == "weak"
    rec = _rec()
    ai_sort.apply_saved(rec, ROW, _answers(sort_answer("strong", stage="approved")), {})
    assert rec["profiles"]["hard-structure"]["tier"] == "possible"


def test_ai_not_marine_takes_project_off_and_gate_is_never_undone():
    rec = _rec()
    ai_sort.apply_saved(rec, ROW, _answers(sort_answer("exclude", marine="no")), {})
    assert rec["tier"] == "notrel" and rec["profiles"]["hard-structure"]["tier"] == "notrel"
    gated = {**_rec(tier="notrel", score=0), "assess": {"gate": "freshwater"}}
    ai_sort.apply_saved(gated, ROW, _answers(sort_answer("strong")), {})
    assert gated["profiles"]["hard-structure"]["tier"] == "notrel"


def test_changed_notice_is_not_matched_to_an_old_answer():
    rec = _rec()
    ai_sort.apply_saved(rec, {**ROW, "full_text": ROW["full_text"] + " Updated."}, _answers(sort_answer("strong")), {})
    assert "ai" not in rec


def test_which_projects_are_sent():
    conf, tiers = {"borderline_points": 4}, {"possible_min": 35, "strong_min": 60}
    assert ai_sort.why_send(_rec("strong", 70), conf, tiers) == "rated Strong"
    assert ai_sort.why_send(_rec("possible", 36), conf, tiers) == "borderline Possible"
    assert ai_sort.why_send(_rec("possible", 47), conf, tiers) is None
    assert ai_sort.why_send({**_rec("weak", 25), "needs_check": ["x"]}, conf, tiers) == "needs a check"
    assert ai_sort.why_send({**_rec("strong", 70), "assess": {"gate": "freshwater"}}, conf, tiers) is None


def test_disagreements_file(tmp_path):
    rec = {**_rec(), "title": "Port Morien"}
    ai_sort.apply_saved(rec, ROW, _answers(sort_answer("strong")), {})
    path = tmp_path / "disagreements.csv"
    assert ai_sort.write_disagreements([rec], path) == 1
    assert "Port Morien" in path.read_text() and "possible" in path.read_text()


def test_summary_checks():
    good = ai_summary.check({"summary": "A breakwater is being rebuilt at Port Morien — in the same shape. "
                                        "The new stem sits in the sea.", "quote": QUOTE}, NOTICE)
    assert "—" not in good["summary"] and ", in the same shape" in good["summary"]
    for bad in ["An exciting project! It is huge.", "One. Two. Three sentences.",
                "A breakwater. Mitigation is required."]:
        with pytest.raises(ValueError):
            ai_summary.check({"summary": bad, "quote": QUOTE}, NOTICE)
    with pytest.raises(ValueError):
        ai_summary.check({"summary": "A breakwater. In the sea.", "quote": "not in the notice at all"}, NOTICE)


def test_summary_shown_with_label_but_owner_summary_wins():
    ans = {"k1": {"hash": ai.text_hash(NOTICE), "v": ai_summary.PROMPT_VERSION,
                  "answer": {"summary": "A breakwater is rebuilt. It sits in the sea.", "quote": QUOTE}}}
    rec = {"id": "k1", "summary": "auto", "summary_note": "auto"}
    ai_summary.apply_saved(rec, ROW, ans)
    assert rec["summary_note"] == "ai" and rec["summary"].startswith("A breakwater")
    mine = {"id": "k1", "summary": "Mine.", "summary_note": "reviewed"}
    ai_summary.apply_saved(mine, ROW, ans)
    assert mine["summary"] == "Mine."
    from mpf.site import _summary_html
    assert "Summarized automatically from the official notice. Always check the original notice." in _summary_html({**rec, "language": "en"})
    assert "written by AI" not in _summary_html({**rec, "language": "en"})
    assert "Vérifiez toujours l&#x27;avis original" in _summary_html({**rec, "language": "fr"})


def _search_settings(settings):
    settings["ai"]["web_search"] = {"regions": ["Nova Scotia, Canada"], "blocked_domains": ["bp.com"]}
    return settings


def test_web_search_stops_and_prices_sonnet_when_haiku_cannot_search(settings, monkeypatch, tmp_path):
    class Bad(Exception):
        pass
    monkeypatch.setattr(ai_search, "_bad_request_class", lambda: Bad)
    client = fake_client([Bad("web search not supported"), Bad("not supported")])
    res = ai_search.run(_search_settings(settings), [], tmp_path / "c.csv", client=client, log=lambda *_: None)
    assert res["model"] is None and "--allow-sonnet" in res["note"] and "$" in res["note"]
    assert len(client.messages.calls) == 2 and not (tmp_path / "c.csv").exists()


def test_web_search_keeps_only_candidates_with_a_seen_source(settings, monkeypatch, tmp_path):
    monkeypatch.setattr(ai_search, "_bad_request_class", lambda: KeyError)
    reply = {"candidates": [
        {"title": "Arichat breakwater", "place": "Arichat", "country": "CA", "kind": "breakwater", "stage": "proposed",
         "source_url": "https://example.ca/arichat", "why": "A new breakwater."},
        {"title": "Made up", "source_url": "https://nowhere.example/x"}]}
    content = [NS(type="web_search_tool_result", content=[NS(url="https://example.ca/arichat/")]),
               NS(type="text", text=json.dumps(reply))]
    client = fake_client([_msg(None, content=content, searches=3)])
    res = ai_search.run(_search_settings(settings), ["Known project"], tmp_path / "c.csv", client=client,
                        today=date(2026, 11, 28), log=lambda *_: None)
    assert res["candidates"] == 1 and res["dropped_no_source"] == 1 and res["searches"] == 3
    call = client.messages.calls[0]
    assert call["tools"][0]["max_uses"] == 10 and call["tools"][0]["blocked_domains"] == ["bp.com"]
    assert "Known project" in call["messages"][0]["content"]
    text = (tmp_path / "c.csv").read_text()
    assert "Arichat" in text and "Made up" not in text
    # 3 searches at $0.01 each, plus tokens
    assert ai.Ledger(tmp_path, ai.conf_of(settings), date(2026, 11, 28)).spent == pytest.approx(0.03 + 0.0002)


def test_web_search_not_run_when_estimate_exceeds_cap(settings, tmp_path):
    settings["ai"]["monthly_cap_usd"] = 0.01
    client = fake_client([])
    res = ai_search.run(_search_settings(settings), [], tmp_path / "c.csv", client=client, log=lambda *_: None)
    assert "cap" in res["note"] and not client.messages.calls


def test_review_disagreements_csv_has_the_owner_columns():
    """review/disagreements.csv (written by every AI run) keeps the columns the owner reads, ending in your_call."""
    import csv
    from mpf import golden
    path = golden.ROOT / "review/disagreements.csv"
    if not path.exists():
        pytest.skip("no AI run yet")
    with path.open(encoding="utf-8") as f:
        header = next(csv.reader(f))
    assert header[:5] == ["key", "title", "rules_said", "ai_said", "now"]
    assert header[-1] == "your_call"


def test_csv_cells_never_start_a_formula():
    assert ai.safe_cell("=HYPERLINK(\"x\")") == "'=HYPERLINK(\"x\")"
    assert ai.safe_cell("-5 m") == "'-5 m"
    assert ai.safe_cell("Breakwater 185 m") == "Breakwater 185 m"
    assert ai.safe_cell(None) == ""


def test_summary_facts_kept_only_when_their_words_are_in_the_notice():
    facts = {"builder": {"value": "Port Morien Harbour Authority", "source": "Harbour Authority of Port Morien"},
             "structure_type": {"value": "breakwater", "source": "reconstructed breakwater"},
             "size": {"value": "185 m stem", "source": "measuring approximately 185 m long"},
             "comment_deadline": {"value": "not stated", "source": ""},
             "decision_date": {"value": "2026-12-01", "source": "made up date"}}
    out = ai_summary.check({"summary": "A breakwater is being rebuilt at Port Morien. Its 185 m stem is in the sea.",
                            "quote": QUOTE, "facts": facts}, NOTICE)
    assert set(out["facts"]) == {"structure_type", "size"}      # builder and decision words are not in the notice


def test_owner_test_cases_are_always_sent():
    rec = {"id": "qc_ree:3211-04-069", "tier": "weak", "profiles": {"hard-structure": {"tier": "weak", "score": 31}}}
    assert ai_sort.why_send(rec, {"always_check": ["qc_ree:3211-04-069"]}, {}) == "owner's test case"
    assert ai_sort.why_send({**rec, "id": "other"}, {"always_check": ["qc_ree:3211-04-069"]}, {}) is None


def test_key_problems_are_named_and_expiry_warns():
    class AuthenticationError(Exception):
        status_code = 401
    class BadRequestError(Exception):
        status_code = 400
    assert "rejected" in ai.key_problem(AuthenticationError("invalid x-api-key"))
    assert "credit" in ai.key_problem(BadRequestError("Your credit balance is too low to access the API"))
    assert ai.key_problem(ValueError("other")) is None
    assert ai.key_warnings({"key_expires": "2026-12-05"}, date(2026, 11, 28))[0].startswith("WARNING: the API key expires")
    assert "expired" in ai.key_warnings({"key_expires": "2026-11-01"}, date(2026, 11, 28))[0]
    assert ai.key_warnings({"key_expires": "2027-06-01"}, date(2026, 11, 28)) == []
    assert ai.key_warnings({"key_expires": ""}, date(2026, 11, 28)) == []


def test_auth_failure_falls_back_to_rules(settings):
    class AuthenticationError(Exception):
        status_code = 401
    class Boom:
        class messages:
            @staticmethod
            def create(**kw):
                raise AuthenticationError("invalid key")
    job = ai.Job("sort", "v", lambda d, t: d)
    job.add("k1", NOTICE, {"model": "claude-haiku-5-5", "max_tokens": 100})
    out = ai.run_job(job, settings, client=Boom())
    assert out["warning"].startswith("WARNING: the API key was rejected") and out["answered"] == 0


def test_self_audit_sample_is_stable_within_a_week():
    from mpf import ai_extras
    recs = [{"id": f"k{i}", "profiles": {"hard-structure": {"tier": "possible"}}} for i in range(50)]
    a = ai_extras.audit_sample(recs, 20, date(2026, 11, 30))
    b = ai_extras.audit_sample(recs, 20, date(2026, 12, 4))
    c = ai_extras.audit_sample(recs, 20, date(2026, 12, 8))
    assert [r["id"] for r in a] == [r["id"] for r in b] and len(a) == 20
    assert [r["id"] for r in a] != [r["id"] for r in c]


def test_duplicate_answer_needs_a_checked_quote_from_each_notice():
    from mpf import ai_extras
    text = "Port Morien breakwater rebuild" + ai_extras.SEP + "Breakwater at Port Morien, Cape Breton"
    ok = ai_extras._dupes_check({"same": "same", "reason": "r", "quote_a": "Port Morien breakwater",
                                 "quote_b": "Breakwater at Port Morien"}, text)
    bad = ai_extras._dupes_check({"same": "same", "reason": "r", "quote_a": "Port Morien breakwater",
                                  "quote_b": "a quote that is not there"}, text)
    assert ok["verified"] and not bad["verified"]


def test_translation_keeps_only_quotes_found_in_the_french_notice(tmp_path):
    from mpf import ai_extras
    fr = "Le projet prévoit la reconstruction du brise-lames de 200 m."
    out = ai_extras._tr_check({"translation": "The project includes rebuilding the 200 m breakwater.",
                               "quotes": [{"fr": "la reconstruction du brise-lames de 200 m", "en": "rebuilding the 200 m breakwater"},
                                          {"fr": "inventé", "en": "made up"}]}, fr)
    assert [q["en"] for q in out["quotes"]] == ["rebuilding the 200 m breakwater"]


def test_full_translations_stay_private(tmp_path, settings):
    from mpf import ai_extras
    c = ai.Cache(tmp_path)
    c.put("translate", "qc_ree:1", "x", "v", {"translation": "Full text", "quotes": []}, "claude-haiku-5-5")
    c.save()
    n = ai_extras.write_private_translations(settings, tmp_path / "private" / "translations")
    assert n == 1 and (tmp_path / "private" / "translations" / "qc_ree_1.md").exists()
    import inspect
    from mpf import site
    assert "translation\"]" not in inspect.getsource(site)     # the site never reads the full translation


def test_sentence_count_ignores_abbreviations_and_required_rule_is_narrow():
    s = ("St. John's Dockyard Limited is proposing upgrades at St. John's Harbour, including new berths. "
         "The provincial minister has decided that an Environmental Preview Report is required.")
    assert ai_summary.count_sentences(s) == 2
    assert ai_summary.count_sentences("One. Two. Three.") == 3
    assert not ai_sort.REQUIRED_WORDS.search("an Environmental Preview Report is required")
    assert ai_sort.REQUIRED_WORDS.search("Habitat compensation is required for the infill")
    assert ai_sort.REQUIRED_WORDS.search("The project requires fish habitat offsetting")
    assert ai_sort.REQUIRED_WORDS.search("The builder must compensate for lost habitat")


def test_ai_exclude_on_a_marine_project_goes_no_lower_than_weak():
    rec = {"id": "k1", "tier": "possible", "tier_label": "x", "profiles": {"hard-structure": {"tier": "possible", "score": 50}}}
    row = {"title": "Muir Mhor", "full_text": "The Scottish Ministers granted consent for the offshore wind farm."}
    ans = {"k1": {"hash": ai.text_hash(ai_sort.notice_text(row)), "v": ai_sort.PROMPT_VERSION, "model": "m",
                  "answer": {"rating": "exclude", "marine": "yes", "verified": True, "stage": "approved",
                             "reason": "already approved", "quote": "granted consent for the offshore wind farm"}}}
    ai_sort.apply_saved(rec, row, ans, {})
    assert rec["profiles"]["hard-structure"]["tier"] == "weak" and rec["tier"] == "possible"


def test_fact_values_and_translations_follow_the_wording_rules():
    facts = {"builder": {"value": "Port authority", "source": "the stem measuring"},
             "size": {"value": "985 m stem", "source": "measuring approximately 185 m long"},
             "structure_type": {"value": "breakwater; habitat compensation is required",
                                "source": "reconstructed breakwater"}}
    out = ai_summary.check_facts(facts, NOTICE)
    assert "size" not in out and "structure_type" not in out      # 985 not in the source; 'required' wording
    from mpf import ai_extras
    fr = "Le projet prévoit la reconstruction du brise-lames de 200 m."
    got = ai_extras._tr_check({"translation": "x", "quotes": [
        {"fr": "la reconstruction du brise-lames de 200 m", "en": "An amazing rebuild!"}]}, fr)
    assert got["quotes"] == []


def test_size_fact_is_never_a_pipeline_or_path_length():
    text = "Vancouver Airport Fuel Delivery. A new marine terminal and a 15 kilometre pipeline to YVR. The new jetty is 200 m long."
    out = ai_summary.check_facts({"size": {"value": "15 kilometre pipeline", "source": "a 15 kilometre pipeline to YVR"}}, text)
    assert "size" not in out
    out = ai_summary.check_facts({"size": {"value": "200 m jetty", "source": "The new jetty is 200 m long"}}, text)
    assert out["size"]["value"] == "200 m jetty"


def test_size_fact_with_square_metres_is_kept():
    text = "The aligning structure is up to 120 m long on 13-16 monopiles, with a 350 m² marshalling area."
    out = ai_summary.check_facts({"size": {"value": "120 m structure on 13-16 monopiles; 350 m² area",
                                           "source": "up to 120 m long on 13-16 monopiles, with a 350 m² marshalling area"}}, text)
    assert "size" in out


def test_builder_fact_shows_only_the_notices_own_words_and_no_person():
    # Owner, 2026-11-29: Matane "SPBSG (Societe du port de Bas-Saint-Laurent)" expanded an acronym the notice does
    # not spell out; St. John's Dockyard showed the cover-letter contact "(Derrick Hong)".
    from mpf import ai_summary as s
    facts = {"builder": {"value": "SPBSG (Société du port de Bas-Saint-Laurent)", "source": "PR1.1 - SPBSG. Avis de projet"}}
    assert s.check_facts(facts, "PR1.1 - SPBSG. Avis de projet")["builder"]["value"] == "SPBSG"
    text = "Derrick Hong St. John’s Dockyard Limited 475 Water Street"
    got = s.check_facts({"builder": {"value": "St. John's Dockyard Limited (Derrick Hong)", "source": text}}, text)
    assert got["builder"]["value"].replace("’", "'") == "St. John's Dockyard Limited"
    assert "Hong" not in got["builder"]["source"]
    t2 = "The proponent is Total Terminals International, LLC. Contact: Jane Smith"
    assert s.check_facts({"builder": {"value": "Total Terminals International, LLC", "source": t2}}, t2)["builder"]["value"] \
        == "Total Terminals International, LLC"
    t3 = "Work by the United States Navy at the pier"
    assert s.check_facts({"builder": {"value": "United States Navy", "source": t3}}, t3)["builder"]["value"] == "United States Navy"
    assert "builder" not in s.check_facts({"builder": {"value": "Derrick Hong", "source": text}}, text)
    assert "builder" not in s.check_facts({"builder": {"value": "Port of Matane Authority", "source": text}}, text)


def test_summary_numbers_and_bracketed_names_must_be_in_the_notice():
    from mpf import ai_summary as s
    assert s.summary_problem("A 120 m structure and a 350 m² area.", "a 120 m aligning structure; 350m² reclaimed") is None
    assert "numbers" in s.summary_problem("A 120 m structure and a 350 m² area.", "an aligning structure")
    assert s.summary_problem("The Société du port (SPBSG) plans works.", "SPBSG. Avis de projet")
    assert s.summary_problem("Peel Ports Group Ltd (PPG) plans works.", "Peel Ports Group Ltd (PPG) proposes") is None


def test_dredging_volume_is_not_labelled_as_a_size():
    from mpf import ai_summary as s
    v = "Up to approximately 418,000 cubic metres of rock and other material may be removed"
    got = s.check_facts({"size": {"value": v, "source": v}}, v)
    assert got["size"]["label"] == "Rock and material to be removed"
    w = "a 560 m berth"
    assert s.check_facts({"size": {"value": "560 m berth", "source": w}}, w)["size"]["label"] == "Size"
