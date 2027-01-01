"""Interactive career.habr.com login in a visible Chrome window.

Opens Habr's login flow (account.habr.com + Yandex SmartCaptcha) and waits until
the user signs in. The authenticated session is kept in ./.career_habr_profile
for `auto_apply.py fetch --habr` and `apply --habr`.

Usage:
  PYTHONPATH=src:. python career_habr_login.py
  PYTHONPATH=src:. python career_habr_login.py --password "$CAREER_HABR_PASSWORD"
"""
import argparse
import pathlib
import time
from urllib.parse import urlsplit

from career_habr_client import LOGIN_URL, PASSWORD_ENV, SUITABLE_URL, CareerHabrClient


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="./.career_habr_profile")
    ap.add_argument("--wait-seconds", type=int, default=600)
    ap.add_argument("--status-file", default="/tmp/career_habr_login_status.txt")
    ap.add_argument("--email", default=None)
    ap.add_argument("--password", default=None,
                    help=f"optional; otherwise sign in manually (or set {PASSWORD_ENV})")
    args = ap.parse_args()

    status_path = pathlib.Path(args.status_file)
    status_path.write_text("starting")

    with CareerHabrClient(headless=False, profile_dir=args.profile, email=args.email,
                          captcha_wait=args.wait_seconds) as client:
        page = client.page
        if client.is_logged_in():
            status_path.write_text("ok:already")
            print("OK already logged in", page.url, flush=True)
            return
        if args.password:
            client.login(password=args.password, email=args.email,
                         captcha_wait=args.wait_seconds)
        else:
            page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=45000)
            print("Sign in in the opened Chrome window; waiting...", flush=True)
            deadline = time.time() + args.wait_seconds
            while time.time() < deadline:
                page.wait_for_timeout(2000)
                host = (urlsplit(page.url).hostname or "").lower()
                if host == "career.habr.com":
                    if client._check_session():
                        client._logged_in = True
                        break
                    # tmid bounced back without a form: reopen the login page
                    if page.locator('input[name="email"]').count() == 0:
                        page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=45000)
            else:
                status_path.write_text("failed:timeout")
                print("FAILED timeout", flush=True)
                return
        status_path.write_text("ok:" + SUITABLE_URL)
        print("OK", SUITABLE_URL, flush=True)


if __name__ == "__main__":
    main()
