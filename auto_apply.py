"""CLI for the vacancy pipeline.

Subcommands
  fetch   -> collect + details for unresponded vacancies  => candidates.json
  apply   -> submit letters from a letters JSON           => applied_log.json
  one     -> one vacancy link: vacancy JSON, draft token, confirmed send

Slack reporting lives in post_report.py / reporting.py.
"""
import argparse
import json

# Re-exported for tests that patch pathlib.Path read/write seams via this module.
import pathlib  # noqa: F401
import sys
import datetime
import json
import pathlib

import batch
import career_habr_client
import one_off
import vacancies
import zarplata_client
from hh_client import HHClient

QUERIES = batch.QUERIES
CACHE_TTL_DAYS = batch.CACHE_TTL_DAYS
VACANCY_HOSTS = vacancies.VACANCY_HOSTS
APPLIED_LOG = one_off.journals.APPLIED_LOG
SEEN_JOBS = one_off.journals.SEEN_JOBS
OPERATOR_ACTION = one_off.OPERATOR_ACTION

canonical_vacancy_url = vacancies.canonical_vacancy_url
draft_token = vacancies.draft_token
vacancy_id = vacancies.vacancy_id
count_origins = batch.count_origins
prune_cache = batch.prune_cache
prefilter = batch.prefilter
score = batch.score
rejected_by_reason = batch.rejected_by_reason
build_packet = batch.build_packet
filter_triage_rejected = batch.filter_triage_rejected
fetch_area = batch.fetch_area


def cmd_fetch(args):
    return batch.cmd_fetch(args, client_cls=HHClient, zarplata=zarplata_client,
                           habr_client_cls=career_habr_client.CareerHabrClient)


def cmd_apply(args):
    return batch.cmd_apply(args, client_cls=HHClient,
                           habr_client_cls=career_habr_client.CareerHabrClient)


def _run_one(args):
    return one_off.run_one(args, client_cls=HHClient)


def cmd_one(args):
    result = _run_one(args)
    print(json.dumps(result, ensure_ascii=False))
    return one_off.exit_code(result["status"])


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
    f.add_argument("--days", type=int, default=3)
    f.add_argument("--habr", action="store_true",
                   help="also fetch the logged-in career.habr.com suitable feed")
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
    a.add_argument("--habr", action="store_true",
                   help="send career.habr.com letters through the logged-in browser")
    a.set_defaults(func=cmd_apply)

    o = sub.add_parser("one", parents=[browser])
    o.add_argument("--url", default="",
                   help="one hh.ru or zarplata.ru vacancy link")
    o.add_argument("--draft",
                   help="one-letter JSON; without --send only validates and shows it")
    o.add_argument("--send", action="store_true",
                   help="submit the shown draft; requires --draft and --confirm TOKEN")
    o.add_argument("--confirm", help="draft token returned by the show mode")
    o.set_defaults(func=cmd_one)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
