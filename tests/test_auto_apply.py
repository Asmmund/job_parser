import time

from auto_apply import CACHE_TTL_DAYS, build_packet, count_origins, fetch_area, prune_cache


def test_prune_cache_drops_old_entries():
    now = 1_000_000
    cache = {
        "old": {"status": "seen", "ts": now - (CACHE_TTL_DAYS + 1) * 86400},
        "fresh": {"status": "seen", "ts": now - 86400},
        "no_ts": {"status": "seen"},
    }

    assert set(prune_cache(cache, now=now)) == {"fresh", "no_ts"}


def test_prune_cache_keeps_recently_written():
    cache = {"fresh": {"status": "seen", "ts": int(time.time())}}

    assert set(prune_cache(cache)) == {"fresh"}


class FakeHH:
    def search(self, text, area=1, page_no=0, extra=None):
        if page_no:
            return []
        return [{"title": "Delivery Manager", "url": "https://hh.ru/vacancy/1"}]


class FakeZarplata:
    def search(self, text, area=1, days=None):
        return [
            {"title": "Delivery Manager", "url": "https://hh.ru/vacancy/1", "origin": "zarplata"},
            {"title": "Руководитель проектов", "url": "https://hh.ru/vacancy/2",
             "origin": "zarplata"},
        ]


def test_fetch_area_merges_sources_and_dedupes_shared_ids():
    jobs = fetch_area(FakeHH(), area=1, pages=1, days=2, zarplata=FakeZarplata())

    assert {j["url"] for j in jobs} == {"https://hh.ru/vacancy/1", "https://hh.ru/vacancy/2"}
    assert {j["url"]: j["origin"] for j in jobs} == {
        "https://hh.ru/vacancy/1": "hh",
        "https://hh.ru/vacancy/2": "zarplata",
    }


def test_fetch_area_survives_zarplata_failure():
    class Broken:
        def search(self, **kwargs):
            raise RuntimeError("rss down")

    jobs = fetch_area(FakeHH(), area=1, pages=1, days=2, zarplata=Broken())

    assert [j["origin"] for j in jobs] == ["hh"]


def test_count_origins_per_source():
    jobs = [{"origin": "hh"}, {"origin": "zarplata"}, {"origin": "zarplata"}, {}]

    assert count_origins(jobs) == {"hh": 2, "zarplata": 2}


def test_fetch_area_defaults_to_three_days_and_includes_career_habr():
    class EmptyHH:
        def search(self, text, area=1, page_no=0, extra=None):
            return []

    class FakeHabr:
        def __init__(self):
            self.days = None

        def search(self, days=None, query=None, pages=1):
            self.days = days
            return [{"title": "Delivery Manager",
                     "url": "https://career.habr.com/vacancies/1000169472"}]

    habr = FakeHabr()
    jobs = fetch_area(EmptyHH(), area=1, pages=1, zarplata=None, career_habr=habr)

    assert habr.days == 3
    assert [j["url"] for j in jobs] == ["https://career.habr.com/vacancies/1000169472"]
    assert jobs[0]["origin"] == "career_habr"
    assert jobs[0]["query"] == "suitable"


def test_cli_fetch_days_default_is_three(monkeypatch):
    import auto_apply

    captured = {}
    monkeypatch.setattr(auto_apply, "cmd_fetch", lambda args: captured.update(vars(args)) or 0)
    monkeypatch.setattr("sys.argv", ["auto_apply.py", "fetch"])
    assert auto_apply.main() == 0
    assert captured["days"] == 3
    assert captured["habr"] is False


def test_fetch_area_records_rejections_with_reasons():
    class Mixed:
        def search(self, text, area=1, page_no=0, extra=None):
            if page_no:
                return []
            return [
                {"title": "Руководитель проекта (жилое строительство)",
                 "url": "https://hh.ru/vacancy/10"},
                {"title": "Senior Delivery Manager", "url": "https://hh.ru/vacancy/11"},
            ]

    decisions = []
    jobs = fetch_area(Mixed(), area=1, pages=1, days=2, zarplata=None, decisions=decisions)

    assert [j["url"] for j in jobs] == ["https://hh.ru/vacancy/11"]
    rejected = [d for d in decisions if not d["accepted"]]
    assert [d["id"] for d in rejected] == ["10"]
    assert "non_it_domain" in rejected[0]["reasons"]
    assert "non_it_domain" in rejected[0]["reason"]
    assert jobs[0]["match"]["accepted"] is True


def test_build_packet_ranks_and_truncates():
    jobs = [
        {"url": "https://hh.ru/vacancy/1", "title": "Руководитель проектов",
         "score": 3, "description": "x" * 900,
         "match": {"score": 3, "breakdown": {"role": 3}}},
        {"url": "https://hh.ru/vacancy/2", "title": "Delivery Manager",
         "score": 9, "description": "y" * 50,
         "match": {"score": 9, "breakdown": {"role": 9}}},
        {"url": "https://hh.ru/vacancy/3", "title": "Руководитель проекта",
         "score": 5, "description": "z" * 50,
         "match": {"score": 5, "breakdown": {"role": 5}}},
    ]

    packet = build_packet(jobs, limit=2)

    assert [p["id"] for p in packet] == ["2", "3"]
    assert packet[0]["score"] == 9
    assert packet[0]["breakdown"] == {"role": 9}
    assert len(jobs[0]["description"]) == 900  # input not mutated


def test_build_packet_caps_description_at_400_chars():
    jobs = [{"url": "https://hh.ru/vacancy/1", "title": "Delivery Manager",
             "description": "d" * 1000}]

    assert len(build_packet(jobs)[0]["description"]) == 400


def test_cmd_fetch_re_evaluates_with_description_and_updates_decision(tmp_path, monkeypatch):
    import json

    import auto_apply

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def search(self, text, area=1, page_no=0, extra=None):
            if page_no:
                return []
            return [
                {"title": "Руководитель проектов", "url": "https://hh.ru/vacancy/20",
                 "company": "A"},
                {"title": "Руководитель проектов", "url": "https://hh.ru/vacancy/21",
                 "company": "B"},
            ]

        def details(self, url):
            if url.endswith("/20"):
                return {"url": url, "title": "Руководитель проектов", "company": "A",
                        "description": "Реставрация и капитальное строительство гостиниц.",
                        "already_responded": False}
            return {"url": url, "title": "Руководитель проектов", "company": "B",
                    "key_skills": ["CRM", "DWH"],
                    "description": "Финтех-платформа: внедрение CRM и DWH, удалённо.",
                    "already_responded": False}

    class FakeZarplata:
        def search(self, *args, **kwargs):
            return []

    monkeypatch.setattr(auto_apply, "HHClient", FakeClient)
    monkeypatch.setattr(auto_apply, "zarplata_client", FakeZarplata())
    monkeypatch.setattr(auto_apply.batch, "career_search", lambda *args, **kwargs: [])
    args = type("Args", (), {
        "cache": str(tmp_path / "seen.json"),
        "area": 1, "pages": 1, "days": 2, "max_details": 10,
        "out": str(tmp_path / "candidates.json"),
        "headless": True, "recheck": False,
        "triage_cache": str(tmp_path / "triage.json"),
        "packet": str(tmp_path / "packet.json"),
        "meta": str(tmp_path / "meta.json"),
        "matches": str(tmp_path / "matches.json"),
        "packet_limit": 25,
    })()

    assert auto_apply.cmd_fetch(args) == 0
    candidates = json.loads((tmp_path / "candidates.json").read_text())
    packet = json.loads((tmp_path / "packet.json").read_text())
    decisions = json.loads((tmp_path / "matches.json").read_text())
    meta = json.loads((tmp_path / "meta.json").read_text())

    assert [c["url"] for c in candidates] == ["https://hh.ru/vacancy/21"]
    assert candidates[0]["match"]["accepted"] is True
    assert candidates[0]["match"]["breakdown"]["domain"] == 3
    assert candidates[0]["score"] == sum(candidates[0]["match"]["breakdown"].values())
    assert [p["id"] for p in packet] == ["21"]
    by_url = {d["url"]: d for d in decisions}
    assert len(decisions) == 2
    assert by_url["https://hh.ru/vacancy/20"]["accepted"] is False
    assert "non_it_domain" in by_url["https://hh.ru/vacancy/20"]["reasons"]
    assert by_url["https://hh.ru/vacancy/21"]["accepted"] is True
    assert meta["rejected"].get("non_it_domain", 0) >= 1


def test_cmd_apply_skips_sent_vacancy_and_journals_normalized_result(
        tmp_path, monkeypatch, capsys):
    import json

    import auto_apply

    monkeypatch.chdir(tmp_path)
    letters = tmp_path / "letters.json"
    letters.write_text(json.dumps({"letters": [
        {"url": "https://hh.ru/vacancy/1", "title": "Already sent", "text": "first"},
        {"url": "https://hh.ru/vacancy/2", "title": "Questionnaire", "text": "second"},
    ]}), encoding="utf-8")
    (tmp_path / "applied_log.json").write_text(
        json.dumps({"1": "sent"}), encoding="utf-8")

    class FakeClient:
        apply_calls = []

        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def apply(self, url, text):
            self.apply_calls.append((url, text))
            return False, "no_letter_field"

    monkeypatch.setattr(auto_apply, "HHClient", FakeClient)
    args = type("Args", (), {
        "letters": str(letters), "only": None, "pause": 0, "headless": True,
    })()

    assert auto_apply.cmd_apply(args) == 0
    assert FakeClient.apply_calls == [("https://hh.ru/vacancy/2", "second")]
    applied = json.loads((tmp_path / "applied_log.json").read_text(encoding="utf-8"))
    seen = json.loads((tmp_path / "seen_jobs.json").read_text(encoding="utf-8"))
    assert applied == {"1": "sent", "2": "blocked:employer_questionnaire"}
    assert seen["2"]["status"] == "open"
    assert seen["2"]["title"] == "Questionnaire"
    assert "1" not in seen
    assert "already sent" in capsys.readouterr().err


def test_cmd_apply_retries_non_sent_and_persists_before_teardown(
        tmp_path, monkeypatch, capsys):
    import json

    import auto_apply

    monkeypatch.chdir(tmp_path)
    letters = tmp_path / "letters.json"
    letters.write_text(json.dumps({"letters": [
        {"url": "https://hh.ru/vacancy/1", "title": "Finished", "text": "first"},
        {"url": "https://hh.ru/vacancy/2", "title": "Retry", "text": "second"},
    ]}), encoding="utf-8")
    (tmp_path / "applied_log.json").write_text(json.dumps({
        "1": "sent:questionnaire_filled",
        "2": "blocked:captcha",
    }), encoding="utf-8")
    (tmp_path / "seen_jobs.json").write_text(json.dumps({
        "keep": {"status": "seen", "title": "Keep", "ts": 1},
    }), encoding="utf-8")

    class FakeClient:
        apply_calls = []

        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            applied = json.loads((tmp_path / "applied_log.json").read_text(encoding="utf-8"))
            seen = json.loads((tmp_path / "seen_jobs.json").read_text(encoding="utf-8"))
            assert applied["2"] == "sent"
            assert seen["2"]["status"] == "sent"
            assert seen["keep"]["title"] == "Keep"
            return False

        def apply(self, url, text):
            self.apply_calls.append((url, text))
            return True, "sent"

    monkeypatch.setattr(auto_apply, "HHClient", FakeClient)
    args = type("Args", (), {
        "letters": str(letters), "only": None, "pause": 0, "headless": True,
    })()

    assert auto_apply.cmd_apply(args) == 0
    assert FakeClient.apply_calls == [("https://hh.ru/vacancy/2", "second")]
    applied = json.loads((tmp_path / "applied_log.json").read_text(encoding="utf-8"))
    seen = json.loads((tmp_path / "seen_jobs.json").read_text(encoding="utf-8"))
    assert applied == {"1": "sent:questionnaire_filled", "2": "sent"}
    assert seen["keep"] == {"status": "seen", "title": "Keep", "ts": 1}
    assert seen["2"]["status"] == "sent"
    assert seen["2"]["title"] == "Retry"
    assert capsys.readouterr().err == "[skip] 1 already sent\n[sent] 2 Retry\n"


def test_cmd_apply_false_sent_keeps_applied_and_opens_seen(
        tmp_path, monkeypatch, capsys):
    import json

    import auto_apply

    monkeypatch.chdir(tmp_path)
    letters = tmp_path / "letters.json"
    letters.write_text(json.dumps({"letters": [
        {"url": "https://hh.ru/vacancy/1", "title": "T1", "text": "L1"},
    ]}), encoding="utf-8")

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def apply(self, url, text):
            return False, "sent"

    monkeypatch.setattr(auto_apply, "HHClient", FakeClient)
    args = type("Args", (), {
        "letters": str(letters), "only": None, "pause": 0, "headless": True,
    })()

    assert auto_apply.cmd_apply(args) == 0
    applied = json.loads((tmp_path / "applied_log.json").read_text(encoding="utf-8"))
    seen = json.loads((tmp_path / "seen_jobs.json").read_text(encoding="utf-8"))
    assert applied == {"1": "sent"}
    assert seen["1"]["status"] == "open"
    assert seen["1"]["title"] == "T1"
    assert capsys.readouterr().err == "[sent] 1 T1\n"


def test_cmd_apply_writes_applied_log_before_seen_jobs(tmp_path, monkeypatch):
    import json
    import pathlib

    import auto_apply
    import journals

    monkeypatch.chdir(tmp_path)
    letters = tmp_path / "letters.json"
    letters.write_text(json.dumps({"letters": [
        {"url": "https://hh.ru/vacancy/1", "title": "T1", "text": "L1"},
    ]}), encoding="utf-8")
    writes = []
    original = journals.write_json

    def recording_write(path, data):
        writes.append((pathlib.Path(path).name, data))
        original(path, data)

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def apply(self, url, text):
            return True, "sent"

    monkeypatch.setattr(auto_apply, "HHClient", FakeClient)
    monkeypatch.setattr(journals, "write_json", recording_write)
    args = type("Args", (), {
        "letters": str(letters), "only": None, "pause": 0, "headless": True,
    })()

    assert auto_apply.cmd_apply(args) == 0
    assert [name for name, _ in writes] == ["applied_log.json", "seen_jobs.json"]
    assert writes[0][1]["1"] == "sent"
    assert writes[1][1]["1"]["status"] == "sent"
