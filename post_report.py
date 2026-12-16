"""Post the hh.ru run report to Slack as Igor.

The numbers and the vacancy list are derived from the run artefacts
(candidates.json, letters_batch.json, applied_log.json), so the message always
describes the run it follows instead of a hand-written snapshot.

The webhook comes from SLACK_WEBHOOK_URL, falling back to the git-ignored
./.env file (see src/env_file.py).
"""
import argparse
import json
import os
import pathlib
import sys

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "src"))
from env_file import load_env


def read_json(path, default):
    p = pathlib.Path(path)
    if not p.is_file():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"[warn] {p}: {exc}", file=sys.stderr)
        return default


def status_icon(status):
    if status.startswith("sent"):
        return "✅"
    if status.startswith("already"):
        return "↩️"
    if status.startswith(("skipped", "blocked")):
        return "⏭️"
    return "⚠️"


def vacancy_id(url):
    return url.rstrip("/").split("/")[-1]


SOURCE_NAMES = {"hh": "hh.ru", "zarplata": "zarplata.ru"}


def source_label(origin):
    return SOURCE_NAMES.get(origin, origin)


def build_blocks(found, opened, letters, log, origins=None, candidates=()):
    origins = origins or {}
    letter_origin = {vacancy_id(c["url"]): c.get("origin", "hh") for c in candidates}
    sent = sum(1 for item in letters if log.get(vacancy_id(item["url"]), "").startswith("sent"))
    sources = " + ".join(source_label(o) for o in origins) or "hh.ru"
    counts = (", ".join(f"{source_label(o)}: {n}" for o, n in origins.items())
              if len(origins) > 1 else "")
    summary = (
        f"*{sent} submitted* · {len(letters)} selected · {opened} opened in detail · "
        f"{found} found in the last 2 days on {sources}"
        + (f" ({counts})" if counts else "")
        + " for the Delivery / Solution Manager, PMP, "
        "CRM/BI, AI/ML profile."
    )
    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": f"Igor: {sources} applications"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": summary}},
        {"type": "divider"},
    ]
    for item in letters:
        vid = vacancy_id(item["url"])
        raw = log.get(vid, "not_processed")
        origin = letter_origin.get(vid, "hh")
        via = f" · via {source_label(origin)}" if origin != "hh" else ""
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": (
            f"{status_icon(raw)} <https://hh.ru/vacancy/{vid}|{item['title']}> — {raw}{via}")}})

    not_sent = [v for v in (log.get(vacancy_id(i["url"]), "") for i in letters)
                if not v.startswith("sent")]
    if not_sent:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": (
            "Non-sent outcomes need a manual step: " + ", ".join(sorted(set(not_sent))))}]})
    return blocks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--letters", default="letters_batch.json")
    ap.add_argument("--candidates", default="candidates.json")
    ap.add_argument("--log", default="applied_log.json")
    ap.add_argument("--meta", default="run_meta.json",
                    help="fetch-run metadata written by auto_apply.py fetch")
    ap.add_argument("--found", type=int, default=None,
                    help="vacancies found in the search window (default: candidates.json)")
    ap.add_argument("--opened", type=int, default=None,
                    help="vacancies opened in detail (default: candidates.json)")
    ap.add_argument("--dry-run", action="store_true", help="print the payload, post nothing")
    args = ap.parse_args()

    load_env()
    hook = os.getenv("SLACK_WEBHOOK_URL")

    candidates = read_json(args.candidates, [])
    meta = read_json(args.meta, {})
    letters = read_json(args.letters, {}).get("letters", [])
    log = read_json(args.log, {})

    opened = args.opened if args.opened is not None else meta.get("opened", len(candidates))
    found = args.found if args.found is not None else meta.get("found", len(candidates))
    blocks = build_blocks(found, opened, letters, log,
                          origins=meta.get("origins"), candidates=candidates)
    payload = {"username": "Igor", "blocks": blocks}

    if args.dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    if not hook:
        print("SLACK_WEBHOOK_URL not set (env or .env) - report not posted", file=sys.stderr)
        return 2
    if not letters:
        print("nothing to report: letters list is empty", file=sys.stderr)
        return 2

    response = requests.post(hook, json=payload, timeout=20)
    print(response.status_code, response.text[:100])
    return 0 if response.status_code == 200 else 3


if __name__ == "__main__":
    sys.exit(main())
