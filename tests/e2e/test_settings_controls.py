"""Behavioral coverage for the open-source Settings controls."""

from pathlib import Path
from urllib.parse import urlsplit

import pytest

pytest.importorskip("pytest_playwright")
from playwright.sync_api import expect

WEBAPP = Path(__file__).resolve().parents[2] / "WebAPP"


@pytest.fixture
def settings_page(page):
    view = (WEBAPP / "App/View/Settings.html").read_text(encoding="utf-8")
    html = f"""<!doctype html><html><head>
    <link rel="stylesheet" href="/References/smartadmin/css/bootstrap.min.css">
    <link rel="stylesheet" href="/References/smartadmin/css/osy.css">
    </head><body><div class="demo">{view}</div>
    <script src="/References/jquery/jquery-3.4.1.min.js"></script>
    <script>$.smallBox = function () {{}};</script>
    <script type="module">
    import Settings from '/App/Controller/Settings.js';
    Settings.Load();
    window.settingsReady = true;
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

    page.route("http://settings.test/**", respond)
    return page


def open_settings(page, units=None, decimal=None):
    page.goto("http://settings.test/")
    page.evaluate(
        """([units, decimal]) => {
            if (units) localStorage.setItem('osy-units', JSON.stringify(units));
            if (decimal) localStorage.setItem('osy-decimalpoints', decimal);
        }""",
        [units, decimal],
    )
    page.reload()
    page.wait_for_function("window.settingsReady")


def test_settings_restore_group_and_filter_units(settings_page):
    page = settings_page
    stored = [{"id": "PJ", "name": "PJ", "group": "Energy"}]
    open_settings(page, stored, "n3")

    expect(page.locator(".osy-settings-unit-group")).not_to_have_count(0)
    expect(page.locator(".osy-setting-unit[value='PJ']")).to_be_checked()
    expect(page.locator("#ddlPivotDecimalPoints")).to_have_value("n3")

    page.locator("#dllSettingUnitsFilter").fill("Mtoe")
    expect(page.locator(".osy-settings-unit-option:visible")).to_have_count(1)
    expect(page.locator(".osy-setting-unit[value='Mtoe']")).to_be_visible()


def test_settings_save_and_reset_keep_the_existing_storage_contract(settings_page):
    page = settings_page
    open_settings(page)
    page.locator(".osy-setting-unit[value='TJ']").check()
    page.locator(".osy-setting-unit[value='MW']").check()
    page.locator("#ddlPivotDecimalPoints").select_option("n2")
    page.locator("#osy-saveSettings").click()

    assert page.evaluate("JSON.parse(localStorage.getItem('osy-units'))") == [
        {"id": "TJ", "name": "TJ", "group": "Energy"},
        {"id": "MW", "name": "MW", "group": "Capacity"},
    ]
    assert page.evaluate("localStorage.getItem('osy-decimalpoints')") == "n2"

    page.locator("#osy-resetSettings").click()
    assert page.evaluate("localStorage.getItem('osy-units')") is None
    assert page.evaluate("localStorage.getItem('osy-decimalpoints')") is None
    expect(page.locator(".osy-setting-unit:checked")).to_have_count(0)
    expect(page.locator("#ddlPivotDecimalPoints")).to_have_value("")
