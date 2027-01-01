"""career.habr.com integration: login, suitable-vacancy search, details, apply.

Login goes through account.habr.com (``/users/auth/tmid`` redirects there);
the session lives in a persistent Chrome profile so a captcha is only needed
when Habr asks for one. The listing is the logged-in ``?type=suitable`` feed
and is filtered locally to the last *days* days (Habr has no period filter).
"""
import html as html_lib
import json
import logging
import os
import re
import time
from datetime import UTC, datetime, timedelta, timezone
from urllib.parse import urlencode, urljoin, urlsplit

import requests

logger = logging.getLogger(__name__)

BASE = "https://career.habr.com"
SEARCH_URL = BASE + "/vacancies"
SUITABLE_URL = SEARCH_URL + "?type=suitable"
LOGIN_URL = BASE + "/users/auth/tmid"
EMAIL = "antony.ermolenko@gmail.com"
PASSWORD_ENV = "CAREER_HABR_PASSWORD"
PROFILE_DIR = "./.career_habr_profile"
DEFAULT_DAYS = 3
TIMEOUT = 30
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

_GRADES = {"junior", "middle", "senior", "lead", "стажёр", "стажер", "младший", "ведущий"}
_CAPTCHA_MARKERS = ("подтвердите, что вы не робот", "я не робот", "капча", "captcha")
_LOGIN_ERROR_MARKERS = ("неверн", "неправильн", "не найден", "не существует",
                        "заблокирован", "too many")


class CareerHabrError(RuntimeError):
    """Raised when career.habr.com returns an unexpected response or login fails."""


class CareerHabrCaptchaError(CareerHabrError):
    """Captcha/2FA needs an operator in a visible browser window."""


# ── HTML helpers ─────────────────────────────────────────────────────────

def _html_to_text(fragment):
    """Strip tags, decode entities and keep block boundaries as newlines."""
    text = re.sub(r"<br\s*/?>|</p>|</li>|</h[1-6]>|</div>", "\n", fragment, flags=re.I)
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", text))
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _one_line(fragment):
    return " ".join(_html_to_text(fragment).split())


def _extract_div(html_text, marker):
    """Return the inner HTML of the first <div> whose class has token *marker*."""
    class_token = re.compile(
        r'<div[^>]*class="(?:[^"]*\s)?' + re.escape(marker) + r'(?:\s[^"]*)?"[^>]*>')
    start_tag = class_token.search(html_text)
    if not start_tag:
        return ""
    start = start_tag.end()
    depth = 1
    for tag in re.finditer(r"<div\b|</div>", html_text[start:], flags=re.I):
        if tag.group(0).lower().startswith("</"):
            depth -= 1
            if depth == 0:
                return html_text[start:start + tag.start()]
        else:
            depth += 1
    return html_text[start:]


def _strip_html(text):
    """Backward-compatible helper: remove tags and collapse whitespace."""
    return _one_line(text)


def _vacancy_id(url):
    return url.rstrip("/").split("/")[-1]


def _parse_dt(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone(timedelta(hours=3)))
    return parsed


def _within_days(published_at, days, now):
    """True when published_at is missing or no older than *days* days."""
    if not days or not published_at:
        return True
    published = _parse_dt(published_at)
    if published is None:
        return True
    return published >= now - timedelta(days=days)


def normalize(raw):
    """Map a raw vacancy dict to the canonical 11-field schema."""
    if not raw.get("url"):
        return None
    return {
        "id": raw.get("id") or _vacancy_id(raw["url"]),
        "source": "career_habr",
        "title": raw.get("title") or "",
        "company": raw.get("company") or "",
        "url": raw["url"],
        "description": raw.get("description") or "",
        "salary": raw.get("salary") or "",
        "location": raw.get("location") or "",
        "work_format": raw.get("work_format") or "",
        "published_at": raw.get("published_at") or "",
        "raw": raw,
    }


_normalize_record = normalize


def _parse_listing(html_text, days=None, now=None):
    """Extract normalized vacancy cards from a career.habr.com listing page."""
    now = now or datetime.now(UTC)
    starts = [m.start() for m in re.finditer(r'<div[^>]*class="(?:[^"]*\s)?vacancy-card(?:\s[^"]*)?"',
                                             html_text)]
    records = []
    seen = set()
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(html_text)
        card = html_text[start:end]
        title_match = re.search(
            r'class="[^"]*vacancy-card__title-link[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
            card, re.S)
        if not title_match:
            title_match = re.search(
                r'href="([^"]*vacancies/\d+[^"]*)"[^>]*class="[^"]*vacancy-card__title-link[^"]*"'
                r'[^>]*>(.*?)</a>', card, re.S)
        if not title_match:
            continue
        href, title = title_match.group(1), _one_line(title_match.group(2))
        url = urljoin(BASE, href)

        date_match = re.search(
            r'class="[^"]*vacancy-card__date[^"]*".*?<time[^>]*datetime="([^"]+)"', card, re.S)
        published_at = date_match.group(1) if date_match else ""
        if not _within_days(published_at, days, now):
            continue

        if url in seen:
            continue
        seen.add(url)

        company = ""
        company_match = re.search(
            r'class="[^"]*vacancy-card__company[^"]*"[^>]*>(.*?)</div>', card, re.S)
        if company_match:
            link = re.search(r"<a[^>]*>(.*?)</a>", company_match.group(1), re.S)
            company = _one_line(link.group(1) if link else company_match.group(1))

        salary = _one_line(_extract_div(card, "vacancy-card__salary"))

        meta_block = _extract_div(card, "vacancy-card__meta")
        chips = [html_lib.unescape(c).strip() for c in
                 re.findall(r'chip-with-icon__text">(.*?)<', meta_block)]
        location = ""
        work_format = ""
        for chip in chips:
            low = chip.lower()
            if "удал" in low:
                work_format = chip
            elif low in _GRADES:
                continue
            elif not location:
                location = chip

        skills_block = _extract_div(card, "vacancy-card__skills")
        skills = [html_lib.unescape(s).strip() for s in
                  re.findall(r'class="[^"]*basic-chip__text[^"]*">(.*?)<', skills_block)]

        raw = {
            "title": title,
            "company": company,
            "location": location,
            "salary": salary,
            "work_format": work_format,
            "skills": skills,
            "url": url,
            "source": "career_habr",
            "origin": "career_habr",
            "published_at": published_at,
        }
        normalized = normalize(raw)
        if normalized:
            records.append(normalized)
    return records


def _job_posting_ld(html_text):
    for match in re.finditer(
            r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', html_text, re.S):
        try:
            data = json.loads(match.group(1))
        except (ValueError, TypeError):
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                return item
    return {}


def _parse_detail(html_text, url):
    """Parse one vacancy page into the normalized schema."""
    ld = _job_posting_ld(html_text)
    title = ld.get("title") or ""
    if not title:
        heading = re.search(r"<h1[^>]*>(.*?)</h1>", html_text, re.S)
        title = _one_line(heading.group(1)) if heading else ""

    organization = ld.get("hiringOrganization") or {}
    company = organization.get("name", "") if isinstance(organization, dict) else ""
    if not company:
        company = _one_line(_extract_div(html_text, "vacancy-company__title"))

    description = _html_to_text(ld.get("description") or "")
    if not description:
        description = _html_to_text(_extract_div(html_text, "vacancy-description__text"))

    locations = []
    for place in ld.get("jobLocation") or []:
        if isinstance(place, dict):
            address = place.get("address")
            if isinstance(address, dict):
                address = address.get("addressLocality") or address.get("name")
            if address:
                locations.append(str(address))
    location = ", ".join(locations)
    work_format = "Можно удалённо" if ld.get("jobLocationType") == "TELECOMMUTE" else ""

    date_match = re.search(
        r'class="[^"]*vacancy-header__date[^"]*".*?<time[^>]*datetime="([^"]+)"',
        html_text, re.S)
    published_at = date_match.group(1) if date_match else (ld.get("datePosted") or "")

    salary_block = _html_to_text(_extract_div(html_text, "vacancy-header__salary"))
    salary = salary_block.splitlines()[0].strip() if salary_block else ""

    raw = {
        "title": title,
        "company": company,
        "location": location,
        "salary": salary,
        "work_format": work_format,
        "url": url,
        "description": description,
        "published_at": published_at,
    }
    record = normalize(raw)
    if record:
        record["already_responded"] = False
    return record


# ── Pure-requests public search (health check / load test) ───────────────

def search(query=None, area=1, days=DEFAULT_DAYS, timeout=None, page=1):
    """Search public career.habr.com vacancies within the last *days* days."""
    params = {"type": "all", "page": page}
    if query:
        params["q"] = query
    resp = requests.get(SEARCH_URL, params=params, headers={"User-Agent": UA},
                        timeout=timeout or TIMEOUT)
    resp.raise_for_status()
    return _parse_listing(resp.text, days=days)


# ── Browser client ───────────────────────────────────────────────────────

def _captcha_visible(page):
    try:
        if page.locator(
                'iframe[src*="captcha"]:visible, input[name="smart-token"]').count():
            return True
    except Exception:
        pass
    try:
        body = page.inner_text("body")[:5000].lower()
    except Exception:
        return False
    if any(marker in body for marker in _CAPTCHA_MARKERS):
        return True
    try:
        for frame in page.frames:
            if "captcha" not in (frame.url or "").lower():
                continue
            text = frame.locator("body").inner_text()[:500].lower()
            if any(word in text for word in ("робот", "captcha", "нажмите")):
                return True
    except Exception:
        pass
    return False


def _login_error(page):
    try:
        body = page.inner_text("body").lower()
    except Exception:
        return False
    return any(marker in body for marker in _LOGIN_ERROR_MARKERS)


def _is_logged_in(page):
    """Guest `/vacancies?type=suitable` redirects to `type=all` and shows auth links."""
    try:
        if "type=suitable" not in page.url:
            return False
        if page.locator('a[href*="/logout"]').count():
            return True
        return page.locator('a[href*="/users/auth/"]').count() == 0
    except Exception:
        return False


class CareerHabrClient:
    """Playwright-based client for career.habr.com with login, search and apply."""

    def __init__(self, headless=True, profile_dir=None, timeout=15000,
                 captcha_wait=None, email=None, playwright=None):
        self.headless = headless
        self.timeout = timeout
        self.profile_dir = profile_dir or os.environ.get("CAREER_HABR_PROFILE_DIR", PROFILE_DIR)
        if captcha_wait is None:
            captcha_wait = 0 if headless else int(os.getenv("CAPTCHA_WAIT_SECONDS", "180"))
        self.captcha_wait = captcha_wait
        self.email = email or os.environ.get("CAREER_HABR_EMAIL", EMAIL)
        # Sync Playwright permits only one active driver per thread; reuse the
        # hh client's driver when both run in the same batch process.
        self._shared_pw = playwright
        self._pw = None
        self._ctx = None
        self.page = None
        self._logged_in = False

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.close()

    def start(self):
        from playwright.sync_api import sync_playwright

        self._pw = self._shared_pw or sync_playwright().start()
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
        targets = [(self._ctx, "close")]
        if self._pw is not None and self._pw is not self._shared_pw:
            targets.append((self._pw, "stop"))
        for target, action in targets:
            try:
                getattr(target, action)()
            except Exception:
                pass
        self._ctx = None
        self._pw = None

    def _goto(self, url, timeout=45000):
        try:
            self.page.goto(url, wait_until="domcontentloaded", timeout=timeout)
        except Exception:
            try:
                self.page.goto(url, wait_until="commit", timeout=timeout)
            except Exception:
                pass

    # ── auth ──────────────────────────────────────────────────────────

    def _check_session(self):
        self._goto(SUITABLE_URL)
        self.page.wait_for_timeout(2500)
        return _is_logged_in(self.page)

    def is_logged_in(self):
        if self._logged_in:
            return True
        self._logged_in = self._check_session()
        return self._logged_in

    def _wait_after_login(self, captcha_wait):
        page = self.page
        deadline = time.time() + 25
        while time.time() < deadline:
            page.wait_for_timeout(1000)
            host = (urlsplit(page.url).hostname or "").lower()
            if host.endswith("career.habr.com"):
                return
            if _login_error(page):
                raise CareerHabrError(f"career.habr.com login rejected ({self.email})")
            if _captcha_visible(page):
                break
        host = (urlsplit(page.url).hostname or "").lower()
        if host.endswith("career.habr.com"):
            return
        wait = self.captcha_wait if captcha_wait is None else captcha_wait
        if self.headless or wait <= 0:
            raise CareerHabrCaptchaError(
                "career.habr.com login needs operator action (captcha/2FA); "
                "run with a visible browser")
        print("[career.habr] Solve the captcha / finish login in the browser window; waiting...",
              flush=True)
        end = time.time() + wait
        while time.time() < end:
            page.wait_for_timeout(2000)
            if (urlsplit(page.url).hostname or "").lower().endswith("career.habr.com"):
                return
            if _login_error(page):
                raise CareerHabrError(f"career.habr.com login rejected ({self.email})")
        raise CareerHabrCaptchaError("captcha/login was not completed in time")

    def login(self, password=None, email=None, captcha_wait=None):
        """Log in through account.habr.com with the configured email/password."""
        pwd = password or os.environ.get(PASSWORD_ENV)
        if not pwd:
            raise CareerHabrError(
                f"{PASSWORD_ENV} is not set; export it or add it to job_parser/.env")
        eml = email or self.email
        page = self.page
        page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=45000)
        deadline = time.time() + 25
        while time.time() < deadline:
            if page.locator('input[name="email"]').count():
                break
            host = (urlsplit(page.url).hostname or "").lower()
            if (host == "career.habr.com"
                    and page.locator('a[href*="/users/auth/"]').count() == 0):
                # tmid bounced straight back without a form: the account
                # session may already be valid.
                if self._check_session():
                    self._logged_in = True
                    return True
                page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(500)
        page.wait_for_selector('input[name="email"]', timeout=5000)
        try:
            notice = page.locator("button:has-text('Понятно'):visible")
            if notice.count():
                notice.first.click()
                page.wait_for_timeout(300)
        except Exception:
            pass
        page.fill('input[name="email"]', eml)
        page.fill('input[name="password"]', pwd)
        submit = page.locator('button:has-text("Войти"):visible').first
        if submit.count() == 0:
            raise CareerHabrError("login button not found on account.habr.com")
        submit.click()
        self._wait_after_login(captcha_wait)
        if not self._check_session():
            raise CareerHabrError("login did not establish a career.habr.com session")
        self._logged_in = True
        return True

    def ensure_login(self, password=None, email=None):
        if self._logged_in:
            return True
        if self._check_session():
            self._logged_in = True
            return True
        return self.login(password=password, email=email)

    # ── search ────────────────────────────────────────────────────────

    def search(self, days=DEFAULT_DAYS, query=None, pages=1):
        """Return suitable (or query-matched) vacancies published in the last *days*."""
        self.ensure_login()
        results, seen = [], set()
        for page_no in range(1, max(1, pages) + 1):
            params = {"page": page_no}
            if query:
                params.update({"q": query, "type": "all"})
            else:
                params["type"] = "suitable"
            self._goto(f"{SEARCH_URL}?{urlencode(params)}")
            self.page.wait_for_timeout(2500)
            if _captcha_visible(self.page):
                raise CareerHabrCaptchaError(
                    "captcha on career.habr.com listing; solve it in a visible browser")
            if not query and "type=suitable" not in self.page.url:
                self._logged_in = False
                self.ensure_login()
                self._goto(f"{SEARCH_URL}?{urlencode(params)}")
                self.page.wait_for_timeout(2500)
            cards = _parse_listing(self.page.content(), days=days)
            if not cards:
                break
            fresh = [card for card in cards if card["url"] not in seen]
            if not fresh:
                break
            for card in fresh:
                seen.add(card["url"])
                results.append(card)
        return results

    # ── details ───────────────────────────────────────────────────────

    def _has_existing_response(self):
        """True when the page shows a saved response (read-only applied view).

        ``#create-vacancy-response`` also renders the "Отклик отправлен" intro
        with the empty cover-letter form (``readyForAddInfo``); that state has a
        textarea and no edit/delete buttons, so it is not counted as responded.
        """
        try:
            section = self.page.locator("#create-vacancy-response")
            if section.count() == 0:
                return False
            first = section.first
            if first.locator('textarea[name="body"]').count():
                return False
            text = first.inner_text()
        except Exception:
            return False
        return "Редактировать" in text or "Удалить" in text

    def details(self, url):
        """Open a vacancy page and return its normalized fields."""
        self.ensure_login()
        self._goto(url)
        self.page.wait_for_timeout(2500)
        if _captcha_visible(self.page):
            raise CareerHabrCaptchaError(
                "captcha on vacancy page; solve it in a visible browser")
        record = _parse_detail(self.page.content(), url)
        if record is None:
            record = {"url": url, "title": "", "description": "",
                      "already_responded": False}
        description = self.page.locator(".vacancy-description__text")
        if description.count():
            record["description"] = description.first.inner_text().strip()
        record["already_responded"] = self._has_existing_response()
        return record

    # ── apply ─────────────────────────────────────────────────────────

    def _submit_captcha_loop(self, submit):
        wait = self.captcha_wait
        if self.headless or wait <= 0:
            raise CareerHabrCaptchaError(
                "captcha after responding; solve it in a visible browser")
        print("[career.habr] Solve the captcha in the browser window, then submit...",
              flush=True)
        deadline = time.time() + wait
        while time.time() < deadline:
            self.page.wait_for_timeout(3000)
            if not _captcha_visible(self.page):
                print("[career.habr] captcha cleared", flush=True)
                break
        try:
            if submit.count() > 0 and submit.first.is_visible():
                submit.first.click()
                self.page.wait_for_timeout(3000)
        except Exception:
            pass

    def _response_saved(self, cover_letter):
        try:
            section = self.page.locator("#create-vacancy-response")
            if section.count() == 0:
                return False
            textarea = section.locator('textarea[name="body"]')
            if textarea.count() and textarea.first.is_visible():
                return False
            text = section.first.inner_text()
        except Exception:
            return False
        snippet = " ".join(cover_letter.split())[:40].lower()
        body = " ".join(text.split()).lower()
        return snippet in body or "Редактировать" in text

    def apply(self, vacancy, cover_letter):
        """Apply to a vacancy with a cover letter.

        Habr creates the response on «Откликнуться»; the cover letter is then
        added through «Редактировать» → textarea[name=body] → «Сохранить»
        (or directly in the ``readyForAddInfo`` state via «Дополнить отклик»).

        Returns (ok, status): "sent", "already_responded", "no_letter_field"
        (external form / prescreening questions), "no_button", "no_submit" or
        "unknown: ...". Captchas raise CareerHabrCaptchaError.
        """
        url = vacancy["url"] if isinstance(vacancy, dict) else vacancy
        if not cover_letter or not cover_letter.strip():
            raise ValueError("cover letter is empty")
        self.ensure_login()
        page = self.page
        self._goto(url)
        page.wait_for_timeout(2500)
        if _captcha_visible(page):
            raise CareerHabrCaptchaError(
                "captcha on vacancy page; solve it in a visible browser")

        section = page.locator("#create-vacancy-response")
        if section.count() == 0:
            if page.locator('[id="guest-response"]').count():
                return False, "no_letter_field"
            return False, "unknown: no response section"
        if self._has_existing_response():
            return False, "already_responded"

        # External "Откликнуться у компании" link: no form on Habr at all.
        if (section.first.locator('a[target="_blank"]').count()
                and section.first.locator('button:has-text("Откликнуться")').count() == 0
                and section.first.locator('textarea[name="body"]').count() == 0):
            return False, "no_letter_field"

        textarea = section.locator('textarea[name="body"]')
        if textarea.count() == 0 or not textarea.first.is_visible():
            button = section.locator('button:has-text("Откликнуться")')
            if button.count() == 0:
                return False, "no_button"
            button.first.click()
            page.wait_for_timeout(2500)
            if _captcha_visible(page):
                self._submit_captcha_loop(button.first)
            if page.locator(".vacancy-response-prescreening-form").count():
                return False, "no_letter_field"
            # The response view appears; open its edit form for the letter.
            edit = section.locator('button:has-text("Редактировать")')
            for _ in range(6):
                textarea = section.locator('textarea[name="body"]')
                if textarea.count() and textarea.first.is_visible():
                    break
                if edit.count() and edit.first.is_visible():
                    edit.first.click()
                    page.wait_for_timeout(1500)
                    break
                page.wait_for_timeout(1000)
            if page.locator(".vacancy-response-prescreening-form").count():
                return False, "no_letter_field"
        textarea = section.locator('textarea[name="body"]')
        if textarea.count() == 0 or not textarea.first.is_visible():
            return False, "unknown: no cover letter form after apply"

        textarea.first.click()
        textarea.first.fill(cover_letter)
        page.wait_for_timeout(600)

        submit = section.locator('button[type="submit"]:visible')
        if submit.count() == 0:
            submit = section.locator(
                'button:has-text("Сохранить"):visible, '
                'button:has-text("Дополнить отклик"):visible')
        if submit.count() == 0:
            return False, "no_submit"
        submit.first.click()
        page.wait_for_timeout(2500)
        if _captcha_visible(page):
            self._submit_captcha_loop(submit.first)

        for _ in range(15):
            if self._response_saved(cover_letter):
                return True, "sent"
            try:
                if self._has_existing_response():
                    return True, "sent"
            except Exception:
                pass
            page.wait_for_timeout(1000)
        return False, "unknown: no confirmation"


# ── Module-level API ─────────────────────────────────────────────────────

def fetch(days=DEFAULT_DAYS, query=None, headless=True, captcha_wait=None, pages=1,
          password=None, email=None):
    """Fetch suitable career.habr.com vacancies published in the last *days* days."""
    with CareerHabrClient(headless=headless, captcha_wait=captcha_wait) as client:
        client.ensure_login(password=password, email=email)
        return client.search(days=days, query=query, pages=pages)


def apply(vacancy, cover_letter, headless=True, captcha_wait=None):
    """Apply to one vacancy; returns a status string."""
    try:
        with CareerHabrClient(headless=headless, captcha_wait=captcha_wait) as client:
            ok, status = client.apply(vacancy, cover_letter)
            return "sent" if ok else status
    except CareerHabrCaptchaError:
        return "blocked:captcha"
