"""Shared interactive-login helpers: SMS code file polling and OTP field filling."""
import login_flow


class FakeClock:
    def __init__(self, ticks, on_sleep):
        self.ticks = iter(ticks)
        self.on_sleep = on_sleep
        self.sleeps = []

    def time(self):
        return next(self.ticks)

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.on_sleep()


class FakeLocator:
    def __init__(self, nodes):
        self.nodes = nodes

    @property
    def first(self):
        return FakeLocator(self.nodes[:1])

    def count(self):
        return len(self.nodes)

    def nth(self, index):
        return FakeLocator([self.nodes[index]])

    def fill(self, value):
        self.nodes[0]["value"] = value


class FakePage:
    def __init__(self, numeric_boxes=0, text_boxes=0):
        self.numeric = [{"value": None} for _ in range(numeric_boxes)]
        self.text = [{"value": None} for _ in range(text_boxes)]
        self.waits = []

    def locator(self, selector):
        if selector.startswith('input[inputmode="numeric"]'):
            return FakeLocator(self.numeric)
        if selector == 'input[type="text"]:visible':
            return FakeLocator(self.text)
        raise AssertionError(selector)

    def wait_for_timeout(self, ms):
        self.waits.append(ms)


def test_wait_for_code_polls_file_and_removes_only_when_requested(tmp_path, monkeypatch):
    path = tmp_path / "code.txt"
    clock = FakeClock([0, 0, 1], lambda: path.write_text(" 123456 \n"))
    monkeypatch.setattr(login_flow, "time", clock)

    assert login_flow.wait_for_code(path, 10, remove=False) == "123456"
    assert clock.sleeps == [2]
    assert path.exists()

    second = FakeClock([0, 0], lambda: None)
    monkeypatch.setattr(login_flow, "time", second)
    assert login_flow.wait_for_code(path, 10, remove=True) == "123456"
    assert not path.exists()


def test_wait_for_code_times_out_without_unlinking(tmp_path, monkeypatch):
    path = tmp_path / "code.txt"
    path.write_text("abc", encoding="utf-8")
    clock = FakeClock([0, 1, 9, 11], lambda: None)
    monkeypatch.setattr(login_flow, "time", clock)

    assert login_flow.wait_for_code(path, 10, remove=True) is None
    assert clock.sleeps == [2, 2]
    assert path.exists()


def test_fill_otp_uses_digit_boxes_when_they_cover_the_code():
    page = FakePage(numeric_boxes=4, text_boxes=1)

    login_flow.fill_otp(page, "1234")

    assert [box["value"] for box in page.numeric] == list("1234")
    assert page.text[0]["value"] is None
    assert page.waits == [120, 120, 120, 120, 6000]


def test_fill_otp_falls_back_to_single_text_field():
    page = FakePage(numeric_boxes=1, text_boxes=1)

    login_flow.fill_otp(page, "1234")

    assert page.numeric[0]["value"] is None
    assert page.text[0]["value"] == "1234"
    assert page.waits == [6000]
