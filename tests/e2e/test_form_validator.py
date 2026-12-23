"""Behavioral coverage for the dependency-free shared form validator."""

from pathlib import Path
from urllib.parse import urlsplit

import pytest

pytest.importorskip("pytest_playwright")
from playwright.sync_api import expect

WEBAPP = Path(__file__).resolve().parents[2] / "WebAPP"


@pytest.fixture
def validator_page(page):
    html = """<!doctype html><html><body>
    <div id="form">
      <input id="name"><input id="mode"><input id="date" type="date">
      <button id="save">Save</button>
    </div>
    <script src="/References/jquery/jquery-3.4.1.min.js"></script>
    <script type="module">
    import {FormValidator} from '/Classes/FormValidator.Class.js';
    const validator = FormValidator.attach('#form', [
      {input:'#name', message:'Name is required!', action:'keyup', rule:'required'},
      {input:'#name', message:'Name is not allowed!', action:'keyup', rule:() => /^[a-zA-Z0-9-_ ]*$/.test($('#name').val())},
      {input:'#mode', message:'Mode is required!', action:'keyup', rule:'required'},
      {input:'#mode', message:'Mode must be positive!', action:'keyup', rule:() => Number($('#mode').val()) >= 1},
      {input:'#date', message:'Date is required!', action:'change', rule:'required'}
    ]);
    window.successes = 0;
    $('#form').on('validationSuccess', () => window.successes++);
    $('#save').on('click', event => { event.preventDefault(); validator.validate(); });
    window.validatorReady = true;
    </script></body></html>"""

    def respond(route):
        path = urlsplit(route.request.url).path
        if path == "/":
            route.fulfill(body=html, content_type="text/html")
            return
        asset = WEBAPP / path.lstrip("/")
        if asset.is_file():
            route.fulfill(path=str(asset))
        else:
            route.abort()

    page.route("http://validator.test/**", respond)
    page.goto("http://validator.test/")
    page.wait_for_function("window.validatorReady")
    return page


def test_invalid_form_shows_the_first_message_for_each_field(validator_page):
    page = validator_page
    page.locator("#save").click()
    expect(page.locator(".osy-validator-error-label")).to_have_count(3)
    expect(page.locator("#name + .osy-validator-error-label")).to_have_text("Name is required!")
    expect(page.locator("#mode + .osy-validator-error-label")).to_have_text("Mode is required!")
    expect(page.locator("#date + .osy-validator-error-label")).to_have_text("Date is required!")
    assert page.evaluate("window.successes") == 0


def test_live_validation_and_success_event_preserve_form_flow(validator_page):
    page = validator_page
    page.locator("#name").press_sequentially("invalid/name")
    expect(page.locator("#name + .osy-validator-error-label")).to_have_text("Name is not allowed!")
    page.locator("#name").fill("")
    page.locator("#name").press_sequentially("Valid name_1")
    expect(page.locator("#name + .osy-validator-error-label")).to_have_count(0)

    page.locator("#mode").press_sequentially("0")
    expect(page.locator("#mode + .osy-validator-error-label")).to_have_text("Mode must be positive!")
    page.locator("#mode").fill("")
    page.locator("#mode").press_sequentially("2")
    page.locator("#date").fill("2026-12-01")
    page.locator("#save").click()

    expect(page.locator(".osy-validator-error-label")).to_have_count(0)
    assert page.evaluate("window.successes") == 1
