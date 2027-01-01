"""Reporting: .env loading, per-source Slack chapters and Block Kit shape.

The webhook comes from .env and the report is built from run artefacts; the
payload must stay one valid Block Kit message with a chapter per source.
"""
import json
import os
import pathlib

import reporting
from env_file import load_env
from reporting import build_blocks, build_payload, status_icon, validate_payload


def test_load_env_reads_values(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text('SLACK_WEBHOOK_URL="https://hooks.example/abc"\n# comment\n\n', encoding="utf-8")
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    assert load_env(env_file) == env_file
    assert os.environ["SLACK_WEBHOOK_URL"] == "https://hooks.example/abc"


def test_load_env_keeps_real_environment(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("SLACK_WEBHOOK_URL=from-file\n", encoding="utf-8")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "from-shell")
    load_env(env_file)
    assert os.environ["SLACK_WEBHOOK_URL"] == "from-shell"


def test_load_env_missing_file_is_not_an_error(tmp_path):
    assert load_env(tmp_path / "absent") is None


def test_status_icon_maps_outcomes():
    assert status_icon("sent") == "✅"
    assert status_icon("sent:questionnaire_filled") == "✅"
    assert status_icon("already_responded_before") == "↩️"
    assert status_icon("skipped:requires_uzbekistan_residency") == "⏭️"
    assert status_icon("blocked:employer_questionnaire") == "⏭️"
    assert status_icon("error:TimeoutError") == "⚠️"


def section_texts(blocks):
    return [b["text"]["text"] for b in blocks
            if b["type"] == "section" and "text" in b]


def test_build_blocks_counts_only_sent():
    letters = [
        {"url": "https://hh.ru/vacancy/1", "title": "Delivery Manager"},
        {"url": "https://hh.ru/vacancy/2/", "title": "Руководитель проектов"},
    ]
    log = {"1": "sent", "2": "already_responded_before"}
    blocks = build_blocks(found=313, opened=20, letters=letters, log=log)

    summary = blocks[1]["text"]["text"]
    assert summary == "*1 submitted* · 2 selected · 20 opened · 313 found"

    lines = section_texts(blocks)
    assert any("https://hh.ru/vacancy/1|Delivery Manager" in line for line in lines)
    assert any(line.startswith("↩️") for line in lines)
    assert blocks[-1]["type"] == "context"


def test_build_blocks_reports_unprocessed_vacancy():
    blocks = build_blocks(found=1, opened=1,
                          letters=[{"url": "https://hh.ru/vacancy/9", "title": "PM"}], log={})
    assert "not_processed" in json.dumps(blocks, ensure_ascii=False)


def test_build_blocks_names_every_source():
    letters = [
        {"url": "https://hh.ru/vacancy/1", "title": "Delivery Manager"},
        {"url": "https://hh.ru/vacancy/2", "title": "Руководитель digital-проекта"},
    ]
    candidates = [
        {"url": "https://hh.ru/vacancy/1", "origin": "hh"},
        {"url": "https://hh.ru/vacancy/2", "origin": "zarplata"},
    ]
    blocks = build_blocks(found=42, opened=2, letters=letters, log={"1": "sent", "2": "sent"},
                          origins={"hh": 30, "zarplata": 12}, candidates=candidates)

    assert blocks[0]["text"]["text"] == "Igor: hh.ru + zarplata.ru + career.habr.com applications"
    assert blocks[1]["text"]["text"] == "*2 submitted* · 2 selected · 2 opened · 42 found"
    lines = section_texts(blocks)
    assert any("vacancy/1|Delivery Manager> — sent" in line and "via" not in line for line in lines)
    assert any("vacancy/2|Руководитель digital-проекта> — sent · via zarplata.ru" in line
               for line in lines)


def test_chapters_render_one_per_configured_source_in_order():
    blocks = build_blocks(found=3, opened=3,
                          letters=[{"url": "https://hh.ru/vacancy/1", "title": "PM"}],
                          log={"1": "sent"})

    headers = [b["text"]["text"] for b in blocks if b["type"] == "header"]
    assert headers == ["Igor: hh.ru + zarplata.ru + career.habr.com applications",
                       "hh.ru", "zarplata.ru", "career.habr.com"]
    dividers = [i for i, b in enumerate(blocks) if b["type"] == "divider"]
    assert len(dividers) == 4  # summary + one per source chapter
    assert blocks[-2]["fields"][0]["text"].startswith("*TOTAL found*")
    assert blocks[-1]["type"] == "context"


def test_zero_vacancy_source_renders_zeros_and_na_rate():
    blocks = build_blocks(found=5, opened=2, letters=[],
                          log={}, origins={"hh": 5},
                          candidates=[{"url": "https://hh.ru/vacancy/1", "origin": "hh"},
                                      {"url": "https://hh.ru/vacancy/2", "origin": "hh"}])

    index = next(i for i, b in enumerate(blocks) if b.get("text", {}).get("text") == "zarplata.ru")
    fields = dict(f["text"].split("\n", 1) for f in blocks[index + 1]["fields"])
    assert fields == {
        "*Found*": "0", "*Opened*": "0", "*Selected*": "0",
        "*Sent*": "0", "*Failed/manual*": "0", "*Acceptance rate*": "n/a",
    }
    assert blocks[index + 2]["text"]["text"] == "✅ — sent: 0 · ↩️ — already: 0 · ⏭️ — skipped: 0"
    assert blocks[index + 3]["type"] == "divider"


def test_unknown_origin_gets_own_chapter():
    blocks = build_blocks(
        found=1, opened=1,
        letters=[{"url": "https://hh.ru/vacancy/7", "title": "Delivery Lead"}],
        log={"7": "sent"}, origins={"hh": 0, "avito": 1},
        candidates=[{"url": "https://hh.ru/vacancy/7", "origin": "avito"}])

    headers = [b["text"]["text"] for b in blocks if b["type"] == "header"]
    assert headers == ["Igor: hh.ru + zarplata.ru + career.habr.com + avito applications",
                       "hh.ru", "zarplata.ru", "career.habr.com", "avito"]
    assert any("via avito" in line for line in section_texts(blocks))


def test_missing_origin_falls_back_to_hh():
    blocks = build_blocks(
        found=1, opened=1,
        letters=[{"url": "https://hh.ru/vacancy/8", "title": "Delivery Manager"}],
        log={"8": "already_responded_before"},
        candidates=[{"url": "https://hh.ru/vacancy/8"}])

    hh_index = next(i for i, b in enumerate(blocks) if b.get("text", {}).get("text") == "hh.ru")
    fields = dict(f["text"].split("\n", 1) for f in blocks[hh_index + 1]["fields"])
    assert fields["*Opened*"] == "1"
    assert fields["*Selected*"] == "1"
    assert fields["*Sent*"] == "0"
    assert fields["*Failed/manual*"] == "1"
    assert any("↩️" in line and "via" not in line for line in section_texts(blocks))


def test_future_source_in_source_names_gets_zero_chapter(monkeypatch):
    monkeypatch.setattr(reporting, "SOURCE_NAMES", {**reporting.SOURCE_NAMES, "avito": "avito.ru"})

    blocks = build_blocks(found=0, opened=0, letters=[], log={})

    headers = [b["text"]["text"] for b in blocks if b["type"] == "header"]
    assert headers == ["Igor: hh.ru + zarplata.ru + career.habr.com + avito.ru applications",
                       "hh.ru", "zarplata.ru", "career.habr.com", "avito.ru"]
    avito = blocks.index({"type": "header", "text": {"type": "plain_text", "text": "avito.ru"}})
    fields = dict(f["text"].split("\n", 1) for f in blocks[avito + 1]["fields"])
    assert fields["*Acceptance rate*"] == "n/a"


def test_career_habr_chapter_reports_links_and_send_stats():
    letters = [
        {"url": "https://hh.ru/vacancy/1", "title": "HH PM"},
        {"url": "https://career.habr.com/vacancies/1000171140", "title": "Habr PM"},
        {"url": "https://career.habr.com/vacancies/1000167908", "title": "Habr PM 2"},
    ]
    candidates = [
        {"url": "https://hh.ru/vacancy/1", "origin": "hh"},
        {"url": "https://career.habr.com/vacancies/1000171140", "origin": "career_habr"},
        {"url": "https://career.habr.com/vacancies/1000167908", "origin": "career_habr"},
    ]
    log = {"1": "sent", "1000171140": "sent", "1000167908": "blocked:captcha"}
    blocks = build_blocks(found=10, opened=3, letters=letters, log=log,
                          origins={"hh": 4, "zarplata": 2, "career_habr": 4},
                          candidates=candidates)

    headers = [b["text"]["text"] for b in blocks if b["type"] == "header"]
    assert headers == ["Igor: hh.ru + zarplata.ru + career.habr.com applications",
                       "hh.ru", "zarplata.ru", "career.habr.com"]
    habr_block = next(i for i, b in enumerate(blocks)
                      if b.get("text", {}).get("text") == "career.habr.com")
    fields = dict(f["text"].split("\n", 1) for f in blocks[habr_block + 1]["fields"])
    assert fields == {
        "*Found*": "4", "*Opened*": "2", "*Selected*": "2",
        "*Sent*": "1", "*Failed/manual*": "1", "*Acceptance rate*": "50%",
    }
    lines = section_texts(blocks)
    assert "📝 Письма: 2 попыток · 50% успешно" in lines
    assert any("<https://career.habr.com/vacancies/1000171140|Habr PM> — sent · "
               "via career.habr.com" in line for line in lines)
    assert any("<https://career.habr.com/vacancies/1000167908|Habr PM 2> — "
               "blocked:captcha · via career.habr.com" in line for line in lines)
    total = next(b for b in blocks if b["type"] == "section" and "fields" in b
                 and b["fields"][0]["text"].startswith("*TOTAL found*"))
    totals = dict(f["text"].split("\n", 1) for f in total["fields"])
    assert totals == {
        "*TOTAL found*": "10", "*TOTAL selected*": "3",
        "*TOTAL sent*": "2", "*TOTAL failed/manual*": "1",
    }
    assert validate_payload(build_payload(found=10, opened=3, letters=letters, log=log,
                                          origins={"hh": 4, "zarplata": 2, "career_habr": 4},
                                          candidates=candidates)) == []


def test_habr_letter_origin_falls_back_to_url_host_without_candidates():
    letters = [
        {"url": "https://hh.ru/vacancy/1", "title": "HH PM"},
        {"url": "https://career.habr.com/vacancies/1000171140", "title": "Habr PM"},
    ]
    blocks = build_blocks(found=0, opened=0, letters=letters,
                          log={"1": "sent", "1000171140": "sent"})
    hh_index = next(i for i, b in enumerate(blocks)
                    if b.get("text", {}).get("text") == "hh.ru")
    habr_index = next(i for i, b in enumerate(blocks)
                      if b.get("text", {}).get("text") == "career.habr.com")
    hh_fields = dict(f["text"].split("\n", 1) for f in blocks[hh_index + 1]["fields"])
    habr_fields = dict(f["text"].split("\n", 1) for f in blocks[habr_index + 1]["fields"])
    assert hh_fields["*Selected*"] == "1"
    assert habr_fields["*Selected*"] == "1"
    assert any("career.habr.com/vacancies/1000171140|Habr PM" in line
               for line in section_texts(blocks))


def test_main_posts_zero_letter_report_for_all_three_sources(tmp_path, monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.example/never")
    posted = {}

    class Response:
        status_code = 200
        text = "ok"

    def fake_post(url, json=None, timeout=None):
        posted["url"] = url
        posted["json"] = json
        return Response()

    monkeypatch.setattr(reporting.requests, "post", fake_post)
    code = reporting.main([
        "--letters", str(tmp_path / "missing-letters.json"),
        "--candidates", str(tmp_path / "missing-candidates.json"),
        "--log", str(tmp_path / "missing-log.json"),
        "--meta", str(tmp_path / "missing-meta.json"),
    ])

    assert code == 0
    assert posted["url"] == "https://hooks.example/never"
    payload = posted["json"]
    assert validate_payload(payload) == []
    headers = [b["text"]["text"] for b in payload["blocks"] if b["type"] == "header"]
    assert headers == ["Igor: hh.ru + zarplata.ru + career.habr.com applications",
                       "hh.ru", "zarplata.ru", "career.habr.com"]
    assert "*0 submitted* · 0 selected · 0 opened · 0 found" in payload["blocks"][1]["text"]["text"]


def test_build_payload_has_text_fallback_and_validates():
    payload = build_payload(found=1, opened=1,
                            letters=[{"url": "https://hh.ru/vacancy/1", "title": "PM"}],
                            log={"1": "sent"}, date="2026-12-19")

    assert payload["username"] == "Igor"
    assert payload["text"] == "Job parser run — 2026-12-19"
    assert validate_payload(payload) == []


def test_validate_payload_rejects_broken_shapes():
    assert validate_payload({"blocks": []})
    broken = {"username": "Igor", "text": "x",
              "blocks": [{"type": "header", "text": {"type": "mrkdwn", "text": "x" * 151}}]}
    assert any("plain_text" in e or "150" in e for e in validate_payload(broken))


def test_dry_run_prints_valid_payload_without_posting(tmp_path, monkeypatch, capsys):
    letters = tmp_path / "letters.json"
    letters.write_text(json.dumps({"letters": [
        {"url": "https://hh.ru/vacancy/1", "title": "Delivery Manager"}]}), encoding="utf-8")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.example/never")

    def boom(*args, **kwargs):
        raise AssertionError("dry-run must not post")

    monkeypatch.setattr(reporting.requests, "post", boom)
    code = reporting.main(["--letters", str(letters), "--candidates", str(tmp_path / "none.json"),
                           "--log", str(tmp_path / "none.json"), "--meta", str(tmp_path / "none.json"),
                           "--dry-run"])

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert validate_payload(payload) == []
    assert payload["text"].startswith("Job parser run — ")


def test_post_report_is_a_thin_wrapper():
    source = pathlib.Path(__file__).resolve().parent.parent.joinpath("post_report.py").read_text(
        encoding="utf-8")
    for forbidden in ("build_blocks", "status_icon", "aggregate", "SourceStats",
                      "SOURCE_NAMES", "requests", "def "):
        assert forbidden not in source
    assert "from reporting import main" in source
    assert "sys.exit(main())" in source
