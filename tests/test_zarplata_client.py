"""zarplata.ru RSS discovery, tested against a saved real feed (no network)."""
import datetime as dt
import pathlib

import pytest

import zarplata_client

FEED = (pathlib.Path(__file__).parent / "fixtures" / "zarplata_rss.xml").read_bytes()
NOW = dt.datetime(2026, 12, 16, 20, 0, tzinfo=dt.timezone(dt.timedelta(hours=3)))


class FakeResponse:
    def __init__(self, content):
        self.content = content

    def raise_for_status(self):
        pass


@pytest.fixture
def feed(monkeypatch):
    calls = []

    def fake_get(url, params=None, **kwargs):
        calls.append((url, params, kwargs))
        return FakeResponse(FEED)

    monkeypatch.setattr(zarplata_client.requests, "get", fake_get)
    return calls


def test_search_parses_real_feed(feed):
    items = zarplata_client.search("delivery manager", area=1, days=None, now=NOW)

    assert len(items) == 16
    first = items[0]
    assert first["title"] == "Delivery Manager IT"
    # zarplata shares vacancy ids with hh.ru, so the canonical URL is the hh one
    assert first["url"] == "https://hh.ru/vacancy/139932325"
    assert first["company"] == "ИМК"
    assert first["location"] == "Москва"
    assert first["salary"] == "от 350 000 ₽"
    assert first["origin"] == "zarplata"
    assert first["published_at"] == "2026-12-15T16:28:15.595+03:00"
    assert feed[0][0] == "https://zarplata.ru/search/vacancy/rss"
    assert feed[0][1] == {"text": "delivery manager", "area": 1}


def test_search_filters_by_publication_age(feed):
    items = zarplata_client.search("delivery manager", area=1, days=2, now=NOW)

    assert len(items) == 7
    assert all(i["published_at"] >= "2026-12-14T20:00" for i in items)


def test_search_skips_items_without_a_vacancy_id(monkeypatch):
    broken = FEED.replace(b"https://zarplata.ru/vacancy/139932325", b"https://zarplata.ru/other")

    def fake_get(url, params=None, **kwargs):
        return FakeResponse(broken)

    monkeypatch.setattr(zarplata_client.requests, "get", fake_get)
    items = zarplata_client.search("delivery manager", area=1, days=None, now=NOW)

    assert len(items) == 15
    assert all("/vacancy/" in i["url"] for i in items)
