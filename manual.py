"""Open a visible browser on hh.ru with the saved session, for manual steps.

Use it when a vacancy asks employer questions or when hh.ru shows a captcha:
the operator answers/types in the real window; the session stays logged in.

  python manual.py --url https://hh.ru/vacancy/140400298
  python manual.py --url https://hh.ru/vacancy/140461883 --keep-open
"""
import argparse
import sys

from hh_client import HHClient


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--profile", default="./.hh_profile")
    ap.add_argument("--minutes", type=int, default=30)
    args = ap.parse_args()

    with HHClient(headless=False, profile_dir=args.profile) as client:
        page = client.page
        client._goto(args.url)
        page.wait_for_timeout(3000)
        print(f"OPEN {page.url}", flush=True)
        print("Operator works in the Chrome window. Close it or wait for the timeout.", flush=True)

        deadline = args.minutes * 60
        waited = 0
        while waited < deadline:
            try:
                page.wait_for_timeout(5000)
                waited += 5
                if page.is_closed():
                    break
            except Exception:
                break
        print("CLOSED", flush=True)


if __name__ == "__main__":
    sys.exit(main())
