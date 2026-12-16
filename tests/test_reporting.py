"""Regression tests for the reporting path: .env loading and report building.

The scheduled run failed because the webhook lived only in an interactive shell
and because the report was hand-written. Both are covered here.
"""
import json
import os

import pytest

from env_file import load_env
from post_report import build_blocks, status_icon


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
    assert status_icon("error:TimeoutError") == "⚠️"


def test_build_blocks_counts_only_sent():
    letters = [
        {"url": "https://hh.ru/vacancy/1", "title": "Delivery Manager"},
        {"url": "https://hh.ru/vacancy/2/", "title": "Руководитель проектов"},
    ]
    log = {"1": "sent", "2": "already_responded_before"}
    blocks = build_blocks(found=313, opened=20, letters=letters, log=log)

    summary = blocks[1]["text"]["text"]
    assert "*1 submitted*" in summary
    assert "2 selected" in summary
    assert "20 opened in detail" in summary

    links = [b["text"]["text"] for b in blocks if b["type"] == "section"]
    assert any("https://hh.ru/vacancy/1|Delivery Manager" in line for line in links)
    assert any(line.startswith("↩️") for line in links)
    assert blocks[-1]["type"] == "context"


def test_build_blocks_reports_unprocessed_vacancy():
    blocks = build_blocks(found=1, opened=1,
                          letters=[{"url": "https://hh.ru/vacancy/9", "title": "PM"}], log={})
    assert "not_processed" in json.dumps(blocks, ensure_ascii=False)
