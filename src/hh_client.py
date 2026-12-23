"""hh.ru client via Playwright browser automation (login, search, apply)."""
import os
import signal
import sys
import threading
import time

from playwright.sync_api import sync_playwright

BASE = "https://hh.ru"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


class HHError(RuntimeError):
    pass


class HHCaptchaError(HHError):
    """One-off run hit a captcha; batch HHError behavior stays unchanged."""


class _TeardownTimeout(TimeoutError):
    """Raised from a SIGALRM handler when browser teardown overruns its budget."""


class HHClient:
    def __init__(self, headless=True, profile_dir=None, timeout=12000,
                 captcha_wait=None, close_timeout=None):
        self.headless = headless
        self.timeout = timeout
        self.profile_dir = profile_dir or os.path.expanduser("~/.hh_agent_profile")
        # A visible browser lets the operator solve the captcha instead of
        # failing the whole run; headless runs keep the old fail-fast behaviour.
        if captcha_wait is None:
            captcha_wait = 0 if headless else int(os.getenv("CAPTCHA_WAIT_SECONDS", "180"))
        self.captcha_wait = captcha_wait
        self.close_timeout = (close_timeout if close_timeout is not None
                              else int(os.getenv("HH_CLOSE_TIMEOUT", "20")))
        self._pw = None
        self._ctx = None
        self.page = None

    # ---------- lifecycle ----------
    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.close()

    def start(self):
        self._pw = sync_playwright().start()
        self._ctx = self._pw.chromium.launch_persistent_context(
            user_data_dir=self.profile_dir,
            channel="chrome",
            headless=self.headless,
            locale="ru-RU",
            timezone_id="Europe/Moscow",
            viewport={"width": 1440, "height": 900},
            user_agent=UA,
            args=["--disable-blink-features=AutomationControlled"],
        )
        self.page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        self.page.set_default_timeout(self.timeout)

    def close(self):
        """Tear the browser down, never waiting on it forever.

        Playwright's context.close() can block when Chromium is busy with a
        submitted form. All results are already on disk by then, so a stuck
        teardown only costs the exit status: it must not hang the scheduled run.
        """
        self._teardown(self._ctx, lambda c: c.close(), "context")
        self._teardown(self._pw, lambda p: p.stop(), "driver")
        self._ctx = None
        self._pw = None

    def _teardown(self, target, action, label):
        """Run one teardown step under a hard deadline; hard-exit if it sticks."""
        if target is None:
            return
        armed = self.close_timeout and hasattr(signal, "SIGALRM") and threading.current_thread() is threading.main_thread()
        previous = None
        if armed:
            def _timeout(signum, frame):
                raise _TeardownTimeout(label)
            try:
                previous = signal.signal(signal.SIGALRM, _timeout)
                signal.setitimer(signal.ITIMER_REAL, self.close_timeout)
            except (ValueError, OSError):
                armed = False
        stuck = False
        try:
            action(target)
        except _TeardownTimeout:
            stuck = True
        except Exception:
            pass
        finally:
            if armed:
                try:
                    signal.setitimer(signal.ITIMER_REAL, 0)
                    signal.signal(signal.SIGALRM, previous)
                except (ValueError, OSError):
                    pass
        if stuck:
            # The driver process is still alive and would hold the exit; the run
            # result is already persisted, so leave without waiting for it.
            print(f"[warn] {label} teardown exceeded {self.close_timeout}s, exiting now",
                  file=sys.stderr, flush=True)
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(0)
    # ---------- auth ----------
    def is_logged_in(self):
        self.page.goto(f"{BASE}/applicant/resumes", wait_until="domcontentloaded")
        if "/account/login" in self.page.url:
            return False
        return "/applicant" in self.page.url or "resume" in self.page.url

    def login(self, phone, password):
        """Log in via the applicant password flow. Returns 'ok' or 'sms_required'."""
        self.page.goto(f"{BASE}/account/login", wait_until="domcontentloaded")
        self.page.wait_for_timeout(2500)
        self._guard_captcha()

        # Step 1: applicant account type selector (first visit only)
        radios = self.page.locator('input[name="account-type"]')
        if radios.count() > 0:
            radios.first.check(force=True)
            self.page.locator('[data-qa="submit-button"]').first.click()
            self.page.wait_for_timeout(3000)

        # Step 2: switch to password entry
        pw_tab = self.page.locator('[data-qa="expand-login-by-password"]')
        if pw_tab.count() > 0:
            pw_tab.first.click()
            self.page.wait_for_timeout(2000)

        # Step 3: phone field (absent when hh.ru remembers the account)
        phone_box = self.page.locator(
            'input[type="text"]:visible, input[type="tel"]:visible, '
            'input[data-qa="applicant-login-input-phone"]:visible').first
        if phone_box.count() > 0 and phone_box.is_visible():
            phone_box.fill(phone)
            self.page.wait_for_timeout(400)
            self.page.locator('[data-qa="submit-button"]').first.click()
            self.page.wait_for_timeout(3000)

        # Step 4: password field
        pwd = self.page.locator('input[type="password"]:visible').first
        if pwd.count() == 0:
            raise HHError("password field not found after phone step")
        pwd.fill(password)
        self.page.wait_for_timeout(400)
        self.page.locator('[data-qa="submit-button"]').first.click()
        self.page.wait_for_timeout(6000)

        self._guard_captcha()

        # Russian markers below are hh.ru UI text and cannot be translated.
        body = self.page.inner_text("body")[:4000].lower()
        if "/account/login" in self.page.url:
            if "код" in body and ("смс" in body or "sms" in body or "по коду" in body):
                return "sms_required"
            raise HHError("login failed - still on login page (check credentials or captcha)")
        return "ok"

    def _goto(self, url, timeout=30000):
        """Navigate without hanging on slow third-party resources."""
        try:
            self.page.goto(url, wait_until="domcontentloaded", timeout=timeout)
        except Exception:
            try:
                self.page.goto(url, wait_until="commit", timeout=timeout)
            except Exception:
                pass

    def _guard_captcha(self, error_cls=HHError):
        if not self._captcha_present():
            return
        if self.captcha_wait > 0:
            print("[captcha] solve it in the open browser window...", flush=True)
            deadline = time.time() + self.captcha_wait
            while time.time() < deadline:
                self.page.wait_for_timeout(5000)
                if not self._captcha_present():
                    print("[captcha] cleared", flush=True)
                    return
        raise error_cls("hh.ru captcha encountered - run with a visible browser and solve it manually")

    def _captcha_present(self):
        try:
            body = self.page.inner_text("body")[:3000].lower()
        except Exception:
            return False
        return "подтвердите, что вы не робот" in body or "captcha" in body

    # ---------- search ----------
    def search(self, text, area=1, page_no=0, order_by="publication_time", extra=None):
        from urllib.parse import urlencode
        params = {
            "text": text,
            "area": area,
            "order_by": order_by,
            "page": page_no,
            "search_field": "name",
        }
        if extra:
            params.update(extra)
        url = f"{BASE}/search/vacancy?{urlencode(params)}"
        self.page.goto(url, wait_until="domcontentloaded")
        self.page.wait_for_timeout(4000)
        self._guard_captcha()

        cards = self.page.locator('[data-qa="vacancy-serp__vacancy"]')
        results = []
        for i in range(cards.count()):
            card = cards.nth(i)
            try:
                title_el = card.locator('[data-qa="serp-item__title"]').first
                title = title_el.inner_text().strip()
                href = (title_el.get_attribute("href") or "").split("?")[0]
                if href.startswith("/"):
                    href = BASE + href
                company = ""
                comp = card.locator('[data-qa="vacancy-serp__vacancy-employer-text"]')
                if comp.count() > 0:
                    company = comp.first.inner_text().strip()
                salary = ""
                sal = card.locator('[data-qa="vacancy-serp__vacancy-compensation"]')
                if sal.count() > 0:
                    salary = sal.first.inner_text().strip()
                req = card.locator('[data-qa="vacancy-serp__vacancy_snippet_requirement"]')
                resp = card.locator('[data-qa="vacancy-serp__vacancy_snippet_responsibility"]')
                snippet_parts = []
                if resp.count() > 0:
                    snippet_parts.append(resp.first.inner_text().strip())
                if req.count() > 0:
                    snippet_parts.append(req.first.inner_text().strip())
                if title and href:
                    results.append({
                        "title": title,
                        "company": company,
                        "url": href,
                        "salary": salary,
                        "requirements": " ".join(snippet_parts),
                        "source": "hh.ru",
                    })
            except Exception:
                continue
        return results

    def details(self, url):
        """Open a vacancy page and return description + response state."""
        return self._details(url, HHError)

    def one_details(self, url):
        """One-off read: same fields as details(), captcha has its own signal."""
        return self._details(url, HHCaptchaError)

    def _details(self, url, captcha_error):
        self._goto(url)
        self.page.wait_for_timeout(1500)
        self._guard_captcha(captcha_error)
        out = {"url": url}

        def first_text(selector):
            loc = self.page.locator(selector)
            return loc.first.inner_text().strip() if loc.count() else ""

        out["title"] = first_text('[data-qa="vacancy-title"]')
        out["company"] = first_text('[data-qa="vacancy-company-name"]')
        out["salary"] = first_text('[data-qa="vacancy-salary"]')
        out["description"] = first_text('[data-qa="vacancy-description"]')

        keys = self.page.locator('[data-qa="skills-element"]')
        out["key_skills"] = [keys.nth(i).inner_text().strip() for i in range(min(keys.count(), 25))]

        qa = self.page.eval_on_selector_all(
            '[data-qa]', 'els => [...new Set(els.map(e=>e.getAttribute("data-qa")))]')
        out["already_responded"] = any(
            q and q.startswith("vacancy-response-link-top-again") for q in qa)
        return out

    # ---------- apply ----------
    def apply(self, vacancy_url, cover_letter):
        """Respond to a vacancy with a cover letter. Returns (ok, status)."""
        self._goto(vacancy_url)
        self.page.wait_for_timeout(2500)
        self._guard_captcha()

        try:
            qa = self.page.eval_on_selector_all(
                '[data-qa]', 'els => [...new Set(els.map(e=>e.getAttribute("data-qa")))]')
        except Exception:
            qa = []
        if any(q and q.startswith("vacancy-response-link-top-again") for q in qa):
            return False, "already_responded"

        btn = self.page.locator('[data-qa="vacancy-response-link-top"]').first
        if btn.count() == 0:
            return False, "no_button"
        btn.click()
        self.page.wait_for_timeout(3500)

        add = self.page.locator('[data-qa="add-cover-letter"]')
        if add.count() > 0:
            add.first.click()
            self.page.wait_for_timeout(1200)

        ta = self.page.locator('[data-qa="vacancy-response-popup-form-letter-input"]').first
        if ta.count() == 0:
            return False, "no_letter_field"
        ta.fill(cover_letter)
        self.page.wait_for_timeout(800)

        submit = self.page.locator('[data-qa="vacancy-response-submit-popup"]').first
        if submit.count() == 0:
            return False, "no_submit"
        submit.click()
        self.page.wait_for_timeout(4500)

        def read_alerts():
            try:
                return self.page.eval_on_selector_all(
                    '[role="alert"], [data-qa*="toast"], [data-qa*="captcha"]',
                    'els => els.map(e=>e.innerText.trim()).filter(Boolean).slice(0,4)')
            except Exception:
                return []

        alerts = read_alerts()
        blob = " ".join(alerts).lower()
        if "robot" in blob or "captcha" in blob or "invalid text" in blob:
            # Give the operator time to solve the captcha in the visible browser
            print("[captcha] solve the captcha in the browser window...", flush=True)
            deadline = time.time() + self.captcha_wait
            while time.time() < deadline:
                self.page.wait_for_timeout(5000)
                alerts = read_alerts()
                blob = " ".join(alerts).lower()
                if "robot" not in blob and "captcha" not in blob and "invalid text" not in blob:
                    print("[captcha] cleared", flush=True)
                    break
            if submit.count() > 0:
                try:
                    submit.click()
                    self.page.wait_for_timeout(4500)
                except Exception:
                    pass
            alerts = read_alerts()

        if any(("sent" in a.lower()) or ("отправлен" in a.lower()) for a in alerts):
            return True, "sent"
        qa = self.page.eval_on_selector_all(
            '[data-qa]', 'els => [...new Set(els.map(e=>e.getAttribute("data-qa")))]')
        if any(q and q.startswith("vacancy-response-link-top-again") for q in qa):
            return True, "sent"
        return False, "unknown:" + "|".join(alerts)[:100]

    def one_apply(self, vacancy_url, cover_letter):
        """One-off response: one submit click, DOM-confirmed sent, no retry."""
        self._goto(vacancy_url)
        self.page.wait_for_timeout(2500)
        self._guard_captcha(HHCaptchaError)

        def qa_values():
            return self.page.eval_on_selector_all(
                '[data-qa]', 'els => [...new Set(els.map(e=>e.getAttribute("data-qa")))]')

        def confirmed():
            return any(q and q.startswith("vacancy-response-link-top-again")
                       for q in qa_values())

        if confirmed():
            return False, "already_responded"

        btn = self.page.locator('[data-qa="vacancy-response-link-top"]').first
        if btn.count() == 0:
            return False, "no_button"
        btn.click()
        self.page.wait_for_timeout(3500)
        self._guard_captcha(HHCaptchaError)

        add = self.page.locator('[data-qa="add-cover-letter"]')
        if add.count() > 0:
            add.first.click()
            self.page.wait_for_timeout(1200)
        self._guard_captcha(HHCaptchaError)

        ta = self.page.locator('[data-qa="vacancy-response-popup-form-letter-input"]').first
        if ta.count() == 0:
            return False, "no_letter_field"
        ta.fill(cover_letter)
        self.page.wait_for_timeout(800)

        submit = self.page.locator('[data-qa="vacancy-response-submit-popup"]').first
        if submit.count() == 0:
            return False, "no_submit"
        self._guard_captcha(HHCaptchaError)
        submit.click()
        self.page.wait_for_timeout(4500)

        def read_alerts():
            try:
                return self.page.eval_on_selector_all(
                    '[role="alert"], [data-qa*="toast"], [data-qa*="captcha"]',
                    'els => els.map(e=>e.innerText.trim()).filter(Boolean).slice(0,4)')
            except Exception:
                return []

        def is_captcha(alerts):
            blob = " ".join(alerts).lower()
            return any(marker in blob for marker in (
                "robot", "captcha", "invalid text", "робот", "капч"))

        alerts = read_alerts()
        if is_captcha(alerts):
            # Same captcha wait as batch, but never click submit a second time.
            if self.captcha_wait > 0:
                print("[captcha] solve the captcha in the browser window...",
                      file=sys.stderr, flush=True)
                deadline = time.time() + self.captcha_wait
                while time.time() < deadline:
                    self.page.wait_for_timeout(5000)
                    if not is_captcha(read_alerts()):
                        print("[captcha] cleared", file=sys.stderr, flush=True)
                        break
            if confirmed():
                return True, "sent"
            alerts = read_alerts()
            if is_captcha(alerts):
                raise HHCaptchaError("captcha remains after submit; no re-click")
            return False, "unknown:" + "|".join(alerts)[:100]

        if confirmed():
            return True, "sent"
        return False, "unknown:" + "|".join(alerts)[:100]
