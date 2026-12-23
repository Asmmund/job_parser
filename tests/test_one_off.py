"""One-off vacancy flow: URL/draft rules, duplicate guard, send gate, journals."""
import hashlib
import json
import sys

import pytest

import auto_apply
from hh_client import HHCaptchaError

URL = "https://hh.ru/vacancy/123"
ZARPLATA_URL = "https://zarplata.ru/vacancy/123/?x=1"
TEXT = "Письмо на русском языке."


def token_for(url, text):
    return hashlib.sha256(f"{url}\n{text}".encode()).hexdigest()[:12]


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def write_draft(path, url=URL, title="Delivery Manager", text=TEXT):
    write_json(path, {"letters": [{"url": url, "title": title, "text": text}]})


def run_cli(monkeypatch, capsys, *args):
    monkeypatch.setattr(sys, "argv", ["auto_apply.py", "one", *args])
    rc = auto_apply.main()
    out = capsys.readouterr()
    return rc, out.out, out.err


class FakeHH:
    details_result = {
        "url": URL,
        "title": "Delivery Manager",
        "company": "Acme",
        "salary": "300 000 ₽",
        "description": "CRM and DWH delivery",
        "key_skills": ["CRM", "DWH"],
        "already_responded": False,
    }
    apply_result = (True, "sent")
    details_error = None
    apply_error = None
    instances = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.details_calls = []
        self.apply_calls = []
        self.__class__.instances.append(self)
        if getattr(self, "fail_init", False):
            raise RuntimeError("browser failed to start")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def one_details(self, url):
        self.details_calls.append(url)
        if self.details_error:
            raise self.details_error
        return dict(self.details_result)

    def one_apply(self, url, text):
        self.apply_calls.append((url, text))
        if self.apply_error:
            raise self.apply_error
        return self.apply_result


@pytest.fixture
def fake_hh(monkeypatch):
    FakeHH.instances = []
    FakeHH.details_result = dict(FakeHH.details_result)
    FakeHH.apply_result = (True, "sent")
    FakeHH.details_error = None
    FakeHH.apply_error = None
    FakeHH.fail_init = False
    monkeypatch.setattr(auto_apply, "HHClient", FakeHH)
    return FakeHH


def test_url_normalization_accepts_only_supported_vacancy_links():
    assert auto_apply.canonical_vacancy_url(URL) == URL
    assert auto_apply.canonical_vacancy_url("http://www.hh.ru/vacancy/123/?x=1#f") == URL
    assert auto_apply.canonical_vacancy_url(ZARPLATA_URL) == URL
    assert auto_apply.canonical_vacancy_url("https://www.zarplata.ru/vacancy/123") == URL

    bad = [
        "",
        "   ",
        f" {URL}",
        f"{URL} ",
        "https://evil.example/vacancy/123",
        "https://hh.ru.evil.example/vacancy/123",
        "https://hh.ru/employer/123",
        "https://hh.ru/vacancy/abc",
        "https://hh.ru/vacancy/123/extra",
        "https://hh.ru/vacancy/123//",
        "ftp://hh.ru/vacancy/123",
        f"{URL} {URL}",
        None,
    ]
    assert [auto_apply.canonical_vacancy_url(raw) for raw in bad] == [None] * len(bad)


def test_fetch_returns_canonical_vacancy_json_without_journal(monkeypatch, capsys, tmp_path, fake_hh):
    monkeypatch.chdir(tmp_path)

    rc, out, err = run_cli(monkeypatch, capsys, "--url", ZARPLATA_URL)

    assert rc == 0
    lines = out.splitlines()
    assert len(lines) == 1
    payload = json.loads(out)
    assert payload["status"] == "draft_ready"
    assert payload["id"] == "123"
    assert payload["message"]
    assert payload["vacancy"] == {
        "id": "123",
        "url": URL,
        "title": "Delivery Manager",
        "company": "Acme",
        "salary": "300 000 ₽",
        "description": "CRM and DWH delivery",
        "key_skills": ["CRM", "DWH"],
        "already_responded": False,
    }
    assert fake_hh.instances[0].details_calls == [URL]
    assert fake_hh.instances[0].apply_calls == []
    assert not (tmp_path / "applied_log.json").exists()
    assert not (tmp_path / "seen_jobs.json").exists()
    assert err == ""


def test_invalid_link_returns_json_exit_2_without_browser(monkeypatch, capsys, tmp_path, fake_hh):
    monkeypatch.chdir(tmp_path)

    rc, out, _ = run_cli(monkeypatch, capsys, "--url", "https://evil.example/vacancy/123")

    payload = json.loads(out)
    assert rc == 2
    assert payload["status"] == "invalid_link"
    assert payload["id"] is None
    assert payload["message"]
    assert fake_hh.instances == []
    assert list(tmp_path.iterdir()) == []


def test_fetch_maps_already_responded_and_captcha_honestly(monkeypatch, capsys, tmp_path, fake_hh):
    monkeypatch.chdir(tmp_path)
    FakeHH.details_result["already_responded"] = True

    rc, out, _ = run_cli(monkeypatch, capsys, "--url", URL)
    assert rc == 1
    first = json.loads(out)
    assert first["status"] == "already_responded"
    assert first["id"] == "123"
    assert not (tmp_path / "applied_log.json").exists()

    FakeHH.details_result = dict(FakeHH.details_result, already_responded=False)
    FakeHH.details_error = HHCaptchaError("captcha")
    rc, out, _ = run_cli(monkeypatch, capsys, "--url", URL)
    payload = json.loads(out)
    assert rc == 1
    assert payload["status"] == "blocked:captcha"
    assert "требует действий оператора" in payload["message"]
    assert not (tmp_path / "applied_log.json").exists()
    assert fake_hh.instances[-1].apply_calls == []


def test_fetch_routes_client_noise_to_stderr(monkeypatch, capsys, tmp_path, fake_hh):
    monkeypatch.chdir(tmp_path)

    def noisy_details(url):
        print("[captcha] solve it in the open browser window...", flush=True)
        return dict(FakeHH.details_result)

    FakeHH.one_details = lambda self, url: noisy_details(url)

    rc, out, err = run_cli(monkeypatch, capsys, "--url", URL)

    assert rc == 0
    assert json.loads(out)["status"] == "draft_ready"
    assert out.count("\n") == 1
    assert "[captcha]" in err


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("applied_log.json", '{"123": "sent"}'),
        ("applied_log.json", '{"123": "blocked:captcha"}'),
        ("applied_log.json", '{"123": ""}'),
    ],
)
def test_duplicate_in_applied_log_blocks_every_one_mode(
        monkeypatch, capsys, tmp_path, fake_hh, filename, content):
    monkeypatch.chdir(tmp_path)
    (tmp_path / filename).write_text(content, encoding="utf-8")

    rc, out, _ = run_cli(monkeypatch, capsys, "--url", URL)

    payload = json.loads(out)
    assert rc == 1
    assert payload["status"] == "duplicate"
    assert payload["id"] == "123"
    assert fake_hh.instances == []
    assert (tmp_path / filename).read_text(encoding="utf-8") == content


@pytest.mark.parametrize("status", ["sent", "already"])
def test_duplicate_in_seen_jobs_blocks_before_browser(
        monkeypatch, capsys, tmp_path, fake_hh, status):
    monkeypatch.chdir(tmp_path)
    seen = {"123": {"status": status, "title": "T", "ts": 1}}
    write_json(tmp_path / "seen_jobs.json", seen)

    rc, out, _ = run_cli(monkeypatch, capsys, "--url", URL)

    assert rc == 1
    assert json.loads(out)["status"] == "duplicate"
    assert fake_hh.instances == []
    assert json.loads((tmp_path / "seen_jobs.json").read_text()) == seen


@pytest.mark.parametrize("status", ["seen", "open", "rejected"])
def test_non_blocking_seen_jobs_status_does_not_block_fetch(
        monkeypatch, capsys, tmp_path, fake_hh, status):
    monkeypatch.chdir(tmp_path)
    write_json(tmp_path / "seen_jobs.json",
               {"123": {"status": status, "title": "T", "ts": 1}})

    rc, out, _ = run_cli(monkeypatch, capsys, "--url", URL)

    assert rc == 0
    assert json.loads(out)["status"] == "draft_ready"
    assert len(fake_hh.instances) == 1


@pytest.mark.parametrize(
    ("filename", "content", "expected"),
    [
        ("applied_log.json", "{broken", "error:applied_log_unreadable"),
        ("applied_log.json", "[]", "error:applied_log_unreadable"),
        ("seen_jobs.json", "{broken", "error:seen_jobs_unreadable"),
        ("seen_jobs.json", "[]", "error:seen_jobs_unreadable"),
        ("seen_jobs.json", '{"123": "sent"}', "error:seen_jobs_unreadable"),
        ("seen_jobs.json", '{"123": {"status": 1}}', "error:seen_jobs_unreadable"),
        ("seen_jobs.json", '{"123": {"title": "no status"}}', "error:seen_jobs_unreadable"),
    ],
)
def test_malformed_journals_fail_closed(
        monkeypatch, capsys, tmp_path, fake_hh, filename, content, expected):
    monkeypatch.chdir(tmp_path)
    (tmp_path / filename).write_text(content, encoding="utf-8")

    rc, out, _ = run_cli(monkeypatch, capsys, "--url", URL)

    payload = json.loads(out)
    assert rc == 1
    assert payload["status"] == expected
    assert payload["id"] == "123"
    assert payload["message"]
    assert fake_hh.instances == []


def test_show_draft_returns_exact_text_and_token_without_browser(
        monkeypatch, capsys, tmp_path, fake_hh):
    monkeypatch.chdir(tmp_path)
    draft = tmp_path / "draft.json"
    write_draft(draft, url=URL, text=TEXT)

    rc, out, err = run_cli(
        monkeypatch, capsys, "--url", ZARPLATA_URL, "--draft", str(draft))

    payload = json.loads(out)
    assert rc == 0
    assert err == ""
    assert out.count("\n") == 1
    assert payload["status"] == "draft_shown"
    assert payload["id"] == "123"
    assert payload["draft_text"] == TEXT
    assert payload["draft_token"] == token_for(URL, TEXT)
    assert fake_hh.instances == []
    assert not (tmp_path / "applied_log.json").exists()
    assert not (tmp_path / "seen_jobs.json").exists()


@pytest.mark.parametrize(
    "draft_value",
    [
        None,
        "{broken",
        {"letters": []},
        {"letters": [{"url": URL, "title": "T", "text": TEXT},
                     {"url": URL, "title": "T2", "text": TEXT}]},
        {"letters": [{"url": "https://hh.ru/vacancy/999", "title": "T", "text": TEXT}]},
        {"letters": [{"url": URL, "title": "T", "text": ""}]},
        {"letters": [{"url": URL, "title": "T", "text": "   "}]},
        {"letters": [{"url": URL, "title": "T", "text": 123}]},
        {"letters": [{"url": URL, "title": 123, "text": TEXT}]},
        {"letters": [{"url": URL, "title": "T"}]},
    ],
)
def test_invalid_draft_is_named_and_never_opens_browser(
        monkeypatch, capsys, tmp_path, fake_hh, draft_value):
    monkeypatch.chdir(tmp_path)
    draft = tmp_path / "draft.json"
    if draft_value is None:
        pass
    elif isinstance(draft_value, str):
        draft.write_text(draft_value, encoding="utf-8")
    else:
        write_json(draft, draft_value)

    rc, out, _ = run_cli(
        monkeypatch, capsys, "--url", URL, "--draft", str(draft))

    payload = json.loads(out)
    assert rc == 1
    assert payload["status"] == "error:invalid_draft"
    assert payload["id"] == "123"
    assert payload["message"]
    assert fake_hh.instances == []


def test_send_requires_explicit_confirmation_without_browser(
        monkeypatch, capsys, tmp_path, fake_hh):
    monkeypatch.chdir(tmp_path)
    draft = tmp_path / "draft.json"
    write_draft(draft)

    rc, out, _ = run_cli(monkeypatch, capsys, "--url", URL, "--send")
    assert rc == 1
    assert json.loads(out)["status"] == "error:confirmation_required"

    rc, out, _ = run_cli(
        monkeypatch, capsys, "--url", URL, "--draft", str(draft), "--send")
    assert rc == 1
    assert json.loads(out)["status"] == "error:confirmation_required"
    assert fake_hh.instances == []


def test_send_rejects_wrong_token_or_edited_draft(monkeypatch, capsys, tmp_path, fake_hh):
    monkeypatch.chdir(tmp_path)
    draft = tmp_path / "draft.json"
    write_draft(draft, text="Исходный текст.")

    rc, out, _ = run_cli(
        monkeypatch, capsys, "--url", URL, "--draft", str(draft),
        "--send", "--confirm", "000000000000")
    assert rc == 1
    assert json.loads(out)["status"] == "error:confirmation_mismatch"

    old_token = token_for(URL, "Исходный текст.")
    write_draft(draft, text="Изменённый текст.")
    rc, out, _ = run_cli(
        monkeypatch, capsys, "--url", URL, "--draft", str(draft),
        "--send", "--confirm", old_token)
    assert rc == 1
    assert json.loads(out)["status"] == "error:confirmation_mismatch"
    assert fake_hh.instances == []


def test_send_rechecks_duplicate_after_draft_validation(
        monkeypatch, capsys, tmp_path, fake_hh):
    monkeypatch.chdir(tmp_path)
    draft = tmp_path / "draft.json"
    write_draft(draft)
    write_json(tmp_path / "applied_log.json", {"999": "sent"})

    # Valid confirmation and clean draft, but the journal blocks right before browser start.
    token = token_for(URL, TEXT)
    rc, out, _ = run_cli(
        monkeypatch, capsys, "--url", URL, "--draft", str(draft),
        "--send", "--confirm", token)
    assert rc == 0
    assert json.loads(out)["status"] == "sent"

    write_json(tmp_path / "applied_log.json", {"999": "sent"})
    FakeHH.instances = []

    def add_duplicate_while_reading(path, *args, **kwargs):
        if str(path).endswith("draft.json"):
            write_json(tmp_path / "seen_jobs.json", {"123": {"status": "sent"}})
        return original(path, *args, **kwargs)

    original = auto_apply.pathlib.Path.read_text
    monkeypatch.setattr(auto_apply.pathlib.Path, "read_text", add_duplicate_while_reading)
    rc, out, _ = run_cli(
        monkeypatch, capsys, "--url", URL, "--draft", str(draft),
        "--send", "--confirm", token)
    payload = json.loads(out)
    assert rc == 1
    assert payload["status"] == "duplicate"
    assert FakeHH.instances == []


def test_send_records_sent_only_after_confirmed_apply_and_preserves_journals(
        monkeypatch, capsys, tmp_path, fake_hh):
    monkeypatch.chdir(tmp_path)
    draft = tmp_path / "draft.json"
    write_draft(draft, title="Delivery Manager")
    write_json(tmp_path / "applied_log.json", {"999": "sent"})
    write_json(tmp_path / "seen_jobs.json",
               {"999": {"status": "sent", "title": "Old", "ts": 1}})
    token = token_for(URL, TEXT)

    rc, out, _ = run_cli(
        monkeypatch, capsys, "--url", ZARPLATA_URL, "--draft", str(draft),
        "--send", "--confirm", token)

    payload = json.loads(out)
    assert rc == 0
    assert payload["status"] == "sent"
    assert payload["id"] == "123"
    assert payload["message"]
    client = fake_hh.instances[0]
    assert client.apply_calls == [(URL, TEXT)]
    assert json.loads((tmp_path / "applied_log.json").read_text()) == {
        "999": "sent", "123": "sent"}
    seen = json.loads((tmp_path / "seen_jobs.json").read_text())
    assert seen["999"] == {"status": "sent", "title": "Old", "ts": 1}
    assert seen["123"]["status"] == "sent"
    assert seen["123"]["title"] == "Delivery Manager"
    assert isinstance(seen["123"]["ts"], int)


@pytest.mark.parametrize(
    "result",
    [
        (False, "unknown:Отклик не отправлен"),
        (False, "unknown:Отклик отправлен"),
        (False, "unknown:Ваш отклик не был отправлен|sent failed"),
        (False, "already_responded"),
        (False, "no_button"),
        (False, "no_submit"),
    ],
)
def test_non_sent_send_outcomes_write_truthful_non_sent_journals(
        monkeypatch, capsys, tmp_path, fake_hh, result):
    monkeypatch.chdir(tmp_path)
    FakeHH.apply_result = result
    draft = tmp_path / "draft.json"
    write_draft(draft)
    token = token_for(URL, TEXT)

    rc, out, _ = run_cli(
        monkeypatch, capsys, "--url", URL, "--draft", str(draft),
        "--send", "--confirm", token)

    payload = json.loads(out)
    assert rc == 1
    assert payload["status"] == result[1]
    assert payload["status"] != "sent"
    assert payload["message"]
    applied = json.loads((tmp_path / "applied_log.json").read_text())
    seen = json.loads((tmp_path / "seen_jobs.json").read_text())
    assert applied["123"] == result[1]
    assert applied["123"] != "sent"
    assert seen["123"]["status"] == "open"
    assert len(fake_hh.instances[0].apply_calls) == 1


def test_send_maps_questionnaire_and_captcha_to_operator_blocked_statuses(
        monkeypatch, capsys, tmp_path, fake_hh):
    monkeypatch.chdir(tmp_path)
    draft = tmp_path / "draft.json"
    write_draft(draft)
    token = token_for(URL, TEXT)

    FakeHH.apply_result = (False, "no_letter_field")
    rc, out, _ = run_cli(
        monkeypatch, capsys, "--url", URL, "--draft", str(draft),
        "--send", "--confirm", token)
    payload = json.loads(out)
    assert rc == 1
    assert payload["status"] == "blocked:employer_questionnaire"
    assert "требует действий оператора" in payload["message"]
    assert json.loads((tmp_path / "applied_log.json").read_text())["123"] == (
        "blocked:employer_questionnaire")
    assert len(fake_hh.instances[-1].apply_calls) == 1

    write_json(tmp_path / "applied_log.json", {})
    write_json(tmp_path / "seen_jobs.json", {})
    FakeHH.apply_error = HHCaptchaError("captcha")
    rc, out, _ = run_cli(
        monkeypatch, capsys, "--url", URL, "--draft", str(draft),
        "--send", "--confirm", token)
    payload = json.loads(out)
    assert rc == 1
    assert payload["status"] == "blocked:captcha"
    assert "требует действий оператора" in payload["message"]
    assert json.loads((tmp_path / "applied_log.json").read_text())["123"] == "blocked:captcha"
    seen = json.loads((tmp_path / "seen_jobs.json").read_text())
    assert seen["123"]["status"] == "open"
    assert len(fake_hh.instances[-1].apply_calls) == 1


def test_send_maps_apply_exception_to_named_non_sent_status(
        monkeypatch, capsys, tmp_path, fake_hh):
    monkeypatch.chdir(tmp_path)
    FakeHH.apply_error = TimeoutError("timed out")
    draft = tmp_path / "draft.json"
    write_draft(draft)
    token = token_for(URL, TEXT)

    rc, out, _ = run_cli(
        monkeypatch, capsys, "--url", URL, "--draft", str(draft),
        "--send", "--confirm", token)

    payload = json.loads(out)
    assert rc == 1
    assert payload["status"] == "error:TimeoutError"
    assert json.loads((tmp_path / "applied_log.json").read_text())["123"] == "error:TimeoutError"
    assert json.loads((tmp_path / "seen_jobs.json").read_text())["123"]["status"] == "open"
    assert len(fake_hh.instances[0].apply_calls) == 1


def test_send_writes_applied_log_before_seen_jobs(
        monkeypatch, capsys, tmp_path, fake_hh):
    monkeypatch.chdir(tmp_path)
    draft = tmp_path / "draft.json"
    write_draft(draft)
    token = token_for(URL, TEXT)
    order = []
    original = auto_apply.pathlib.Path.write_text

    def recording_write(path, data, *args, **kwargs):
        if str(path).endswith(".json") and path.name in (
                "applied_log.json", "seen_jobs.json"):
            order.append((path.name, json.loads(data)))
        return original(path, data, *args, **kwargs)

    monkeypatch.setattr(auto_apply.pathlib.Path, "write_text", recording_write)
    rc, out, _ = run_cli(
        monkeypatch, capsys, "--url", URL, "--draft", str(draft),
        "--send", "--confirm", token)

    assert rc == 0
    assert [name for name, _ in order] == ["applied_log.json", "seen_jobs.json"]
    assert order[1][1]["123"]["status"] == "sent"


def test_journal_write_failure_is_named_and_does_not_retry(
        monkeypatch, capsys, tmp_path, fake_hh):
    monkeypatch.chdir(tmp_path)
    draft = tmp_path / "draft.json"
    write_draft(draft)
    token = token_for(URL, TEXT)
    original = auto_apply.pathlib.Path.write_text

    def fail_applied(path, data, *args, **kwargs):
        if path.name == "applied_log.json":
            raise OSError("disk full")
        return original(path, data, *args, **kwargs)

    monkeypatch.setattr(auto_apply.pathlib.Path, "write_text", fail_applied)
    rc, out, _ = run_cli(
        monkeypatch, capsys, "--url", URL, "--draft", str(draft),
        "--send", "--confirm", token)

    payload = json.loads(out)
    assert rc == 1
    assert payload["status"] == "error:OSError"
    assert payload["message"]
    assert len(fake_hh.instances[0].apply_calls) == 1
    assert not (tmp_path / "applied_log.json").exists()
