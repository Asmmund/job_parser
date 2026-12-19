"""Triage cache: keying, invalidation and skipping unchanged rejected vacancies."""
import json

import triage_cache
from auto_apply import filter_triage_rejected


def test_cache_key_depends_on_id_profile_and_prompt():
    a = triage_cache.cache_key("1", "profile-a", "prompt-a")
    assert a == triage_cache.cache_key("1", "profile-a", "prompt-a")
    assert a != triage_cache.cache_key("2", "profile-a", "prompt-a")
    assert a != triage_cache.cache_key("1", "profile-b", "prompt-a")
    assert a != triage_cache.cache_key("1", "profile-a", "prompt-b")


def test_put_and_get_rejected_decision(tmp_path):
    cache = triage_cache.TriageCache(tmp_path / "cache.json", profile="p", prompt="v", now=1000)
    job = {"title": "Руководитель проекта", "description": "строительство"}

    cache.put("42", "rejected", job)

    assert cache.get("42", job) == "rejected"
    assert cache.get("42", {"title": "Руководитель проекта", "description": "другое"}) is None
    assert cache.get("42", {"title": "Delivery Manager", "description": job["description"]}) is None
    assert cache.get("43", job) is None


def test_cache_is_isolated_by_profile_and_prompt(tmp_path):
    path = tmp_path / "cache.json"
    job = {"title": "Delivery Manager", "description": "fintech"}
    triage_cache.TriageCache(path, profile="p1", prompt="v1", now=1000).put("1", "rejected", job)

    assert triage_cache.TriageCache(path, profile="p2", prompt="v1", now=1000).get("1", job) is None
    assert triage_cache.TriageCache(path, profile="p1", prompt="v2", now=1000).get("1", job) is None
    assert triage_cache.TriageCache(path, profile="p1", prompt="v1", now=1000).get("1", job) == "rejected"


def test_prune_drops_entries_past_ttl(tmp_path):
    cache = triage_cache.TriageCache(tmp_path / "cache.json", profile="p", prompt="v", now=1000)
    cache.put("old", "rejected", {"title": "A"})
    cache.entries[cache.key("old")]["ts"] = 1000 - (triage_cache.TTL_DAYS + 1) * 86400
    cache.put("fresh", "rejected", {"title": "B"})

    cache.prune()

    assert cache.get("old", {"title": "A"}) is None
    assert cache.get("fresh", {"title": "B"}) == "rejected"


def test_filter_skips_only_cached_rejected_with_same_content(tmp_path):
    cache = triage_cache.TriageCache(tmp_path / "cache.json", profile="p", prompt="v", now=1000)
    rejected = {"url": "https://hh.ru/vacancy/1", "title": "Руководитель проекта",
                "description": "строительство"}
    changed = {"url": "https://hh.ru/vacancy/1", "title": "Руководитель проекта",
               "description": "новое описание"}
    kept_job = {"url": "https://hh.ru/vacancy/2", "title": "Delivery Manager",
                "description": "fintech"}
    cache.put("1", "rejected", rejected)

    kept, skipped = filter_triage_rejected([rejected, changed, kept_job], cache)

    assert [j["url"] for j in kept] == ["https://hh.ru/vacancy/1", "https://hh.ru/vacancy/2"]
    assert skipped == 1
    assert kept[0] is changed


def test_record_rejections_reads_packet_and_persists(tmp_path):
    packet = tmp_path / "packet.json"
    cache_path = tmp_path / "cache.json"
    job = {"id": "7", "title": "Руководитель проекта", "description": "строительство"}
    packet.write_text(json.dumps([job, {"id": "8", "title": "Delivery Manager",
                                        "description": "fintech"}]), encoding="utf-8")

    recorded = triage_cache.record_rejections(["7"], str(packet), str(cache_path))

    assert recorded == 1
    cache = triage_cache.TriageCache(cache_path)
    assert cache.get("7", job) == "rejected"
    assert cache.get("8", {"title": "Delivery Manager", "description": "fintech"}) is None
