"""Slack run report: one message with a chapter per configured vacancy source.

The numbers and the vacancy list come from the run artefacts
(candidates.json, letters_batch.json, applied_log.json, run_meta.json), so the
message describes the run it follows. The webhook comes from
SLACK_WEBHOOK_URL, falling back to the git-ignored ./.env (src/env_file.py).
"""
import argparse
import json
import os
import sys
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import requests

from env_file import load_env
from json_io import read_json_or_default
from vacancies import vacancy_id

# Chapter order follows this mapping; a new integration is one entry here.
SOURCE_NAMES = {
    "hh": "hh.ru",
    "zarplata": "zarplata.ru",
    "career_habr": "career.habr.com",
}


@dataclass
class SourceStats:
    origin: str
    label: str
    found: int = 0
    opened: int = 0
    selected: int = 0
    sent: int = 0
    failed: int = 0
    letters: list = field(default_factory=list)


def status_icon(status):
    if status.startswith("sent"):
        return "✅"
    if status.startswith("already"):
        return "↩️"
    if status.startswith(("skipped", "blocked")):
        return "⏭️"
    return "⚠️"


def source_label(origin):
    return SOURCE_NAMES.get(origin, origin)


def aggregate(found, opened, letters, log, origins=None, candidates=()):
    """Per-source counts and letter rows; a missing origin falls back to hh."""
    origins = origins or {}
    cand_list = list(candidates or ())
    letter_origin = {vacancy_id(c["url"]): (c.get("origin") or "hh")
                     for c in cand_list if c.get("url")}

    opened_by = {}
    if cand_list:
        for c in cand_list:
            origin = c.get("origin") or "hh"
            opened_by[origin] = opened_by.get(origin, 0) + 1
    elif opened:
        opened_by["hh"] = opened

    found_by = dict(origins)
    if not found_by and found:
        found_by["hh"] = found

    rows = []
    selected_by, sent_by = {}, {}
    for item in letters:
        vid = vacancy_id(item["url"])
        url = item.get("url") or ""
        origin = letter_origin.get(vid)
        if not origin:
            host = (urlsplit(url).hostname or "").lower()
            origin = "career_habr" if host == "career.habr.com" else "hh"
        raw = str(log.get(vid, "not_processed"))
        if not url:
            url = (f"https://career.habr.com/vacancies/{vid}" if origin == "career_habr"
                   else f"https://hh.ru/vacancy/{vid}")
        rows.append((origin, vid, url, item.get("title", ""), raw))
        selected_by[origin] = selected_by.get(origin, 0) + 1
        if raw.startswith("sent"):
            sent_by[origin] = sent_by.get(origin, 0) + 1

    order = list(SOURCE_NAMES)
    for origin in [*found_by, *opened_by, *(row[0] for row in rows)]:
        if origin not in order:
            order.append(origin)

    stats = []
    for origin in order:
        selected = selected_by.get(origin, 0)
        sent = sent_by.get(origin, 0)
        stats.append(SourceStats(
            origin=origin,
            label=source_label(origin),
            found=int(found_by.get(origin, 0)),
            opened=opened_by.get(origin, 0),
            selected=selected,
            sent=sent,
            failed=selected - sent,
            letters=[(vid, url, title, raw)
                     for o, vid, url, title, raw in rows if o == origin],
        ))
    return stats


def acceptance_rate(stats):
    if not stats.selected:
        return "n/a"
    return f"{100 * stats.sent / stats.selected:.0f}%"


def _icon_counts(stats):
    counts = {"✅": 0, "↩️": 0, "⏭️": 0, "⚠️": 0}
    for _, _, _, raw in stats.letters:
        counts[status_icon(raw)] += 1
    return counts


def _icon_line(stats):
    counts = _icon_counts(stats)
    line = (f"✅ — sent: {counts['✅']} · ↩️ — already: {counts['↩️']} · "
            f"⏭️ — skipped: {counts['⏭️']}")
    if counts["⚠️"]:
        line += f" · ⚠️ — manual: {counts['⚠️']}"
    return line


def _fields(stats):
    return [
        {"type": "mrkdwn", "text": f"*Found*\n{stats.found}"},
        {"type": "mrkdwn", "text": f"*Opened*\n{stats.opened}"},
        {"type": "mrkdwn", "text": f"*Selected*\n{stats.selected}"},
        {"type": "mrkdwn", "text": f"*Sent*\n{stats.sent}"},
        {"type": "mrkdwn", "text": f"*Failed/manual*\n{stats.failed}"},
        {"type": "mrkdwn", "text": f"*Acceptance rate*\n{acceptance_rate(stats)}"},
    ]


def build_blocks(found, opened, letters, log, origins=None, candidates=()):
    # Собираем статистику по генерации писем
    letter_stats = {}
    for letter in letters:
        origin = letter.get("origin", "hh")
        if origin not in letter_stats:
            letter_stats[origin] = {"attempts": 0, "successes": 0}
        letter_stats[origin]["attempts"] += 1
        # Условно считаем успешным, если письмо было отправлено
        if log.get(vacancy_id(letter["url"]), "").startswith("sent"):
            letter_stats[origin]["successes"] += 1

    stats = aggregate(found, opened, letters, log, origins=origins, candidates=candidates)
    total_found = sum(s.found for s in stats)
    total_opened = sum(s.opened for s in stats)
    total_selected = sum(s.selected for s in stats)
    total_sent = sum(s.sent for s in stats)
    total_failed = sum(s.failed for s in stats)
    sources = " + ".join(s.label for s in stats)

    blocks = [
        {"type": "header", "text": {"type": "plain_text",
                                     "text": f"Igor: {sources} applications"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": (
            f"*{total_sent} submitted* · {total_selected} selected · "
            f"{total_opened} opened · {total_found} found")}},
        {"type": "divider"},
    ]

    for s in stats:
        blocks.append({"type": "header", "text": {"type": "plain_text", "text": s.label}})
        blocks.append({"type": "section", "fields": _fields(s)})
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": _icon_line(s)})

        # Добавляем статистику по генерации писем
        letter_stat = letter_stats.get(s.origin, {"attempts": 0, "successes": 0})
        success_rate = (letter_stat["successes"] / letter_stat["attempts"] * 100) if letter_stat["attempts"] > 0 else 0
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": 
            f"📝 Письма: {letter_stat["attempts"]} попыток · {success_rate:.0f}% успешно"}})

        for _, url, title, raw in s.letters:
            via = f" · via {s.label}" if s.origin != "hh" else ""
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": (
                f"{status_icon(raw)} <{url}|{title}> — {raw}{via}")}})
        blocks.append({"type": "divider"})

    blocks.append({"type": "section", "fields": [
        {"type": "mrkdwn", "text": f"*TOTAL found*
{total_found}"},
        {"type": "mrkdwn", "text": f"*TOTAL selected*
{total_selected}"},
        {"type": "mrkdwn", "text": f"*TOTAL sent*
{total_sent}"},
        {"type": "mrkdwn", "text": f"*TOTAL failed/manual*
{total_failed}"},
    ]})
    non_sent = sorted({raw for s in stats for _, _, _, raw in s.letters
                       if not raw.startswith("sent")})
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": (
        "Non-sent outcomes: " + (", ".join(non_sent) if non_sent else "none"))}]})
    return blocks
    stats = aggregate(found, opened, letters, log, origins=origins, candidates=candidates)
    total_found = sum(s.found for s in stats)
    total_opened = sum(s.opened for s in stats)
    total_selected = sum(s.selected for s in stats)
    total_sent = sum(s.sent for s in stats)
    total_failed = sum(s.failed for s in stats)
    sources = " + ".join(s.label for s in stats)

    blocks = [
        {"type": "header", "text": {"type": "plain_text",
                                    "text": f"Igor: {sources} applications"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": (
            f"*{total_sent} submitted* · {total_selected} selected · "
            f"{total_opened} opened · {total_found} found")}},
        {"type": "divider"},
    ]

    for s in stats:
        blocks.append({"type": "header", "text": {"type": "plain_text", "text": s.label}})
        blocks.append({"type": "section", "fields": _fields(s)})
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": _icon_line(s)}})
        for _, url, title, raw in s.letters:
            via = f" · via {s.label}" if s.origin != "hh" else ""
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": (
                f"{status_icon(raw)} <{url}|{title}> — {raw}{via}")}})
        blocks.append({"type": "divider"})

    blocks.append({"type": "section", "fields": [
        {"type": "mrkdwn", "text": f"*TOTAL found*\n{total_found}"},
        {"type": "mrkdwn", "text": f"*TOTAL selected*\n{total_selected}"},
        {"type": "mrkdwn", "text": f"*TOTAL sent*\n{total_sent}"},
        {"type": "mrkdwn", "text": f"*TOTAL failed/manual*\n{total_failed}"},
    ]})
    non_sent = sorted({raw for s in stats for _, _, _, raw in s.letters
                       if not raw.startswith("sent")})
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": (
        "Non-sent outcomes: " + (", ".join(non_sent) if non_sent else "none"))}]})
    return blocks


def build_payload(found, opened, letters, log, origins=None, candidates=(), date=None):
    return {
        "username": "Igor",
        "text": f"Job parser run — {date or time.strftime('%Y-%m-%d')}",
        "blocks": build_blocks(found, opened, letters, log,
                               origins=origins, candidates=candidates),
    }


def validate_payload(payload):
    """Return Block Kit shape errors; an empty list means valid."""
    errors = []
    if not isinstance(payload, dict):
        return ["payload is not a JSON object"]
    if not payload.get("username"):
        errors.append("missing username")
    if not payload.get("text"):
        errors.append("missing text fallback")
    blocks = payload.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        return errors + ["missing blocks"]
    if len(blocks) > 50:
        errors.append("more than 50 blocks")
    for i, block in enumerate(blocks):
        kind = block.get("type")
        if kind == "header":
            text = (block.get("text") or {}).get("text") or ""
            if (block.get("text") or {}).get("type") != "plain_text":
                errors.append(f"block {i}: header needs plain_text")
            if not 1 <= len(text) <= 150:
                errors.append(f"block {i}: header text must be 1..150 chars")
        elif kind == "section":
            if "fields" in block:
                fields = block["fields"] or []
                if not 1 <= len(fields) <= 10:
                    errors.append(f"block {i}: section fields must be 1..10")
                for f in fields:
                    if f.get("type") != "mrkdwn" or not f.get("text"):
                        errors.append(f"block {i}: field needs mrkdwn text")
            elif "text" in block:
                text = (block.get("text") or {}).get("text") or ""
                if (block.get("text") or {}).get("type") != "mrkdwn" or not text:
                    errors.append(f"block {i}: section needs mrkdwn text")
                if len(text) > 3000:
                    errors.append(f"block {i}: section text exceeds 3000 chars")
            else:
                errors.append(f"block {i}: section needs text or fields")
        elif kind == "divider":
            continue
        elif kind == "context":
            elements = block.get("elements") or []
            if not elements:
                errors.append(f"block {i}: context needs elements")
            for e in elements:
                if e.get("type") != "mrkdwn" or not e.get("text"):
                    errors.append(f"block {i}: context element needs mrkdwn text")
        else:
            errors.append(f"block {i}: unsupported type {kind!r}")
    return errors


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--letters", default="letters_batch.json")
    ap.add_argument("--candidates", default="candidates.json")
    ap.add_argument("--log", default="applied_log.json")
    ap.add_argument("--meta", default="run_meta.json",
                    help="fetch-run metadata written by auto_apply.py fetch")
    ap.add_argument("--found", type=int, default=None,
                    help="vacancies found in the search window (default: run_meta.json)")
    ap.add_argument("--opened", type=int, default=None,
                    help="vacancies opened in detail (default: run_meta.json)")
    ap.add_argument("--dry-run", action="store_true", help="print the payload, post nothing")
    args = ap.parse_args(argv)

    load_env()
    hook = os.getenv("SLACK_WEBHOOK_URL")

    candidates = read_json_or_default(args.candidates, [])
    meta = read_json_or_default(args.meta, {})
    letters = read_json_or_default(args.letters, {}).get("letters", [])
    log = read_json_or_default(args.log, {})

    opened = args.opened if args.opened is not None else meta.get("opened", len(candidates))
    found = args.found if args.found is not None else meta.get("found", len(candidates))
    payload = build_payload(found, opened, letters, log,
                            origins=meta.get("origins"), candidates=candidates)
    errors = validate_payload(payload)
    if errors:
        print("[warn] invalid Block Kit payload: " + "; ".join(errors), file=sys.stderr)

    if args.dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    if not hook:
        print("SLACK_WEBHOOK_URL not set (env or .env) - report not posted", file=sys.stderr)
        return 2

    response = requests.post(hook, json=payload, timeout=20)
    print(response.status_code, response.text[:100])
    return 0 if response.status_code == 200 else 3


if __name__ == "__main__":
    sys.exit(main())
