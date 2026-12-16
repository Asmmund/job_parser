import time

from auto_apply import CACHE_TTL_DAYS, count_origins, fetch_area, prune_cache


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

    assert [j["url"] for j in jobs] == ["https://hh.ru/vacancy/1", "https://hh.ru/vacancy/2"]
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
