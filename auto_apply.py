"""Batch pipeline: collect hh.ru vacancies, fetch details, apply letters, report.

Subcommands
  fetch   -> collect + details for unresponded vacancies  => candidates.json
  apply   -> submit letters from a letters JSON           => applied_log.json
  post    -> post summary to Slack
"""
import argparse
import json
import pathlib
import sys
import time

import zarplata_client
from hh_client import HHClient

QUERIES = [
    "delivery manager",
    "руководитель проектов",
    "solution manager",
    "technical product owner",
    "руководитель разработки",
    "program manager",
    "delivery lead",
    "руководитель направления",
    "IT project manager",
    "product owner fintech",
]

# Role words that must appear in the TITLE for the vacancy to be considered
# (Russian terms included on purpose: hh.ru titles are Russian)
ROLE_OK = [
    "delivery", "руководител", "manager", "менеджер", "owner", "director",
    "директор", "lead", "ведущий", "head", "program", "программ", "cto",
]

# Titles that are wrong roles for a delivery manager (Russian and English)
TITLE_REJECT = [
    "разработчик", "developer", "backend", "frontend", "devops", "sre",
    "аналитик", "analyst", "тестировщик", "qa", "data scientist", "engineer",
    "инженер", "продаж", "sales", "bdm", "business development", "маркет",
    "marketing", "smm", "influence", "дизайнер", "designer", "бухгалтер",
    "юрист", "hr", "рекрутер", "recruiter", "стажер", "стажёр", "junior",
    "интерн", "intern", "trainee", "1c", "1с", "битрикс", "golang", "java",
    "php", "ruby", "python", "mobile", "android", "ios",
]

# Domain keywords, Russian and English, matched against the vacancy text
DOMAIN_HINTS = [
    "crm", "bi", "dwh", "etl", "salesforce", "elma", "ai", "ml", "ии",
    "fintech", "банк", "интеграц", "миграц", "agile", "scrum", "pmp",
    "data", "данн", "api", "микросервис", "devops", "kubernetes", "uat",
    "go-live", "релиз", "риск", "поставк",
]


CACHE_TTL_DAYS = 30


def count_origins(jobs):
    counts = {}
    for job in jobs:
        origin = job.get("origin", "hh")
        counts[origin] = counts.get(origin, 0) + 1
    return counts


def prune_cache(cache, now=None):
    """Drop cache entries older than CACHE_TTL_DAYS; entries without ts stay."""
    cutoff = (now or time.time()) - CACHE_TTL_DAYS * 86400
    return {k: v for k, v in cache.items() if v.get("ts", cutoff + 1) >= cutoff}


def prefilter(title):
    t = title.lower()
    if any(bad in t for bad in TITLE_REJECT):
        return False
    if not any(ok in t for ok in ROLE_OK):
        return False
    return True


def score(job):
    blob = f"{job['title']} {job.get('requirements', '')}".lower()
    s = sum(1 for k in DOMAIN_HINTS if k in blob)
    if any(k in job["title"].lower() for k in ("delivery", "руководител", "solution", "owner")):
        s += 4
    if job.get("salary"):
        s += 1
    return s


def fetch_area(client, area, pages, days=2, zarplata=zarplata_client):
    seen = {}
    extra = {"search_period": days} if days else None
    for q in QUERIES:
        for pg in range(pages):
            try:
                items = client.search(q, area=area, page_no=pg, extra=extra)
            except Exception as e:
                print(f"[warn] {q} p{pg}: {e}", file=sys.stderr)
                continue
            for v in items:
                v["origin"] = "hh"
                if v["url"] in seen or not prefilter(v["title"]):
                    continue
                v["query"] = q
                v["score"] = score(v)
                seen[v["url"]] = v
            print(f"[*] {q} p{pg}: {len(items)} raw, total {len(seen)}", file=sys.stderr)
            if not items:
                break
        if zarplata is None:
            continue
        try:
            items = zarplata.search(q, area=area, days=days)
        except Exception as e:
            print(f"[warn] zarplata {q}: {e}", file=sys.stderr)
            items = []
        for v in items:
            # zarplata items carry the hh.ru URL, so one id is one key for both sources
            if v["url"] in seen or not prefilter(v["title"]):
                continue
            v["query"] = q
            v["score"] = score(v)
            seen[v["url"]] = v
        print(f"[*] {q} zarplata: {len(items)} raw, total {len(seen)}", file=sys.stderr)
    return sorted(seen.values(), key=lambda v: -v["score"])


def cmd_fetch(args):
    cache_path = pathlib.Path(args.cache)
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    cache = prune_cache(cache)

    out, skipped, cached = [], 0, 0
    with HHClient(headless=args.headless, profile_dir="./.hh_profile") as client:
        jobs = fetch_area(client, args.area, args.pages, days=args.days)
        print(f"[*] {len(jobs)} title-filtered vacancies (published in last {args.days} days)",
              file=sys.stderr)

        for i, job in enumerate(jobs[: args.max_details], 1):
            vid = job["url"].rstrip("/").split("/")[-1]
            known = cache.get(vid, {})
            if known.get("status") in ("sent", "already", "rejected", "seen") and not args.recheck:
                cached += 1
                continue
            try:
                d = client.details(job["url"])
            except Exception as e:
                print(f"[warn] details {job['url']}: {e}", file=sys.stderr)
                continue
            if d.get("already_responded"):
                skipped += 1
                cache[vid] = {"status": "already", "title": d.get("title", ""), "ts": int(time.time())}
                cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2))
                continue
            if not d.get("description"):
                continue
            d["score"] = job["score"]
            d["query"] = job.get("query", "")
            d["origin"] = job.get("origin", "hh")
            out.append(d)
            cache[d["url"].rstrip("/").split("/")[-1]] = {
                "status": "seen", "title": d.get("title", ""), "ts": int(time.time())}
            # Persist after every vacancy: a crash or a slow teardown must not
            # throw away details that already cost a page load.
            cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2))
            print(f"[{i}] open: {d.get('title', '')[:60]}", file=sys.stderr)

        pathlib.Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2))

        packet = [{
            "id": j["url"].rstrip("/").split("/")[-1],
            "title": j.get("title", ""),
            "company": j.get("company", ""),
            "salary": j.get("salary", ""),
            "score": j.get("score", 0),
            "origin": j.get("origin", "hh"),
            "description": (j.get("description") or "")[:400],
        } for j in out]
        pathlib.Path(args.packet).write_text(json.dumps(packet, ensure_ascii=False, indent=2))
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2))
        # The reporting step needs the search-window size, which is not
        # recoverable from the 40 vacancies that were opened in detail.
        pathlib.Path(args.meta).write_text(json.dumps({
            "found": len(jobs),
            "opened": len(out),
            "already_responded": skipped,
            "skipped_from_cache": cached,
            "days": args.days,
            "origins": count_origins(jobs),
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }, ensure_ascii=False, indent=2))

    print(f"[*] {len(out)} open vacancies -> {args.out}; triage packet -> {args.packet}",
          file=sys.stderr)
    print(f"[*] skipped {skipped} responded, {cached} in cache", file=sys.stderr)
    return 0


def cmd_apply(args):
    letters = json.loads(pathlib.Path(args.letters).read_text())["letters"]
    if args.only:
        letters = [x for x in letters if x["url"].rstrip("/").split("/")[-1] in args.only]
    pause = args.pause
    log_path = pathlib.Path("applied_log.json")
    log = json.loads(log_path.read_text()) if log_path.exists() else {}

    import time
    headless = bool(args.headless)
    with HHClient(headless=headless, profile_dir="./.hh_profile") as client:
        for item in letters:
            vid = item["url"].rstrip("/").split("/")[-1]
            if log.get(vid, "").startswith("sent"):
                print(f"[skip] {vid} already sent", file=sys.stderr)
                continue
            try:
                ok, msg = client.apply(item["url"], item["text"])
            except Exception as e:
                ok, msg = False, f"error:{type(e).__name__}"
            if not ok and msg == "no_letter_field":
                msg = "blocked:employer_questionnaire"
            log[vid] = "sent" if ok else msg
            # Record the outcome before moving on: the browser teardown at the
            # end of the run can stall, and this log is what prevents duplicates.
            log_path.write_text(json.dumps(log, ensure_ascii=False, indent=2))
            cache_path = pathlib.Path("seen_jobs.json")
            cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
            cache[vid] = {"status": "sent" if ok else "open", "title": item.get("title", ""), "ts": int(time.time())}
            cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2))
            print(f"[{'sent' if ok else msg}] {vid} {item.get('title', '')[:50]}", file=sys.stderr)
            time.sleep(pause)

    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=2))
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    browser = argparse.ArgumentParser(add_help=False)
    browser.add_argument("--headless", action="store_true",
                         help="run without a visible browser (a captcha then fails the run)")

    f = sub.add_parser("fetch", parents=[browser])
    f.add_argument("--area", type=int, default=1)
    f.add_argument("--pages", type=int, default=2)
    f.add_argument("--max-details", type=int, default=60)
    f.add_argument("--out", default="candidates.json")
    f.add_argument("--days", type=int, default=2)
    f.add_argument("--cache", default="seen_jobs.json")
    f.add_argument("--packet", default="triage_packet.json")
    f.add_argument("--meta", default="run_meta.json")
    f.add_argument("--recheck", action="store_true")
    f.set_defaults(func=cmd_fetch)

    a = sub.add_parser("apply", parents=[browser])
    a.add_argument("--letters", required=True)
    a.add_argument("--only", nargs="*")
    a.add_argument("--pause", type=float, default=8.0)
    a.set_defaults(func=cmd_apply)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
