"""career.habr.com integration, tested against synthetic fixtures (no network).

Listing and detail markup mirrors the live career.habr.com DOM: vacancy cards
are ``div.vacancy-card`` blocks with ``a.vacancy-card__title-link`` links and
``time[datetime]`` dates; detail pages carry a schema.org JobPosting JSON-LD.
"""
from datetime import UTC, datetime

import pytest

import career_habr_client

CARD = '''
<div class="vacancy-card vacancy-card--no-salary">
  <div class="vacancy-card__inner">
    <div class="vacancy-card__date"><time class="basic-date" datetime="{dt}">1 января</time></div>
    <div class="vacancy-card__info">
      <div class="vacancy-card__company"><a class="link-comp" href="/companies/acme">Acme Corp</a></div>
      <div class="vacancy-card__title">
        <a class="vacancy-card__title-link" href="/vacancies/{vid}">{title}</a>
      </div>
      <div class="vacancy-card__meta">
        <span class="chip-with-icon"><span class="chip-with-icon__text">Москва</span></span>
        <span class="chip-with-icon"><span class="chip-with-icon__text">Можно удалённо</span></span>
        <span class="chip-with-icon"><span class="chip-with-icon__text">Senior</span></span>
      </div>
      <div class="vacancy-card__skills">
        <span class="basic-chip"><span class="basic-chip__text">SQL</span></span>
        <span class="basic-chip"><span class="basic-chip__text">CRM</span></span>
      </div>
      {salary}
    </div>
  </div>
</div>
'''


def _listing(*cards):
    return "<html><body>" + "".join(cards) + "</body></html>"


def _detail_html():
    return '''
<html><head>
<script type="application/ld+json">
{"@context": "https://schema.org/", "@type": "JobPosting",
 "datePosted": "2026-12-28",
 "title": "Старший руководитель проектов",
 "description": "<p>Управление проектами</p><ul><li>Бюджетирование</li></ul>",
 "identifier": {"@type": "PropertyValue", "name": "ИТ-компания «Лоция»", "value": "1000169472"},
 "hiringOrganization": {"@type": "Organization", "name": "ИТ-компания «Лоция»"},
 "jobLocation": [{"@type": "Place", "address": "Москва"}],
 "jobLocationType": "TELECOMMUTE",
 "employmentType": "FULL_TIME"}
</script></head>
<body>
<div class="vacancy-header__date"><time datetime="2026-12-28T22:35:19+03:00">28 декабря</time></div>
<div class="vacancy-header__salary"><h4>Зарплата не указана</h4></div>
<div class="vacancy-description__text"><p>Описание</p></div>
</body></html>
'''


class FakeResponse:
    def __init__(self, text="", fail=False):
        self.text = text
        self.content = text.encode("utf-8")
        self.fail = fail

    def raise_for_status(self):
        if self.fail:
            raise RuntimeError("HTTP 500 from career.habr.com")


def test_parse_listing_extracts_card_fields():
    now = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
    html = _listing(
        CARD.format(dt="2027-01-01T10:00:00+03:00", vid="1000169472",
                    title="Старший руководитель проектов", salary=""),
        CARD.format(dt="2026-12-31T10:00:00+03:00", vid="1000169473",
                    title="Delivery Manager",
                    salary='<div class="vacancy-card__salary">'
                           '<span class="basic-text">300 000 – 500 000 ₽</span></div>'),
    )
    records = career_habr_client._parse_listing(html, days=3, now=now)
    assert [r["id"] for r in records] == ["1000169472", "1000169473"]
    first = records[0]
    assert first["title"] == "Старший руководитель проектов"
    assert first["company"] == "Acme Corp"
    assert first["location"] == "Москва"
    assert first["work_format"] == "Можно удалённо"
    assert first["salary"] == ""
    assert first["url"] == "https://career.habr.com/vacancies/1000169472"
    assert first["source"] == "career_habr"
    assert first["raw"]["skills"] == ["SQL", "CRM"]
    assert records[1]["salary"] == "300 000 – 500 000 ₽"


def test_parse_listing_filters_older_than_days():
    now = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)
    html = _listing(
        CARD.format(dt="2027-01-09T10:00:00+03:00", vid="1", title="Fresh", salary=""),
        CARD.format(dt="2027-01-01T10:00:00+03:00", vid="2", title="Old", salary=""),
    )
    assert [r["id"] for r in career_habr_client._parse_listing(html, days=3, now=now)] == ["1"]
    # days=None disables the local window filter
    assert len(career_habr_client._parse_listing(html, days=None, now=now)) == 2


def test_parse_detail_reads_json_ld_and_fallbacks():
    record = career_habr_client._parse_detail(
        _detail_html(), "https://career.habr.com/vacancies/1000169472")
    assert record["id"] == "1000169472"
    assert record["title"] == "Старший руководитель проектов"
    assert record["company"] == "ИТ-компания «Лоция»"
    assert record["location"] == "Москва"
    assert record["work_format"] == "Можно удалённо"
    assert record["salary"] == "Зарплата не указана"
    assert record["published_at"] == "2026-12-28T22:35:19+03:00"
    assert "Управление проектами" in record["description"]
    assert "Бюджетирование" in record["description"]
    assert record["already_responded"] is False


def test_parse_detail_falls_back_to_html_when_no_json_ld():
    html = ('<h1>Delivery Manager</h1>'
            '<div class="vacancy-company__title">Beta Ltd</div>'
            '<div class="vacancy-description__text"><p>Текст описания</p></div>')
    record = career_habr_client._parse_detail(
        html, "https://career.habr.com/vacancies/42")
    assert record["title"] == "Delivery Manager"
    assert record["company"] == "Beta Ltd"
    assert record["description"] == "Текст описания"


def test_normalize_maps_canonical_fields_and_drops_unknown():
    record = career_habr_client.normalize({
        "title": "Lead", "company": "Acme", "url": "https://career.habr.com/vacancies/1",
        "bogus": 1,
    })
    assert set(record) == {"id", "source", "title", "company", "url", "description",
                           "salary", "location", "work_format", "published_at", "raw"}
    assert record["id"] == "1"
    assert record["source"] == "career_habr"
    assert career_habr_client.normalize({"title": "Lead", "url": ""}) is None
    assert career_habr_client.normalize({"title": "Lead"}) is None


def test_search_sends_expected_request_and_parses(monkeypatch):
    now = datetime.now(UTC)
    fresh = now.isoformat()
    calls = []

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append((url, params, headers, timeout))
        return FakeResponse(_listing(
            CARD.format(dt=fresh, vid="1", title="Delivery Manager", salary="")))

    monkeypatch.setattr(career_habr_client.requests, "get", fake_get)
    result = career_habr_client.search("delivery manager", area=1, timeout=10)
    assert calls[0][0] == career_habr_client.SEARCH_URL
    assert calls[0][1]["q"] == "delivery manager"
    assert calls[0][1]["type"] == "all"
    assert calls[0][2] == {"User-Agent": career_habr_client.UA}
    assert calls[0][3] == 10
    assert [r["id"] for r in result] == ["1"]


def test_search_propagates_http_error(monkeypatch):
    monkeypatch.setattr(career_habr_client.requests, "get",
                        lambda *a, **k: FakeResponse(fail=True))
    with pytest.raises(RuntimeError, match="HTTP 500"):
        career_habr_client.search("delivery manager")


def test_default_days_is_three():
    assert career_habr_client.DEFAULT_DAYS == 3


def test_module_apply_reports_captcha_and_already_responded(monkeypatch):
    class CaptchaClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def apply(self, vacancy, cover_letter):
            raise career_habr_client.CareerHabrCaptchaError("captcha")

    class AlreadyClient(CaptchaClient):
        def apply(self, vacancy, cover_letter):
            return False, "already_responded"

    class SentClient(CaptchaClient):
        def apply(self, vacancy, cover_letter):
            return True, "sent"

    monkeypatch.setattr(career_habr_client, "CareerHabrClient", CaptchaClient)
    assert career_habr_client.apply("https://career.habr.com/vacancies/1",
                                    "text") == "blocked:captcha"
    monkeypatch.setattr(career_habr_client, "CareerHabrClient", AlreadyClient)
    assert career_habr_client.apply("https://career.habr.com/vacancies/1",
                                    "text") == "already_responded"
    monkeypatch.setattr(career_habr_client, "CareerHabrClient", SentClient)
    assert career_habr_client.apply("https://career.habr.com/vacancies/1",
                                    "text") == "sent"


def test_login_without_password_raises_before_browser_navigation(monkeypatch):
    monkeypatch.delenv(career_habr_client.PASSWORD_ENV, raising=False)
    client = career_habr_client.CareerHabrClient(headless=True)
    with pytest.raises(career_habr_client.CareerHabrError, match="CAREER_HABR_PASSWORD"):
        client.login(password="")
