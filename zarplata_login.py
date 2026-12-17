"""Interactive zarplata.ru login: triggers an SMS code and waits for the code in a file.

Usage:
  PYTHONPATH=src:. ./venv/bin/python zarplata_login.py --phone +7XXXXXXXXXX \
      --code-file /tmp/zp_sms_code.txt

Writes status to /tmp/zp_login_status.txt (waiting | sms_sent | ok:<url> | failed:<reason>).
The operator puts the SMS code into --code-file; the script deletes that file after reading it.
Keeps the authenticated browser profile in ./.zarplata_profile for later runs.
"""
import argparse
import pathlib
import re
import time

from hh_client import HHClient

LOGIN_URL = "https://zarplata.ru/account/login?role=applicant&backurl=%2F&hhtmFrom=main"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phone", required=True)
    ap.add_argument("--code-file", default="/tmp/zp_sms_code.txt")
    ap.add_argument("--status-file", default="/tmp/zp_login_status.txt")
    ap.add_argument("--profile", default="./.zarplata_profile")
    ap.add_argument("--resume", default="", help="resume URL to open after login")
    ap.add_argument("--wait-seconds", type=int, default=900)
    args = ap.parse_args()

    code_path = pathlib.Path(args.code_file)
    status_path = pathlib.Path(args.status_file)
    if code_path.exists():
        code_path.unlink()
    status_path.write_text("starting")

    with HHClient(headless=False, profile_dir=args.profile) as c:
        p = c.page
        p.goto(LOGIN_URL, wait_until="domcontentloaded")
        p.wait_for_timeout(3000)

        # Step 1: applicant account type is preselected; confirm it.
        submit = p.locator('[data-qa="submit-button"]').first
        if submit.count() > 0 and p.locator('input[type="tel"]:visible').count() == 0:
            submit.click()
            p.wait_for_timeout(2500)

        # Step 2: phone number (national part of a +7 number).
        digits = re.sub(r"\D", "", args.phone)
        if len(digits) == 11 and digits[0] in "78":
            digits = digits[1:]
        status_path.write_text("waiting")
        phone_box = p.locator(
            '[data-qa="magritte-phone-input-national-number-input"]:visible, '
            'input[type="tel"]:visible, input[type="text"]:visible').first
        if phone_box.count() == 0:
            body = p.inner_text("body")[:300].replace("\n", " | ")
            status_path.write_text("failed:no_phone_field")
            print("FAILED no phone field:", body, flush=True)
            return
        phone_box.fill(digits)
        p.wait_for_timeout(500)
        submit = p.locator('[data-qa="submit-button"]').first
        if submit.count() > 0:
            submit.click()
        p.wait_for_timeout(4000)

        status_path.write_text("sms_sent")
        print("SMS_SENT -> waiting for code in", args.code_file, flush=True)

        # Step 3: the operator writes the SMS code into the file.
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
        code_path.unlink(missing_ok=True)

        # Step 4: fill the code into the OTP inputs.
        boxes = p.locator(
            'input[inputmode="numeric"]:visible, input[autocomplete="one-time-code"]:visible')
        if boxes.count() >= len(code):
            for i, digit in enumerate(code):
                boxes.nth(i).fill(digit)
                p.wait_for_timeout(120)
        else:
            single = p.locator('input[type="text"]:visible').first
            single.fill(code)
        p.wait_for_timeout(6000)

        if "/account/login" in p.url:
            body = p.inner_text("body")[:400].replace("\n", " | ")
            status_path.write_text("failed:" + body[:200])
            print("FAILED", body, flush=True)
            return
        status_path.write_text("ok:" + p.url)
        print("OK", p.url, flush=True)

        if args.resume:
            p.goto(args.resume, wait_until="domcontentloaded")
            p.wait_for_timeout(3000)
            print("RESUME_URL", p.url, flush=True)
            print("RESUME_TITLE", p.title(), flush=True)
            print("RESUME_TEXT", p.inner_text("body")[:200].replace("\n", " | "), flush=True)


if __name__ == "__main__":
    main()
