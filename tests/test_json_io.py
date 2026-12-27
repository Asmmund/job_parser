"""Shared JSON helpers: strict pipeline reads and tolerant report reads."""
import json

import pytest

import json_io


def test_strict_read_returns_default_only_when_missing(tmp_path):
    missing = tmp_path / "missing.json"
    assert json_io.read_json(missing, []) == []

    path = tmp_path / "data.json"
    path.write_text('{"ok": 1}', encoding="utf-8")
    assert json_io.read_json(path, {}) == {"ok": 1}

    path.write_text("{broken", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        json_io.read_json(path, {})


def test_tolerant_read_warns_and_falls_back_on_malformed_json(tmp_path, capsys):
    path = tmp_path / "report.json"
    path.write_text("{broken", encoding="utf-8")

    assert json_io.read_json_or_default(path, {}) == {}
    err = capsys.readouterr().err
    assert "[warn]" in err
    assert str(path) in err


def test_tolerant_read_treats_missing_and_non_files_as_absent(tmp_path):
    directory = tmp_path / "directory"
    directory.mkdir()
    sentinel = object()

    assert json_io.read_json_or_default(tmp_path / "missing.json", sentinel) is sentinel
    assert json_io.read_json_or_default(directory, sentinel) is sentinel
