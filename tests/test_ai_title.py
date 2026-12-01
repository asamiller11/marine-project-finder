"""English titles for notices in other languages (owner, 2026-12-01)."""
from mpf import ai, ai_title


def _row(title="Høring: Ansøgning om 4 stenrev i Lillebælt", lang="da", key="dk_mst:1"):
    return {"key": key, "title": title, "language": lang, "source": "dk_mst"}


def _hit(row, english, version=ai_title.PROMPT_VERSION):
    return {row["key"]: {"v": version, "hash": ai.text_hash(ai_title.title_text(row)), "answer": {"english": english}}}


def test_check_keeps_one_line_and_rejects_made_up_numbers():
    text = "Danish: Høring: Ansøgning om 4 stenrev i Lillebælt"
    assert ai_title.check({"english": "Consultation:\n application for 4 stone reefs in Lillebælt"}, text) == \
        {"english": "Consultation: application for 4 stone reefs in Lillebælt"}
    assert ai_title.check({"english": "Consultation on 5 stone reefs"}, text) is None
    assert ai_title.check({"english": ""}, text) is None
    assert ai_title.check({"english": "Danish: Consultation on 4 stone reefs"}, text) == \
        {"english": "Consultation on 4 stone reefs"}
    assert ai_title.check({"english": "x" * 401}, text) is None


def test_saved_english_title_replaces_the_original_and_keeps_it():
    row = _row()
    rec = {"id": row["key"], "title": row["title"]}
    ai_title.apply_saved(rec, row, _hit(row, "Consultation: application for 4 stone reefs in Lillebælt"))
    assert rec["title"] == "Consultation: application for 4 stone reefs in Lillebælt"
    assert rec["title_original"] == row["title"] and rec["title_lang"] == "da"


def test_no_swap_for_english_notices_changed_titles_or_old_versions():
    en = _row("Pier 12 repairs", "en")
    rec = {"id": en["key"], "title": en["title"]}
    ai_title.apply_saved(rec, en, _hit(en, "Something else"))
    assert rec["title"] == "Pier 12 repairs" and "title_original" not in rec
    row = _row()
    stale = _hit(row, "Old answer")
    row2 = dict(row, title=row["title"] + " (ændret)")
    rec = {"id": row["key"], "title": row2["title"]}
    ai_title.apply_saved(rec, row2, stale)                      # the title changed since the answer was saved
    assert "title_original" not in rec
    rec = {"id": row["key"], "title": row["title"]}
    ai_title.apply_saved(rec, row, _hit(row, "Consultation", version="title-en-v0"))
    assert "title_original" not in rec


def test_job_sends_only_the_title_of_non_english_notices():
    rows = {"dk_mst:1": _row(), "iaac:2": _row("Wharf repair", "en", "iaac:2")}
    recs = [{"id": "dk_mst:1"}, {"id": "iaac:2"}]
    settings = {"ai": {"model": "claude-haiku-5-5", "hold_sources": []}, "sources": {}}
    job = ai_title.build_job(recs, rows, settings)
    assert [k for k, *_ in job.items] == ["dk_mst:1"]
    _, text, params = job.items[0]
    assert text == "Danish: Høring: Ansøgning om 4 stenrev i Lillebælt"
    assert "<title>" in params["messages"][0]["content"] and params["max_tokens"] <= 1500


def test_project_page_shows_the_original_title_under_the_english_one():
    from mpf.site import _original_title_html
    html = _original_title_html({"title_original": "Høring <x>", "title_lang": "da"})
    assert "translated automatically from Danish" in html and 'lang="da"' in html and "&lt;x&gt;" in html
    assert _original_title_html({"title": "Pier"}) == ""
