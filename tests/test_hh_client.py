"""HHClient DOM parsing, tested against a tiny fake Playwright page."""
import pytest

from hh_client import HHCaptchaError, HHClient, HHError


class Locator:
    def __init__(self, nodes):
        self.nodes = nodes

    @property
    def first(self):
        return Locator(self.nodes[:1])

    def count(self):
        return len(self.nodes)

    def nth(self, index):
        return Locator([self.nodes[index]])

    def inner_text(self):
        return self.nodes[0]["text"]

    def get_attribute(self, name):
        return self.nodes[0].get(name)

    def click(self):
        node = self.nodes[0]
        if node.get("on_click"):
            node["on_click"]()

    def fill(self, value):
        self.nodes[0]["value"] = value

    def locator(self, selector):
        return Locator(self.nodes[0].get("children", {}).get(selector, []))


class FakePage:
    def __init__(self, nodes=None, qa=None):
        self.nodes = nodes or {}
        self.qa = qa or []
        self.alerts = []
        self.body = "ok"
        self.url = ""

    def goto(self, url, **kwargs):
        self.url = url

    def wait_for_timeout(self, ms):
        pass

    def inner_text(self, selector):
        return self.body

    def locator(self, selector):
        return Locator(self.nodes.get(selector, []))

    def eval_on_selector_all(self, selector, script):
        if selector == "[data-qa]":
            return list(self.qa)
        return list(self.alerts)


def client_for(page):
    client = HHClient.__new__(HHClient)
    client.page = page
    client.captcha_wait = 0
    return client


def serp_card(title="Delivery Manager", href="/vacancy/1?from=serp"):
    return {"children": {
        '[data-qa="serp-item__title"]': [{"text": title, "href": href}],
        '[data-qa="vacancy-serp__vacancy-employer-text"]': [{"text": "Acme"}],
        '[data-qa="vacancy-serp__vacancy-compensation"]': [{"text": "300 000 ₽"}],
        '[data-qa="vacancy-serp__vacancy_snippet_requirement"]': [{"text": "CRM, DWH"}],
        '[data-qa="vacancy-serp__vacancy_snippet_responsibility"]': [{"text": "Delivery"}],
    }}


def test_search_parses_serp_cards():
    page = FakePage({ '[data-qa="vacancy-serp__vacancy"]': [serp_card()]})

    results = client_for(page).search("delivery manager")

    assert results == [{
        "title": "Delivery Manager",
        "company": "Acme",
        "url": "https://hh.ru/vacancy/1",
        "salary": "300 000 ₽",
        "requirements": "Delivery CRM, DWH",
        "source": "hh.ru",
    }]
    assert "text=delivery+manager" in page.url
    assert "search_period" not in page.url


def test_search_skips_cards_without_title():
    page = FakePage({ '[data-qa="vacancy-serp__vacancy"]': [serp_card(title="")]})

    assert client_for(page).search("delivery manager") == []


def test_apply_fills_letter_and_reports_sent():
    page = FakePage(qa=["vacancy-response-link-top"])
    textarea = {"text": ""}
    button = {"text": "Respond"}
    submit = {"text": "Send"}
    page.nodes['[data-qa="vacancy-response-link-top"]'] = [button]

    def show_form():
        page.nodes['[data-qa="vacancy-response-popup-form-letter-input"]'] = [textarea]
        page.nodes['[data-qa="vacancy-response-submit-popup"]'] = [submit]

    button["on_click"] = show_form

    def sent():
        page.qa.append("vacancy-response-link-top-again")
        page.alerts = ["Отклик отправлен"]

    submit["on_click"] = sent

    ok, status = client_for(page).apply("https://hh.ru/vacancy/1", "Письмо")

    assert (ok, status) == (True, "sent")
    assert textarea["value"] == "Письмо"


def test_apply_skips_when_already_responded():
    page = FakePage(qa=["vacancy-response-link-top-again"])

    assert client_for(page).apply("https://hh.ru/vacancy/1", "Письмо") == (
        False, "already_responded")


def _one_apply_page(submit_outcome=None, reveal_letter=True):
    page = FakePage(qa=[])
    button = {"text": "Respond"}
    textarea = {"text": ""}
    submit = {"text": "Send"}
    clicks = {"button": 0, "submit": 0}

    def show_form():
        clicks["button"] += 1
        if reveal_letter:
            page.nodes['[data-qa="vacancy-response-popup-form-letter-input"]'] = [textarea]
            page.nodes['[data-qa="vacancy-response-submit-popup"]'] = [submit]
        if submit_outcome == "captcha_before_submit":
            page.body = "Подтвердите, что вы не робот"

    def do_submit():
        clicks["submit"] += 1
        if submit_outcome == "captcha":
            page.alerts = ["Подтвердите, что вы не робот"]
        elif submit_outcome == "alert_only":
            page.alerts = ["Отклик отправлен"]
        elif submit_outcome == "confirmed":
            page.qa.append("vacancy-response-link-top-again")
            page.alerts = ["Отклик отправлен"]

    button["on_click"] = show_form
    submit["on_click"] = do_submit
    page.nodes['[data-qa="vacancy-response-link-top"]'] = [button]
    return page, textarea, clicks


def test_one_details_raises_dedicated_captcha_signal():
    page = FakePage()
    page.body = "Подтвердите, что вы не робот"

    with pytest.raises(HHCaptchaError):
        client_for(page).one_details("https://hh.ru/vacancy/1")


def test_one_apply_confirms_sent_only_with_dom_marker():
    page, textarea, clicks = _one_apply_page("confirmed")

    result = client_for(page).one_apply("https://hh.ru/vacancy/1", "Письмо")

    assert result == (True, "sent")
    assert clicks == {"button": 1, "submit": 1}
    assert textarea["value"] == "Письмо"


@pytest.mark.parametrize("outcome", ["alert_only", "captcha"])
def test_one_apply_never_reclicks_and_never_trusts_alert_text(outcome):
    page, _, clicks = _one_apply_page(outcome)

    if outcome == "captcha":
        with pytest.raises(HHCaptchaError):
            client_for(page).one_apply("https://hh.ru/vacancy/1", "Письмо")
    else:
        assert client_for(page).one_apply("https://hh.ru/vacancy/1", "Письмо") == (
            False, "unknown:Отклик отправлен")
    assert clicks["submit"] == 1


def test_one_apply_pre_submit_captcha_clicks_nothing():
    page = FakePage()
    page.body = "Подтвердите, что вы не робот"

    with pytest.raises(HHCaptchaError):
        client_for(page).one_apply("https://hh.ru/vacancy/1", "Письмо")


def test_one_apply_guard_between_form_open_and_submit_blocks_click():
    page, _, clicks = _one_apply_page("captcha_before_submit")

    with pytest.raises(HHCaptchaError):
        client_for(page).one_apply("https://hh.ru/vacancy/1", "Письмо")

    assert clicks == {"button": 1, "submit": 0}


def test_one_apply_missing_letter_field_does_not_submit():
    page, _, clicks = _one_apply_page(reveal_letter=False)

    assert client_for(page).one_apply("https://hh.ru/vacancy/1", "Письмо") == (
        False, "no_letter_field")
    assert clicks["submit"] == 0


def _batch_apply_page(submit_outcomes, reveal_letter=True):
    page = FakePage(qa=[])
    button = {"text": "Respond"}
    textarea = {"text": ""}
    submit = {"text": "Send"}
    clicks = {"button": 0, "submit": 0}

    def show_form():
        clicks["button"] += 1
        if reveal_letter:
            page.nodes['[data-qa="vacancy-response-popup-form-letter-input"]'] = [textarea]
            page.nodes['[data-qa="vacancy-response-submit-popup"]'] = [submit]

    def do_submit():
        clicks["submit"] += 1
        outcome = submit_outcomes[min(clicks["submit"] - 1, len(submit_outcomes) - 1)]
        if outcome == "captcha":
            page.alerts = ["captcha required"]
        elif outcome == "sent_alert":
            page.alerts = ["Отклик отправлен"]
        elif outcome == "sent_dom":
            page.qa.append("vacancy-response-link-top-again")
            page.alerts = ["Отклик отправлен"]
        elif outcome == "unknown":
            page.alerts = ["Что-то пошло не так"]

    button["on_click"] = show_form
    submit["on_click"] = do_submit
    page.nodes['[data-qa="vacancy-response-link-top"]'] = [button]
    return page, textarea, clicks


def test_apply_trusts_explicit_sent_alert_without_dom_marker():
    page, textarea, clicks = _batch_apply_page(["sent_alert"])

    result = client_for(page).apply("https://hh.ru/vacancy/1", "Письмо")

    assert result == (True, "sent")
    assert textarea["value"] == "Письмо"
    assert clicks == {"button": 1, "submit": 1}


def test_apply_reclicks_submit_after_batch_captcha():
    page, _, clicks = _batch_apply_page(["captcha", "sent_dom"])

    result = client_for(page).apply("https://hh.ru/vacancy/1", "Письмо")

    assert result == (True, "sent")
    assert clicks == {"button": 1, "submit": 2}


def test_apply_missing_letter_field_does_not_submit():
    page, _, clicks = _batch_apply_page(["sent_dom"], reveal_letter=False)

    assert client_for(page).apply("https://hh.ru/vacancy/1", "Письмо") == (
        False, "no_letter_field")
    assert clicks["submit"] == 0


def test_apply_reports_unknown_when_neither_alert_nor_dom_confirms():
    page, _, clicks = _batch_apply_page(["unknown"])

    assert client_for(page).apply("https://hh.ru/vacancy/1", "Письмо") == (
        False, "unknown:Что-то пошло не так")
    assert clicks["submit"] == 1


def test_apply_pre_submit_captcha_uses_batch_error_and_clicks_nothing():
    page = FakePage()
    page.body = "Подтвердите, что вы не робот"

    with pytest.raises(HHError):
        client_for(page).apply("https://hh.ru/vacancy/1", "Письмо")

    assert page.nodes == {}
