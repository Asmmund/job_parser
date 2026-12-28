"""Canonical vacancy links, ids and draft tokens shared by all flows."""
import hashlib
import re
from urllib.parse import urlsplit

VACANCY_HOSTS = {"hh.ru", "www.hh.ru", "zarplata.ru", "www.zarplata.ru", "career.habr.com", "www.career.habr.com"}


def canonical_vacancy_url(raw):
    """Return https://hh.ru/vacancy/<id> for a supported link, else None."""
    if not isinstance(raw, str) or not raw or any(c.isspace() for c in raw):
        return None
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https"):
        return None
    if parts.username or parts.password or port is not None:
        return None
    if (parts.hostname or "").lower() not in VACANCY_HOSTS:
        return None
    match = re.fullmatch(r"/vacancy/([0-9]+)/?", parts.path)
    if not match:
        return None
    return f"https://hh.ru/vacancy/{match.group(1)}"


def vacancy_id(url):
    """Return the id embedded in a collected or canonical vacancy URL."""
    return url.rstrip("/").split("/")[-1]


def draft_token(canonical_url, text):
    raw = f"{canonical_url}\n{text}".encode()
    return hashlib.sha256(raw).hexdigest()[:12]
