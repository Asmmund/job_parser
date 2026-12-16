"""zarplata.ru discovery through its RSS search feed.

zarplata.ru belongs to the hh.ru group: every vacancy id in its RSS feed also
exists at https://hh.ru/vacancy/<id> with the same employer and description
(verified 16/16 on a live feed). Details and applications therefore stay on the
existing hh.ru flow, and this module only maps feed items to that canonical URL.

shortcut: the feed returns one page of at most ~20 items and its `page` query is
ignored; upgrade to the HTML search page if a query needs more results than that.
"""
import datetime as dt
import re
import xml.etree.ElementTree as ET

import requests

from hh_client import UA

RSS_URL = "https://zarplata.ru/search/vacancy/rss"
HH_VACANCY = "https://hh.ru/vacancy/{}"
TIMEOUT = 30


def _parse_item(item):
    title = (item.findtext("title") or "").strip()
    link = item.findtext("link") or item.findtext("guid") or ""
    match = re.search(r"/vacancy/(\d+)", link)
    if not title or not match:
        return None
    desc = item.findtext("description") or ""
    # The CDATA description is a list of "<p>Label: value</p>" paragraphs.
    pairs = re.findall(r"<p>\s*([^:<]+):\s*(.*?)\s*</p>", desc)
    fields = {k: " ".join(v.split()) for k, v in pairs}
    return {
        "title": title,
        "url": HH_VACANCY.format(match.group(1)),
        "company": fields.get("Вакансия компании", ""),
        "location": fields.get("Регион", ""),
        "salary": fields.get("Предполагаемый уровень месячного дохода", ""),
        "requirements": "",
        "source": "zarplata.ru",
        "origin": "zarplata",
        "published_at": (item.findtext("pubDate") or "").strip(),
    }


def search(text, area=1, days=None, now=None):
    """Return the feed items, optionally only those published in the last `days`.

    `published_at` is filtered here because the feed's `search_period` parameter
    does not behave like a window.
    """
    resp = requests.get(
        RSS_URL,
        params={"text": text, "area": area},
        headers={"User-Agent": UA},
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    root = ET.fromstring(resp.content)

    cutoff = None
    if days:
        now = now or dt.datetime.now(dt.UTC)
        cutoff = now - dt.timedelta(days=days)

    out = []
    for item in root.iter("item"):
        job = _parse_item(item)
        if job is None:
            continue
        if cutoff is not None:
            try:
                published = dt.datetime.fromisoformat(job["published_at"])
            except ValueError:
                continue
            if published < cutoff:
                continue
        out.append(job)
    return out
