"""career.habr.com discovery, tested against synthetic fixtures (no network).

The listing DOM selectors are confirmed (BLK-02 resolved). Parsing career.habr.com
HTML uses <a> anchor cards without data-qa attributes; fields are extracted by
regex on the raw HTML. Module-level constants and search() work after live
inspection of https://career.habr.com/vacancies.
"""

import logging
import os
import re
import smtplib
import time
from email.message import EmailMessage
from urllib.parse import urljoin

import requests

logger = logging.getLogger(__name__)

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
TIMEOUT = 30

SEARCH_URL = "https://career.habr.com/vacancies"

# Alert cooldown to prevent alert fatigue (seconds between identical alerts).
ALERT_COOLDOWN_SECONDS = 600
_last_alert_ts: dict[str, float] = {}


class CareerHabrError(RuntimeError):
    """Raised when career.habr.com returns an unexpected response."""

# Prometheus metrics for long-term observability.
try:
    from prometheus_client import Counter, start_http_server

    PARSED_VACANCIES = Counter(
        "career_habr_parsed_vacancies_total",
        "Total vacancies parsed from career.habr.com",
    )
    PARSER_ERRORS = Counter(
        "career_habr_parser_errors_total",
        "Total parser errors from career.habr.com",
        ["error_type"],
    )
except ImportError:  # pragma: no cover - prometheus_client optional in dev
    PARSED_VACANCIES = None
    PARSER_ERRORS = None

PROMETHEUS_STARTED = False


def start_metrics_server(port: int = 9090):
    """Start the Prometheus metrics HTTP server once per process."""
    global PROMETHEUS_STARTED
    if PARSED_VACANCIES is None or PROMETHEUS_STARTED:
        return
    try:
        start_http_server(port)
        PROMETHEUS_STARTED = True
    except OSError:  # port already in use or no permission
        PROMETHEUS_STARTED = False


def should_send_alert(alert_key: str) -> bool:
    """Return True if enough time has passed since the last alert for this key.

    Cooldown prevents alert fatigue when the same error repeats rapidly.
    """
    now = time.time()
    last = _last_alert_ts.get(alert_key, 0.0)
    if now - last >= ALERT_COOLDOWN_SECONDS:
        _last_alert_ts[alert_key] = now
        return True
    return False


def send_alert(message: str, alert_key: str = "default") -> None:
    """Deliver an alert to Slack (if SLACK_WEBHOOK_URL is set), email (if
    SMTP_* env vars are set), and stderr.

    Falls back to logging when no delivery channel is configured, so the
    module works without any external integration.
    """
    if not should_send_alert(alert_key):
        return

    # Slack delivery.
    webhook_url = os.environ.get("SLACK_WEBHOOK_URL")
    if webhook_url:
        try:
            requests.post(webhook_url, json={"text": message}, timeout=5)
        except Exception as exc:  # pragma: no cover - network failure
            logger.warning("Slack alert delivery failed: %s", exc)

    # Email delivery (standard library, no extra dependency).
    smtp_host = os.environ.get("SMTP_HOST")
    if smtp_host:
        try:
            _send_email(message, smtp_host)
        except Exception as exc:  # pragma: no cover - network failure
            logger.warning("Email alert delivery failed: %s", exc)

    logger.error("ALERT: %s", message)


def _send_email(message: str, smtp_host: str) -> None:
    """Send a plain-text alert email via SMTP using env-var credentials."""
    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_user = os.environ.get("SMTP_USER", "")
    smtp_pass = os.environ.get("SMTP_PASS", "")
    smtp_to = os.environ.get("ALERT_EMAIL_TO", "")
    if not smtp_to:
        return

    msg = EmailMessage()
    msg["Subject"] = "[career.habr.com parser] alert"
    msg["From"] = smtp_user or "alerts@localhost"
    msg["To"] = smtp_to
    msg.set_content(message)

    with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
        if smtp_user and smtp_pass:
            server.starttls()
            server.login(smtp_user, smtp_pass)
        server.send_message(msg)


def _strip_html(text):
    """Remove HTML tags from text, preserving readable content."""
    return re.sub(r'<[^>]+>', ' ', text)


def _normalize_record(raw):
    """Map raw vacancy dict to canonical 9-field record.

    Output keys: title, company, location, salary, requirements, url,
    source, origin, published_at. Unknown fields (e.g. skills) are dropped.
    """
    if not raw.get("url"):
        return None
    return {
        "title": raw.get("title") or "",
        "company": raw.get("company") or "",
        "location": raw.get("location") or "",
        "salary": raw.get("salary") or "",
        "requirements": raw.get("requirements") or "",
        "url": raw["url"],
        "source": "career.habr.com",
        "origin": "career.habr.com",
        "published_at": raw.get("published_at") or "",
    }


def _parse_listing(html):
    """Extract vacancy cards from the listing HTML.

    career.habr.com uses <a> anchor cards without data-qa attributes.
    Each card has an <a href="/vacancies/ID"> wrapper with child elements
    for title (<h3>), company (<a href="/companies/...">), location, salary
    and skills. We find each card-link by its href, strip nested <a> tags
    from its content, then split the cleaned text on ' / ' delimiters that
    appear in the rendered page layout.
    """
    records = []

    # Find all <a> elements that contain /vacancies/ID in their href.
    # We use a greedy match for the outer card boundary.
    link_pat = r'<a\s+(?:[^>]*?href="[^"]*vacancies/\d+[^"]*"|[^>]*?>)[^>]*>(.*?)</a>'
    for m in re.finditer(link_pat, html, re.DOTALL):
        card_text = m.group(1)

        # Strip any nested <a>...</a> tags that belong to company/skill links
        card_text = re.sub(r'<a\s[^>]*>.*?</a>', ' ', card_text, flags=re.DOTALL)
        card_text = _strip_html(card_text).strip()

        # The rendered page layout separates fields with ' / '
        parts = [p.strip() for p in card_text.split(" / ")]

        title = parts[0] if len(parts) > 0 else ""
        company = parts[1] if len(parts) > 1 else ""
        # salary may be "Зарплата не указана" or a range like "310 000 – 430 000 ₽"
        salary_raw = parts[3] if len(parts) > 3 else ""
        salary = re.sub(r'\s+', ' ', salary_raw).strip()

        # Location is the city name (Moscow, Saint Petersburg, etc.)
        location = parts[2] if len(parts) > 2 else ""

        # Skills: the last part may contain comma-separated skills after salary
        skills_raw = parts[4] if len(parts) > 4 else ""
        skills = [s.strip() for s in skills_raw.split(",") if s.strip()]

        # Build absolute URL: extract href from the original <a> tag
        href_match = re.search(r'href="([^"]*)"', m.group(0))
        url = href_match.group(1) if href_match else ""
        if url and not url.startswith("http"):
            url = urljoin(SEARCH_URL, url)

        record = {
            "title": title,
            "company": company,
            "location": location,
            "salary": salary,
            "skills": skills or [],
            "url": url,
            "source": "career.habr.com",
            "origin": "career.habr.com",
            "published_at": "",
        }
        normalized = _normalize_record(record)
        if normalized:
            records.append(normalized)

    return records


def search(query, area=1, timeout=None):
    """Search career.habr.com for vacancies matching *query* in *area*.

    Returns a list of canonical record dicts (may be empty).
    """
    to = timeout or TIMEOUT
    headers = {"User-Agent": UA}
    try:
        resp = requests.get(SEARCH_URL, params={"text": query, "area": area},
                            headers=headers, timeout=to)
        resp.raise_for_status()
        records = _parse_listing(resp.text)
        if PARSED_VACANCIES is not None:
            PARSED_VACANCIES.inc(len(records))
        return records
    except Exception as exc:
        if PARSER_ERRORS is not None:
            PARSER_ERRORS.labels(error_type=type(exc).__name__).inc()
        if should_send_alert("career_habr_parse_error"):
            send_alert(
                f"career.habr.com parser error: {type(exc).__name__}: {exc}",
                alert_key="career_habr_parse_error",
            )
        raise

