"""End-to-end: fetch real hh.ru vacancies, rank, write cover letters, post to Slack."""
import argparse
import json
import os
import pathlib
import sys

from hh_client import HHClient
from src.cover_letter import cover_letter, load_profile

# Russian strings below are hh.ru search terms and stay untranslated by design.
QUERIES = [
    "delivery manager",
    "руководитель проектов",
    "solution manager",
    "technical product owner",
    "руководитель разработки",
    "program manager",
]

SENIOR = ["senior", "lead", "ведущий", "руководител", "директор", "head",
          "delivery manager", "program manager", "solution manager",
          "product owner", "cto", "chief"]
JUNIOR = ["junior", "стажер", "стажёр", "координатор", "assistant", "ассистент",
          "1 год", "от 1 года", "без опыта", "intern", "trainee"]
DOMAIN = ["crm", "bi", "dwh", "etl", "salesforce", "elma", "ai", "ml", "ии",
          "fintech", "банк", "интеграц", "миграц", "agile", "scrum", "pmp",
          "data", "данн", "поставк", "api", "1с", "sap"]


def rank(v):
    blob = f"{v['title']} {v['requirements']}".lower()
    s = 0
    s += 3 * sum(1 for k in SENIOR if k in blob)
    s += 2 * sum(1 for k in DOMAIN if k in blob)
    s += 2 if v.get("salary") else 0
    s -= 4 * sum(1 for k in JUNIOR if k in blob)
    return s


def is_candidate(v):
    blob = f"{v['title']} {v['requirements']}".lower()
    if any(k in blob for k in JUNIOR):
        return False
    if not any(k in blob for k in ("delivery", "руководител", "manager", "менеджер",
                                   "owner", "director", "директор", "lead", "ведущий")):
        return False
    return True


def collect(area=1, pages=2):
    seen = {}
    with HHClient(headless=True, profile_dir=os.getenv("HH_PROFILE", "./.hh_profile")) as c:
        for q in QUERIES:
            for pg in range(pages):
                try:
                    items = c.search(q, area=area, page_no=pg)
                except Exception as e:
                    print(f"[warn] {q} p{pg}: {e}", file=sys.stderr)
                    continue
                new = 0
                for v in items:
                    if v["url"] in seen or not is_candidate(v):
                        continue
                    v["query"] = q
                    v["score"] = rank(v)
                    seen[v["url"]] = v
                    new += 1
                print(f"[*] {q} p{pg}: {len(items)} raw, {new} kept", file=sys.stderr)
                if len(items) == 0:
                    break
    return sorted(seen.values(), key=lambda v: -v["score"])


def post_slack(vacancies, profile, webhook):
    import requests

    blocks = [{
        "type": "section",
        "text": {"type": "mrkdwn",
                 "text": f"*Igor: {len(vacancies)} new matching vacancies for {profile.name}*"},
    }, {"type": "divider"}]

    for i, v in enumerate(vacancies, 1):
        line = f"*{i}. <{v['url']}|{v['title']}>*\n{v['company'] or 'company n/a'}"
        if v.get("salary"):
            line += f" · {v['salary']}"
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": line}})
        blocks.append({"type": "context", "elements": [
            {"type": "mrkdwn", "text": f"match score {v['score']} · query `{v.get('query','')}`"}
        ]})

    payload = {"username": "Igor", "blocks": blocks}
    r = requests.post(webhook, json=payload, timeout=20)
    return r.status_code, r.text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--area", type=int, default=1)
    ap.add_argument("--pages", type=int, default=2)
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--min-score", type=int, default=6)
    ap.add_argument("--letters", type=int, default=3)
    ap.add_argument("--out", default="jobs.json")
    ap.add_argument("--no-slack", action="store_true")
    args = ap.parse_args()

    profile = load_profile()
    print(f"[*] profile: {profile.headline} | skills: {len(profile.skills())}", file=sys.stderr)

    jobs = collect(area=args.area, pages=args.pages)
    selected = [j for j in jobs if j["score"] >= args.min_score][: args.limit]
    print(f"[*] collected {len(jobs)}, selected {len(selected)} (min score {args.min_score})",
          file=sys.stderr)

    for j in selected[: args.letters]:
        j["cover_letter"] = cover_letter(j, profile)

    pathlib.Path(args.out).write_text(json.dumps(selected, ensure_ascii=False, indent=2))
    print(f"[*] wrote {args.out}", file=sys.stderr)

    for i, j in enumerate(selected, 1):
        print(f"{i:2d}. [{j['score']:2d}] {j['title']} — {j['company']} — {j['url']}")

    if not args.no_slack:
        hook = os.getenv("SLACK_WEBHOOK_URL")
        if not hook:
            print("[!] SLACK_WEBHOOK_URL not set", file=sys.stderr)
            return 2
        code, body = post_slack(selected, profile, hook)
        print(f"[*] slack: {code} {body[:80]}", file=sys.stderr)
        if code != 200:
            return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
