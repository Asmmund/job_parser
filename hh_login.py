"""Interactive hh.ru login: sends an SMS code and waits for the code in a file.

Usage:
  python hh_login.py --phone +79788310799 --code-file /tmp/hh_code.txt

Writes status to /tmp/hh_login_status.txt (waiting | ok | failed:<reason>).
Keeps the authenticated browser profile in ./.hh_profile for later runs.
"""
import argparse
import pathlib
import time

from hh_client import HHClient


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phone", required=True)
    ap.add_argument("--code-file", default="/tmp/hh_code.txt")
    ap.add_argument("--status-file", default="/tmp/hh_login_status.txt")
    ap.add_argument("--profile", default="./.hh_profile")
    ap.add_argument("--wait-seconds", type=int, default=600)
    args = ap.parse_args()

    code_path = pathlib.Path(args.code_file)
    status_path = pathlib.Path(args.status_file)
    if code_path.exists():
        code_path.unlink()
    status_path.write_text("starting")

    with HHClient(headless=True, profile_dir=args.profile) as c:
        p = c.page
        p.goto("https://hh.ru/account/login", wait_until="domcontentloaded")
        p.wait_for_timeout(2500)

        radios = p.locator('input[name="account-type"]')
        if radios.count() > 0:
            radios.first.check(force=True)
            p.locator('[data-qa="submit-button"]').first.click()
            p.wait_for_timeout(2500)

        nat = p.locator('[data-qa="magritte-phone-input-national-number-input"]:visible').first
        if nat.count() > 0:
            nat.fill(args.phone.lstrip("+")[1:] if args.phone.startswith("+7") else args.phone)
            p.wait_for_timeout(500)
        p.locator('[data-qa="submit-button"]').first.click()
        p.wait_for_timeout(4000)

        status_path.write_text("sms_sent")
        print("SMS_SENT -> waiting for code in", args.code_file, flush=True)

        deadline = time.time() + args.wait_seconds
        code = None
        while time.time() < deadline:
            if code_path.exists():
                candidate = code_path.read_text().strip()
                if candidate.isdigit() and len(candidate) >= 4:
                    code = candidate
                    break
            time.sleep(2)

        if not code:
            status_path.write_text("failed:no_code")
            print("FAILED no code provided", flush=True)
            return

        # Fill the 4-6 digit code into the OTP inputs
        boxes = p.locator('input[inputmode="numeric"]:visible, input[autocomplete="one-time-code"]:visible')
        if boxes.count() >= len(code):
            for i, digit in enumerate(code):
                boxes.nth(i).fill(digit)
                p.wait_for_timeout(120)
        else:
            single = p.locator('input[type="text"]:visible').first
            single.fill(code)
        p.wait_for_timeout(6000)

        if "/account/login" in p.url:
            body = p.inner_text("body")[:500].replace("\n", " | ")
            status_path.write_text("failed:" + body[:200])
            print("FAILED", body, flush=True)
        else:
            status_path.write_text("ok:" + p.url)
            print("OK", p.url, flush=True)


if __name__ == "__main__":
    main()
