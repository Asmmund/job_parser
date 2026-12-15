"""Submit cover letters from applications.json to hh.ru vacancies."""
import argparse
import json
import pathlib
import sys

from hh_client import HHClient


def apply_one(client, url, letter):
    p = client.page
    p.goto(url, wait_until="domcontentloaded")
    p.wait_for_timeout(3000)

    body = p.inner_text("body")
    # hh.ru reports success with a Russian marker
    if "Отклик отправлен" in body or "Response sent" in body:
        return "already"

    btn = p.locator('[data-qa="vacancy-response-link-top"]').first
    if btn.count() == 0:
        return "no_button"
    if not btn.is_enabled():
        return "button_disabled"
    btn.click()
    p.wait_for_timeout(3500)

    add = p.locator('[data-qa="add-cover-letter"]')
    if add.count() > 0:
        add.first.click()
        p.wait_for_timeout(1200)

    ta = p.locator('[data-qa="vacancy-response-popup-form-letter-input"]').first
    if ta.count() == 0:
        return "no_letter_field"
    ta.fill(letter)
    p.wait_for_timeout(800)

    submit = p.locator('[data-qa="vacancy-response-submit-popup"]').first
    if submit.count() == 0:
        return "no_submit"
    submit.click()
    p.wait_for_timeout(5000)

    alerts = p.eval_on_selector_all(
        '[role="alert"], [data-qa*="toast"], [data-qa*="notification"]',
        'els => els.map(e=>e.innerText.trim()).filter(Boolean).slice(0,4)')
    if any("sent" in a.lower() or "отправлен" in a.lower() for a in alerts):
        return "sent"
    if "Отклик отправлен" in p.inner_text("body"):
        return "sent"
    return "unknown:" + "|".join(alerts)[:120]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--letters", default="applications.json")
    ap.add_argument("--log", default="applied_log.json")
    ap.add_argument("--only", nargs="*", help="vacancy ids to apply")
    ap.add_argument("--skip", nargs="*", default=[], help="vacancy ids to skip")
    args = ap.parse_args()

    data = json.loads(pathlib.Path(args.letters).read_text())
    log_path = pathlib.Path(args.log)
    log = json.loads(log_path.read_text()) if log_path.exists() else {}

    results = {}
    with HHClient(headless=True, profile_dir="./.hh_profile") as client:
        for item in data["letters"]:
            vid = item["url"].rstrip("/").split("/")[-1]
            if args.only and vid not in args.only:
                continue
            if vid in args.skip:
                results[vid] = "skipped"
                print(f"[skip] {vid} {item['title'][:50]}", file=sys.stderr)
                continue
            if log.get(vid) == "sent":
                results[vid] = "sent(previous)"
                continue
            try:
                status = apply_one(client, item["url"], item["text"])
            except Exception as e:
                status = f"error:{type(e).__name__}"
            results[vid] = status
            log[vid] = "sent" if status.startswith("sent") else status
            print(f"[{status}] {vid} {item['title'][:50]}", file=sys.stderr)

    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=2))
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
