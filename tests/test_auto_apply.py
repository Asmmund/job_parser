import time

from auto_apply import CACHE_TTL_DAYS, prune_cache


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
