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

import matching
import triage_cache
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
    """Compatibility wrapper: the rules live in matching.evaluate()."""
    return matching.prefilter(title)


def score(job):
    """Compatibility wrapper: the breakdown lives in matching.evaluate()."""
    return matching.score(job)


def vacancy_id(url):
    return url.rstrip("/").split("/")[-1]


def rejected_by_reason(decisions):
    counts = {}
    for decision in decisions:
        for reason in decision.get("reasons", []):
            counts[reason] = counts.get(reason, 0) + 1
    return dict(sorted(counts.items()))


def build_packet(jobs, limit=None):
    """Rank opened vacancies and keep the top `limit` for the agent."""
    packet = []
    for j in matching.rank(jobs, limit):
        match = j.get("match") or matching.evaluate(j).as_dict()
        packet.append({
            "id": vacancy_id(j["url"]),
            "title": j.get("title", ""),
            "company": j.get("company", ""),
            "salary": j.get("salary", ""),
            "score": j.get("score", match["score"]),
            "breakdown": match["breakdown"],
            "origin": j.get("origin", "hh"),
            "description": (j.get("description") or "")[:400],
        })
    return packet


def filter_triage_rejected(jobs, triage):
    """Drop opened vacancies the agent already rejected for the same content."""
    kept, skipped = [], 0
    for j in jobs:
        if triage.get(vacancy_id(j["url"]), j) == "rejected":
            skipped += 1
        else:
            kept.append(j)
    return kept, skipped


def _record_decision(decisions, vacancy, match):
    """Store or replace the match decision for one vacancy URL."""
    if decisions is None:
        return
    entry = {
        "id": vacancy_id(vacancy["url"]),
        "url": vacancy["url"],
        "title": vacancy.get("title", ""),
        "origin": vacancy.get("origin", "hh"),
        **match.as_dict(),
    }
    for i, decision in enumerate(decisions):
        if decision.get("url") == vacancy["url"]:
            decisions[i] = entry
            return
    decisions.append(entry)


def _accept(vacancy, seen, decisions):
    """Record the match decision and return True when the vacancy enters the run."""
    if vacancy["url"] in seen:
        return False
    match = matching.evaluate(vacancy)
    _record_decision(decisions, vacancy, match)
    if not match.accepted:
        return False
    vacancy["score"] = match.score
    vacancy["match"] = match.as_dict()
    seen[vacancy["url"]] = vacancy
    return True


def fetch_area(client, area, pages, days=2, zarplata=zarplata_client, decisions=None):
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
                if _accept(v, seen, decisions):
                    v["query"] = q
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
            if _accept(v, seen, decisions):
                v["query"] = q
        print(f"[*] {q} zarplata: {len(items)} raw, total {len(seen)}", file=sys.stderr)
    return sorted(seen.values(), key=lambda v: -v["score"])


def cmd_fetch(args):
    cache_path = pathlib.Path(args.cache)
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    cache = prune_cache(cache)

    decisions = []
    out, skipped, cached = [], 0, 0
    with HHClient(headless=args.headless, profile_dir="./.hh_profile") as client:
        jobs = fetch_area(client, args.area, args.pages, days=args.days,
                          zarplata=zarplata_client, decisions=decisions)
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
            d["query"] = job.get("query", "")
            d["origin"] = job.get("origin", "hh")
            match = matching.evaluate(d)
            _record_decision(decisions, d, match)
            cache[d["url"].rstrip("/").split("/")[-1]] = {
                "status": "seen", "title": d.get("title", ""), "ts": int(time.time())}
            # Persist after every vacancy: a crash or a slow teardown must not
            # throw away details that already cost a page load.
            cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2))
            if not match.accepted:
                print(f"[{i}] reject: {d.get('title', '')[:60]} ({match.reason})", file=sys.stderr)
                continue
            d["score"] = match.score
            d["match"] = match.as_dict()
            out.append(d)
            print(f"[{i}] open: {d.get('title', '')[:60]}", file=sys.stderr)

        pathlib.Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2))

        triage = triage_cache.TriageCache(args.triage_cache)
        triage.prune()
        packet_jobs, cached_rejected = filter_triage_rejected(out, triage)
        packet = build_packet(packet_jobs, args.packet_limit)
        pathlib.Path(args.packet).write_text(json.dumps(packet, ensure_ascii=False, indent=2))
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2))
        # The reporting step needs the search-window size, which is not
        # recoverable from the 40 vacancies that were opened in detail.
        pathlib.Path(args.matches).write_text(
            json.dumps(decisions, ensure_ascii=False, indent=2))
        pathlib.Path(args.meta).write_text(json.dumps({
            "found": len(jobs),
            "scanned": len(decisions),
            "opened": len(out),
            "already_responded": skipped,
            "skipped_from_cache": cached,
            "days": args.days,
            "origins": count_origins(jobs),
            "rejected": rejected_by_reason(decisions),
            "skipped_by_triage_cache": cached_rejected,
            "triage_packet_size": len(packet),
            "triage_packet_chars": sum(len(p["description"]) for p in packet),
            "llm_requests": None,
            "llm_tokens": None,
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
    f.add_argument("--matches", default="match_results.json")
    f.add_argument("--packet-limit", type=int, default=25,
                   help="keep only the top N vacancies in triage_packet.json")
    f.add_argument("--triage-cache", default="triage_cache.json",
                   help="agent triage decisions to skip on the next fetch")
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
