"""HHClient DOM parsing, tested against a tiny fake Playwright page."""
from hh_client import HHClient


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
