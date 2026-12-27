"""Shared operator-assisted login steps for hh.ru and zarplata.ru."""
import time


def wait_for_code(code_path, wait_seconds, *, remove=False):
    """Poll the operator's SMS-code file; optionally remove it after reading."""
    deadline = time.time() + wait_seconds
    code = None
    while time.time() < deadline:
        if code_path.exists():
            candidate = code_path.read_text().strip()
            if candidate.isdigit() and len(candidate) >= 4:
                code = candidate
                break
        time.sleep(2)
    if code and remove:
        code_path.unlink(missing_ok=True)
    return code


def fill_otp(page, code):
    """Fill the visible per-digit OTP boxes, or the single visible text field."""
    boxes = page.locator(
        'input[inputmode="numeric"]:visible, input[autocomplete="one-time-code"]:visible')
    if boxes.count() >= len(code):
        for i, digit in enumerate(code):
            boxes.nth(i).fill(digit)
            page.wait_for_timeout(120)
    else:
        single = page.locator('input[type="text"]:visible').first
        single.fill(code)
    page.wait_for_timeout(6000)
