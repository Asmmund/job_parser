"""career.habr.com discovery, tested against synthetic fixtures (no network).

The listing DOM selectors are unconfirmed (BLK-02 in 00-STATE.md):
parsing live career.habr.com HTML is deferred there. This module's selector
constants and search() are marked [TBD] and fail loudly until inspected live.
"""
import pytest

import career_habr_client


class FakeResponse:
    def __init__(self, content=b"", fail=False):
        self.content = content
        self.text = content.decode("utf-8")
        self.fail = fail

    def raise_for_status(self):
        if self.fail:
            raise RuntimeError("HTTP 500 from career.habr.com")


def test_search_sends_expected_request(monkeypatch):
    calls = []

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append((url, params, headers, timeout))
        return FakeResponse()

    monkeypatch.setattr(career_habr_client.requests, "get", fake_get)
    with pytest.raises(career_habr_client.CareerHabrError):
        career_habr_client.search("delivery manager", area=1)
    assert calls == [(career_habr_client.SEARCH_URL,
                      {"text": "delivery manager", "area": 1},
                      {"User-Agent": career_habr_client.UA},
                      career_habr_client.TIMEOUT)]


def test_search_propagates_http_error(monkeypatch):
    def fake_get(url, params=None, headers=None, timeout=None):
        return FakeResponse(fail=True)

    monkeypatch.setattr(career_habr_client.requests, "get", fake_get)
    with pytest.raises(RuntimeError, match="HTTP 500"):
        career_habr_client.search("delivery manager")


def test_normalize_record_maps_canonical_fields():
    raw = {"title": "Lead", "company": "Acme", "location": "MSK", "salary": "100k",
           "url": "https://career.habr.com/vacancy/1", "requirements": "SQL",
           "published_at": "2026-12-01", "extra": "dropped"}
    record = career_habr_client._normalize_record(raw)
    assert record == {
        "title": "Lead", "company": "Acme", "location": "MSK", "salary": "100k",
        "requirements": "SQL", "url": "https://career.habr.com/vacancy/1",
        "source": "career.habr.com", "origin": "career.habr.com",
        "published_at": "2026-12-01",
    }


def test_normalize_record_drops_unknown_fields():
    raw = {"title": "Lead", "url": "https://career.habr.com/vacancy/1", "bogus": 1}
    record = career_habr_client._normalize_record(raw)
    assert "bogus" not in record
    assert set(record) == {"title", "company", "location", "salary",
                           "requirements", "url", "source", "origin",
                           "published_at"}


def test_normalize_record_excludes_empty_url():
    assert career_habr_client._normalize_record({"title": "Lead", "url": ""}) is None
    assert career_habr_client._normalize_record({"title": "Lead"}) is None
