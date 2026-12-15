"""Fetch real hh.ru vacancies matching Anton Ermolenko's profile."""
import os
import sys

from hh_client import HHClient

# Russian strings below are hh.ru search terms and stay untranslated by design.
QUERIES = [
    "delivery manager",
    "руководитель проектов",
    "solution manager",
    "technical product owner",
    "руководитель разработки",
    "IT project manager",
]

RELEVANT = [
    "delivery", "deliver", "руководител", "project manager", "проект",
    "solution", "product owner", "продакт", "program manager", "программ",
    "cto", "технический директор", "engineering manager", "менеджер продукта",
]

SKILL_HINTS = ["crm", "bi", "ai", "ml", "dwh", "etl", "agile", "scrum", "fintech",
               "банк", "salesforce", "ruby", "pmp", "интеграц", "миграц"]


def is_relevant(v):
    blob = f"{v['title']} {v['requirements']}".lower()
    if not any(k in blob for k in RELEVANT):
        return False
    return True


def score(v):
    blob = f"{v['title']} {v['requirements']}".lower()
    return sum(1 for k in SKILL_HINTS if k in blob)


def collect(max_per_query=20, area=1):
    seen = {}
    with HHClient(headless=True, profile_dir=os.getenv("HH_PROFILE", "./.hh_profile")) as c:
        for q in QUERIES:
            try:
                items = c.search(q, area=area)
            except Exception as e:
                print(f"[warn] query '{q}' failed: {e}", file=sys.stderr)
                continue
            print(f"[*] '{q}': {len(items)} raw", file=sys.stderr)
            for v in items[:max_per_query]:
                if is_relevant(v) and v["url"] not in seen:
                    v["query"] = q
                    v["score"] = score(v)
                    seen[v["url"]] = v
    return sorted(seen.values(), key=lambda v: -v["score"])


if __name__ == "__main__":
    import json
    res = collect()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    print(f"TOTAL {len(res)}", file=sys.stderr)
